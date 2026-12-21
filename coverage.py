"""Name each serrebidev app whose newest GitHub release has a Linux file but which is not packaged here.

Needs the gh command, signed in. Prints nothing when every Linux app is packaged.
"""
import json
import re
import subprocess
from pathlib import Path

# Not apps for this repository.
IGNORE = {"SerrebiOS-Repo-DNF", "SerrebiOS"}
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


if __name__ == "__main__":
    main()
