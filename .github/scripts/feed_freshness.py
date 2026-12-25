"""Report when the public feed stops being updated.

One open issue stands for one outage. The check that opens it exits 1, so GitHub
also emails about the failed run. Checks during the same outage exit 0, and the
first check after recovery comments on the issue and closes it.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

# The bot publishes about every 10 minutes. From 18 Nov to 25 Dec 2026, every gap
# over 2 hours was a real stoppage; the longest other gap was 106 minutes.
LIMIT = timedelta(hours=2)
CLOCK_SKEW = timedelta(minutes=10)
LABEL = "feed-stale"
BOT = "github-actions[bot]"


def gh(*args):
    return subprocess.run(["gh", *args], check=True, text=True, encoding="utf-8",
                          stdout=subprocess.PIPE).stdout


def fetch_manifest(repo, attempts=4, wait=15):
    """Read from the API, not raw.githubusercontent.com, which caches."""
    for attempt in range(1, attempts + 1):
        try:
            return gh("api", "-H", "Accept: application/vnd.github.raw+json",
                      f"repos/{repo}/contents/v1/manifest.json?ref=main")
        except subprocess.CalledProcessError:
            if attempt == attempts:
                raise
            time.sleep(wait)


def problem(generated_at, now):
    """Return why the timestamp is unacceptable, or None when it is fresh."""
    try:
        stamp = datetime.fromisoformat(generated_at)
        age = now - stamp
    except (TypeError, ValueError):
        return "The feed's `generated_at` is missing or unreadable."
    if age < -CLOCK_SKEW:
        return f"The feed's `generated_at` is in the future: {stamp:%Y-%m-%d %H:%M} UTC."
    if age > LIMIT:
        hours = age.total_seconds() / 3600
        return (f"The feed was last updated {hours:.1f} hours ago, at {stamp:%Y-%m-%d %H:%M} UTC. "
                f"The limit is {LIMIT.total_seconds() / 3600:.0f} hours.")
    return None


def open_issues(repo):
    """Only issues this workflow opened: anyone can open one in a public repository."""
    found = json.loads(gh("api", f"repos/{repo}/issues?state=open&labels={LABEL}&per_page=100"))
    return [item["number"] for item in found if item["user"]["login"] == BOT]


def report(repo, trouble, generated_at, run_url):
    """Open or close the outage issue; return the exit code."""
    issues = open_issues(repo)
    if trouble and issues:
        print(f"::warning::{trouble} Already reported in issue {issues[0]}.")
        return 0
    if trouble:
        print(f"::error::{trouble}")
        gh("label", "create", LABEL, "--repo", repo, "--force", "--color", "B60205",
           "--description", "The feed has stopped updating")
        body = (f"{trouble}\n\nThe bot or its server may be offline. Checks continue every 30 minutes. "
                f"This issue closes by itself when the feed updates again.\n\n{run_url}")
        gh("issue", "create", "--repo", repo, "--title", "The feed has stopped updating",
           "--label", LABEL, "--assignee", repo.split("/")[0], "--body", body)
        return 1
    for number in issues:
        gh("issue", "close", str(number), "--repo", repo, "--comment",
           f"The feed has recovered. It was last updated at {generated_at}.\n\n{run_url}")
        print(f"::notice::The feed has recovered. Closed issue {number}.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="do not open or close issues")
    parser.add_argument("--generated-at", help="test this timestamp instead of the live feed")
    args = parser.parse_args(argv)
    if args.generated_at and not args.check_only:
        parser.error("--generated-at needs --check-only")
    repo = os.environ.get("GITHUB_REPOSITORY", "HyperColossus/esports-data")
    generated_at = args.generated_at
    if generated_at is None:
        try:
            manifest = json.loads(fetch_manifest(repo))
        except ValueError:
            manifest = None
        generated_at = manifest.get("generated_at") if isinstance(manifest, dict) else None
    trouble = problem(generated_at, datetime.now(timezone.utc))
    print(trouble or f"The feed is up to date: {generated_at}")
    if args.check_only:
        return 1 if trouble else 0
    run_url = "{}/{}/actions/runs/{}".format(
        os.environ.get("GITHUB_SERVER_URL", "https://github.com"), repo, os.environ.get("GITHUB_RUN_ID", ""))
    return report(repo, trouble, generated_at, run_url)


if __name__ == "__main__":
    sys.exit(main())
