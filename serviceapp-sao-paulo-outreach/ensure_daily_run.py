"""Trigger the daily campaign if today's full workflow did not run."""
import datetime
import json
import os
import urllib.error
import urllib.parse
import urllib.request

TZ = datetime.timezone(datetime.timedelta(hours=-3))
WORKFLOW = "serviceapp-sp-collect.yml"
REQUIRED_STEPS = {
    "Collect public business candidates",
    "Send up to current daily campaign cap",
    "Email full contact report to owner",
}


def api(path, payload=None):
    repo = os.environ["GITHUB_REPOSITORY"]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ServiceApp-daily-campaign-watchdog/1.0",
        },
        method="POST" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"GitHub Actions API failed: HTTP {error.code}") from error
    return json.loads(data) if data else None


def pages(path, key):
    separator = "&" if "?" in path else "?"
    for page in range(1, 101):
        items = api(f"{path}{separator}per_page=100&page={page}")[key]
        yield from items
        if len(items) < 100:
            return
    raise RuntimeError(f"GitHub Actions pagination limit reached for {key}")


def check_runs(now):
    start = datetime.datetime.combine(now.astimezone(TZ).date(), datetime.time.min, TZ)
    created = urllib.parse.quote(">=" + start.astimezone(datetime.timezone.utc).isoformat())
    runs = pages(f"actions/workflows/{WORKFLOW}/runs?created={created}", "workflow_runs")
    for run in runs:
        if run["status"] != "completed":
            return "running"
        if run.get("conclusion") != "success":
            continue
        jobs = pages(f"actions/runs/{run['id']}/jobs", "jobs")
        for job in jobs:
            succeeded = {step["name"] for step in job.get("steps", [])
                         if step.get("conclusion") == "success"}
            if REQUIRED_STEPS <= succeeded:
                return "completed"
    return "missing"


def main():
    state = check_runs(datetime.datetime.now(datetime.timezone.utc))
    print(f"Today's full campaign status: {state}")
    if state != "missing":
        return
    if os.environ.get("DRY_RUN") == "true":
        print("Dry run: would start the full campaign.")
        return
    api(f"actions/workflows/{WORKFLOW}/dispatches",
        {"ref": os.environ["GITHUB_REF_NAME"], "inputs": {"report_only": "false"}})
    print("Requested the full campaign workflow.")


if __name__ == "__main__":
    main()
