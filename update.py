"""Refresh github.json pins from each app's own GitHub releases.

Prints CHANGED when any pin moved, SAME otherwise. Run on any host with
Python 3; the auto-update pipeline runs it before every build.
"""
import json
import re
import urllib.request
from pathlib import Path

pins_path = Path(__file__).with_name("github.json")
pins = json.loads(pins_path.read_text())
changed = []


def latest(repo):
    url = f"https://api.github.com/repos/serrebidev/{repo}/releases/latest"
    if repo == "FastSM":  # FastSM publishes under a moving "latest" tag
        url = "https://api.github.com/repos/serrebidev/FastSM/releases/tags/latest"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request) as response:
        return json.load(response)


for repo, (tag, filename, digest) in list(pins.items()):
    release = latest(repo)
    version = tag.removeprefix("v")
    pattern = re.compile(re.escape(filename).replace(re.escape(version), r"[0-9][0-9A-Za-z.-]*"))
    matches = [a for a in release["assets"] if pattern.fullmatch(a["name"])]
    if len(matches) != 1:
        raise SystemExit(f"{repo}: expected one asset like {filename}, got {[a['name'] for a in matches]}")
    asset = matches[0]
    new = [release["tag_name"], asset["name"], asset["digest"]]
    if new != [tag, filename, digest]:
        pins[repo] = new
        changed.append(f"{repo}: {tag} -> {release['tag_name']}")

if changed:
    pins_path.write_text(json.dumps(pins, indent=2) + "\n")
    print("CHANGED")
    print("\n".join(changed))
else:
    print("SAME")
