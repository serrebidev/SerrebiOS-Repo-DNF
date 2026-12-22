"""Move the sona.json pins to the newest chasecichorz commits.

The Sona programs publish no GitHub releases, so each pin is a commit:
[repository, commit, version], where version is that commit's date as
YYYYMMDD. build.py's "sona" target builds the RPMs from these commits, and
the rising RPM release number makes even a same-date commit an upgrade.
Prints CHANGED when any pin moved, SAME otherwise.
"""
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

APPS = {
    "sona-tools": "chasecichorz/Sona",
    "sona-media-center": "chasecichorz/sona-media-center",
    "sona-mud": "chasecichorz/sona-mud",
    "postroom": "chasecichorz/postroom",
}
# The Sona repository is a whole operating system with many commits a day. Only a commit to a file build.py
# packages is an update.
FILES = {"sona-tools": ("sona-tools/sona-sound", "dictate-worker.py", "LICENSE")}
pins_path = Path(__file__).with_name("sona.json")
pins = json.loads(pins_path.read_text()) if pins_path.exists() else {}
changed = []


def commits(repo, query):
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/commits{query}",
                                     headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", "Bearer " + (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")))
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def newest(app, repo):
    if app in FILES:
        commit = max((commits(repo, f"?per_page=1&path={path}")[0] for path in FILES[app]),
                     key=lambda c: c["commit"]["committer"]["date"])
    else:
        sha = subprocess.check_output(
            ["git", "ls-remote", f"https://github.com/{repo}.git", "HEAD"], text=True, timeout=60).split()[0]
        assert re.fullmatch(r"[0-9a-f]{40}", sha)
        if app in pins and sha == pins[app][1]:
            return pins[app]
        commit = commits(repo, "/" + sha)
    return [repo, commit["sha"], commit["commit"]["committer"]["date"][:10].replace("-", "")]


for app, repo in APPS.items():
    try:
        new = newest(app, repo)
    except (OSError, LookupError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
        print(f"{app}: {error}", file=sys.stderr)  # the old pin stays
        continue
    if app in pins and new[2] < pins[app][2]:
        continue  # DNF never installs an older version over a newer one
    if pins.get(app) != new:
        pins[app] = new
        changed.append(f"{app}: -> {new[1][:12]} ({new[2]})")

if changed:
    pins_path.write_text(json.dumps(pins, indent=2) + "\n")
    print("CHANGED")
    print("\n".join(changed))
else:
    print("SAME")
