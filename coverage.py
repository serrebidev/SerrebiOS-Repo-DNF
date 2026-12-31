"""Name each serrebidev app whose newest GitHub release has a Linux file but which is not packaged here, and each rolling
download that is older than its source.

Needs the gh command, signed in. Prints nothing when every Linux app is packaged.
"""
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from update import ROLLING

# Not apps for this repository.
IGNORE = {"SerrebiOS-Repo-DNF", "SerrebiOS", "linda", "whatSnap"}  # Linda comes from her newest source, in linda.json, and whatSnap from upstream
QUERY = """query($endCursor: String) { user(login: "serrebidev") {
  repositories(first: 100, after: $endCursor, ownerAffiliations: OWNER, privacy: PUBLIC, isArchived: false) {
    pageInfo { hasNextPage endCursor }
    nodes { name latestRelease { releaseAssets(first: 100) { nodes { name } } } } } } }"""


def is_linux(name):
    if re.search(r"darwin|macos|windows|source|[.]nvda-addon", name, re.I):
        return False
    return bool(re.search(r"linux|[.](deb|rpm|appimage|flatpak|orca-ext|tar[.](gz|xz|zst))$", name, re.I))


def gh(*args):
    return subprocess.check_output(["gh", "api", *args], text=True, encoding="utf-8", timeout=120)


def lagging(commits):
    """How many days ago the first commit arrived that a download lacks and that can change the program, or 0."""
    dates = [c["commit"]["committer"]["date"] for c in commits
             if not re.match(r"(ci|docs|chore|test)\b|merge |add dependabot", c["commit"]["message"], re.I)]
    if not dates:
        return 0
    return (datetime.now(timezone.utc) - datetime.fromisoformat(min(dates))).days


def stale(pins):
    for full, (tag, filename, _) in pins.items():
        name = full.partition("@")[0]
        repo = name if "/" in name else "serrebidev/" + name
        if tag in ROLLING:
            # The tag often stays on an old commit. Some releases name the commit they are built from, which can be
            # older than the file: two builds ran at once and the older one won. For the others the file's date counts.
            release = json.loads(gh(f"repos/{repo}/releases/tags/{tag}"))
            commit = release["target_commitish"]
            if re.fullmatch("[0-9a-f]{40}", commit):
                newer = json.loads(gh(f"repos/{repo}/compare/{commit}...HEAD"))["commits"]
            else:
                uploaded = next(a["updated_at"] for a in release["assets"] if a["name"] == filename)
                newer = json.loads(gh(f"repos/{repo}/commits?per_page=100&since={uploaded}"))
            if lagging(newer) >= 2:
                print(f"{full}: the {tag} download lacks newer commits. Build it from source in sourceapps.json")


def main():
    pins = json.loads(Path(__file__).with_name("github.json").read_text())
    updater = gh("repos/serrebidev/SerrebiOS/contents/overlay/usr/local/bin/serrebi-apps-update",
                 "-H", "Accept: application/vnd.github.raw")
    packaged = IGNORE | {full.partition("@")[0].rpartition("/")[2] for full in pins}
    packaged |= set(re.findall(r'"repo": "([^"]+)"', updater))
    rows = gh("graphql", "--paginate", "-f", "query=" + QUERY, "--jq",
              ".data.user.repositories.nodes[] | select(.latestRelease) | [.name, .latestRelease.releaseAssets.nodes[].name]")
    for name, *assets in map(json.loads, rows.splitlines()):
        if name not in packaged and any(map(is_linux, assets)):
            print(f"{name}: has a Linux release but is not packaged")
    stale(pins)


if __name__ == "__main__":
    main()
