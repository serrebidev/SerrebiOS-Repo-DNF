"""Move the sona.json pins to the newest chasecichorz commits.

These programs are built from the newest upstream commit, also where there are releases. Each pin is a commit:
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
import urllib.error
import urllib.request
from pathlib import Path

APPS = {
    "sona-tools": "sona-linux/Sona",
    "sona-media-center": "sona-linux/sona-media-center",
    "sona-mud": "sona-linux/sona-mud",
    "postroom": "sona-linux/postroom",
    "alt-f4-closer": "sona-linux/alt-f4-closer",
    "audiovault-desktop": "sona-linux/audiovault-desktop",
    "codex-access": "sona-linux/codex-access",
    "fun-with-language": "sona-linux/fun-with-language",
    "sona-chat": "sona-linux/barnard-window",
    "sona-chat-engine": "sona-linux/sona-chat",
    "sona-jukebox": "sona-linux/sona-jukebox",
    "sona-magnifier": "sona-linux/sona-magnifier",
    "sona-sonobus": "sona-linux/sonobus-window",
    "sona-studio": "sona-linux/sona-studio",
    "sona-telegram": "sona-linux/sona-telegram",
    "sona-virtual-machines": "sona-linux/sona-virtual-machines",
    "sonobus": "sona-linux/sonobus",
    "sound-packs": "sona-linux/sound-packs",
    "space-battles": "sona-linux/space-battles",
    "station": "sona-linux/station",
    "talking-maps": "sona-linux/talking-maps",
    "teamtalk-bot": "sona-linux/teamtalk-bot",
    "virtual-cables": "sona-linux/virtual-cables",
}
# The Sona repository is a whole operating system with many commits a day. Only a commit to a file build.py
# packages is an update.
FILES = {"sona-tools": ("sona-tools/sona-sound", "dictate-worker.py", "LICENSE")}
# Our open pull requests: the fork's branch is built while it holds upstream's newest commit and more. Once upstream
# merges it, or moves on without it, upstream's own commits are built again.
AHEAD = {"sona-telegram": ("serrebidev", "fix/slow-window-switch")}
pins_path = Path(__file__).with_name("sona.json")
pins = json.loads(pins_path.read_text()) if pins_path.exists() else {}
changed = []


def commits(repo, query):
    return github(f"{repo}/commits{query}")


def github(path):
    request = urllib.request.Request(f"https://api.github.com/repos/{path}",
                                     headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", "Bearer " + (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")))
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def ahead(app, repo):
    """The pin of our branch, or None when upstream has everything or has moved on."""
    owner, branch = AHEAD[app]
    try:
        change = github(f"{repo}/compare/HEAD...{owner}:{branch}")
    except urllib.error.HTTPError as error:
        if error.code == 404:  # the branch is gone after its merge
            return None
        raise
    if change["status"] != "ahead":
        return None
    commit = change["commits"][-1]
    return [f"{owner}/{repo.split('/')[1]}", commit["sha"], commit["commit"]["committer"]["date"][:10].replace("-", "")]


def newest(app, repo):
    if app in AHEAD and (pin := ahead(app, repo)):
        return pin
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
