#!/usr/bin/env python3
"""Write one CSV row per bench job. Usage: collect.py OWNER/REPO [out.csv]

Needs a signed-in gh. Costs are estimates in USD; check them against the bills.
"""
import csv
import json
import math
import subprocess
import sys
from datetime import datetime

# Cirun's published us-central1 figures, 2026-12-28: VM + 120 GB disk + public IP.
CLOUD_PER_MIN = {
    "B-gcp-standard": 0.002427,
    "C-gcp-spot": 0.001492,
    # Our own sum: Google spot price $0.045664/h + balanced disk $0.0164/h + IP $0.0025/h.
    "D-gcp-c3d-spot": 0.001076,
    # Same sum with the 8 GB machine at $0.037672/h.
    "E-gcp-c3d-highcpu-spot": 0.000943,
    # Google spot $0.08664/h + 120 GB Hyperdisk Balanced $0.01315/h + IP $0.0025/h.
    "G-gcp-c4d-spot": 0.001705,
    # Same machine and disk as D, started by our own manager.
    "H-insidejob-c3d-spot": 0.001076,
    # Same machine and disk as G, started by our own manager.
    "J-insidejob-c4d-spot": 0.001705,
    # AWS us-east-1, 2027-01-01: spot $0.105/h + 30 GB gp3 at 400 MB/s $0.0184/h + IP $0.005/h.
    "F-aws-m8a-spot": 0.00214,
}
# GitHub's 2-core Linux rate for private repos. Public repos pay nothing.
GITHUB_PER_MIN = 0.006
# GitHub's paid 4-core Linux rate, 2027-01-02. We time the free public 4-core machine instead.
GITHUB_4CPU_PER_MIN = 0.012

FIELDS = ["run_id", "attempt", "job_id", "variant", "result", "created_at",
          "queue_s", "run_s", "install_s", "test_s", "docker_build_s",
          "cost_usd", "private_repo_cost_usd", "url", "workflow"]


def gh(path, key):
    out = subprocess.run(
        ["gh", "api", "--paginate", path, "--jq", f".{key}[] | @json"],
        check=True, capture_output=True, text=True).stdout
    return [json.loads(line) for line in out.splitlines()]


def seconds(start, end):
    if not start or not end:
        return None
    a, b = (datetime.fromisoformat(t.replace("Z", "+00:00")) for t in (start, end))
    return max(0, int((b - a).total_seconds()))


def costs(variant, queue_s, run_s):
    """Return (cost in this public repo, cost if the repo were private)."""
    if variant in CLOUD_PER_MIN:
        # The VM is billed while booting, so queue time is included. This slightly
        # overcounts Cirun's reaction time and misses the VM's shutdown time.
        cost = max(60, queue_s + run_s) / 60 * CLOUD_PER_MIN[variant]
        return round(cost, 5), round(cost, 5)
    # GitHub rounds each job up to a whole minute.
    rate = GITHUB_4CPU_PER_MIN if variant == "I-github-4cpu" else GITHUB_PER_MIN
    return 0, round(math.ceil(run_s / 60) * rate, 5)


def row(run, job):
    steps = {s["name"]: seconds(s.get("started_at"), s.get("completed_at"))
             for s in job.get("steps") or []}
    ran = bool(job.get("runner_name"))  # false if no machine ever picked it up
    queue_s = seconds(job["created_at"], job["started_at"]) if ran else None
    run_s = seconds(job["started_at"], job["completed_at"]) if ran else None
    cost, private = costs(job["name"], queue_s, run_s) if ran else (None, None)
    return dict(zip(FIELDS, [
        run["id"], job["run_attempt"], job["id"], job["name"], job["conclusion"],
        job["created_at"], queue_s, run_s, steps.get("Install missing tools"),
        steps.get("Test"), steps.get("Docker build"), cost, private, job["html_url"], run["name"]]))


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    repo, out = sys.argv[1], (sys.argv[2:] or ["results.csv"])[0]
    rows = []
    for run in gh(f"repos/{repo}/actions/runs?per_page=100", "workflow_runs"):
        for job in gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?filter=all&per_page=100", "jobs"):
            if job["status"] == "completed":
                rows.append(row(run, job))
    rows.sort(key=lambda r: (r["created_at"], r["variant"]))
    with open(out, "w", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} jobs written to {out}")


if __name__ == "__main__":
    main()
