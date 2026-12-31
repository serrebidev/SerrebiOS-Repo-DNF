"""Move the sourceapps.json pins to the newest upstream commits.

These programs publish no usable releases, so each pin is a commit:
[repository, commit, version], where version is that commit's date as
YYYYMMDD. build.py's "sourceapps" target builds the RPMs from these
commits, and the rising RPM release number makes even a same-date
commit an upgrade. Prints CHANGED when any pin moved, SAME otherwise.
linda.json has the same form: python3 sourceapps.py linda.json
A fourth value is the number of an upstream GitHub pull request to include while
it is open: the pin is then the newest commit with it merged, as GitHub merges it.
For Linda it can be several, as {number: commit}. The pin is then upstream's newest
commit, and linda.py merges the newest commits of those that are still open. They
never hold that commit back.
"""
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

pins_path = Path(__file__).with_name(sys.argv[1] if len(sys.argv) > 1 else "sourceapps.json")
pins = json.loads(pins_path.read_text())
changed = []


def github(url, path):
    repo = url.removeprefix("https://github.com/").removesuffix(".git")
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}",
                                     headers={"Accept": "application/vnd.github+json"})
    import os
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", "Bearer " + (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")))
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def merged_with(url, number):
    """The newest commit with the pull request merged, or None once it is merged or closed."""
    for wait in (5, 15, 0):
        pull = github(url, f"pulls/{number}")
        if pull["state"] != "open":
            return None
        if pull["mergeable"]:
            return pull["merge_commit_sha"]
        if pull["mergeable"] is False:
            raise ValueError(f"pull request {number} conflicts with upstream")
        time.sleep(wait)  # GitHub merges again when it is asked after upstream has moved.
    raise ValueError(f"GitHub has not merged pull request {number} yet")


def open_pulls(url, pulls):
    """The newest commits of the pull requests that are still open. One that GitHub does not answer for stays as it is."""
    heads = {}
    for number, head in pulls.items():
        try:
            pull = github(url, f"pulls/{number}")
            if pull["state"] == "open":
                heads[number] = pull["head"]["sha"]
        except (OSError, LookupError, ValueError, http.client.HTTPException) as error:
            print(f"pull request {number}: {error}", file=sys.stderr)
            heads[number] = head
    return heads


def commit_date(url, sha):
    if "github.com" in url:
        return github(url, f"commits/{sha}")["commit"]["committer"]["date"][:10].replace("-", "")
    work = Path("/tmp/sourceapps-date")
    subprocess.run(["rm", "-rf", str(work)], check=True)
    subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(work)], check=True, timeout=300)
    date = subprocess.check_output(["git", "-C", str(work), "log", "-1", "--format=%cs"], text=True).strip()
    subprocess.run(["rm", "-rf", str(work)], check=True)
    return date.replace("-", "")


for app, (url, pinned, _version, *pull) in list(pins.items()):
    try:
        several = pull[0] if pull and isinstance(pull[0], dict) else None
        sha = merged_with(url, pull[0]) if pull and several is None else None
        if sha is None:
            pull = []
            sha = subprocess.check_output(["git", "ls-remote", url, "HEAD"], text=True, timeout=60).split()[0]
        assert re.fullmatch(r"[0-9a-f]{40}", sha)
        if several:
            heads = open_pulls(url, several)
            pull = [heads] if heads else []
        if sha == pinned and pull == ([several] if several else pull):
            continue
        new = [url, sha, commit_date(url, sha), *pull]
    except (OSError, LookupError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
        print(f"{app}: {error}", file=sys.stderr)  # the old pin stays
        continue
    if pins[app] != new:
        pins[app] = new
        changed.append(f"{app}: -> {sha[:12]} ({new[2]})")

if changed:
    pins_path.write_text(json.dumps(pins, indent=2) + "\n")
    print("CHANGED")
    print("\n".join(changed))
else:
    print("SAME")
