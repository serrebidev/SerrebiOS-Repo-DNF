"""Refresh github.json pins from each app's own GitHub releases.

Prints CHANGED when any pin moved, SAME otherwise. Run on any host with
Python 3; the auto-update pipeline runs it before every build.
"""
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

pins_path = Path(__file__).with_name("github.json")
pins = json.loads(pins_path.read_text())
changed = []

# ETag cache: a 304 answer costs no GitHub rate-limit quota, so the
# 10-minute check is nearly free when nothing upstream moved.
import os

cache_path = Path(os.environ.get("DNF_ETAG_CACHE", Path(__file__).with_name(".etags.json")))
try:
    cache = json.loads(cache_path.read_text())
except Exception:
    cache = {}


def fetch(url, headers):
    if url in cache:
        headers = {**headers, "If-None-Match": cache[url][0]}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request) as response:
            data = json.load(response)
            if response.headers.get("ETag"):
                cache[url] = [response.headers["ETag"], data]
                cache_path.write_text(json.dumps(cache))
            return data
    except urllib.error.HTTPError as error:
        if error.code == 304 and url in cache:
            return cache[url][1]
        raise


def latest(owner, repo, tag, testing=False):
    # Apps under a moving "latest" tag have no releases/latest entry.
    # Nightly-tracked apps (AccessiWeather: stable ships no Linux build)
    # follow the newest release of any kind.
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    if testing or tag.startswith("nightly"):
        url = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=1"
        return fetch(url, headers)[0]
    endpoint = "tags/latest" if tag == "latest" else "latest"
    url = f"https://api.github.com/repos/{owner}/{repo}/releases/{endpoint}"
    try:
        return fetch(url, headers)
    except urllib.error.HTTPError:
        # Prerelease-only projects have no releases/latest; take the newest.
        url = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=1"
        return fetch(url, headers)[0]


for full, (tag, filename, digest) in list(pins.items()):
    base = full.partition("@")[0]
    owner, _, repo = base.rpartition("/")
    owner, repo = owner or "serrebidev", repo or base
    release = latest(owner, repo, tag, testing="@" in full)
    version = tag.removeprefix("v")
    pattern = re.compile(re.escape(filename).replace(re.escape(version), r"[0-9A-Za-z][0-9A-Za-z.-]*"))
    matches = [a for a in release["assets"] if pattern.fullmatch(a["name"])]
    if not matches:  # version lives in the filename, not the moving tag
        template = re.escape(re.sub(r"[0-9]+(?:\.[0-9]+)+|[0-9]{4,}", "VERSION", filename))
        pattern = re.compile(template.replace("VERSION", r"[0-9A-Za-z][0-9A-Za-z.-]*"))
        matches = [a for a in release["assets"] if pattern.fullmatch(a["name"])]
    if len(matches) != 1:
        raise SystemExit(f"{repo}: expected one asset like {filename}, got {[a['name'] for a in matches]}")
    asset = matches[0]
    if not asset.get("digest"):  # older releases carry no API digest
        if asset["name"] == filename and release["tag_name"] == tag:
            asset = {**asset, "digest": digest}
        else:
            import hashlib
            with urllib.request.urlopen(asset["browser_download_url"]) as response:
                asset = {**asset, "digest": "sha256:" + hashlib.sha256(response.read()).hexdigest()}
    new = [release["tag_name"], asset["name"], asset["digest"]]
    if new != [tag, filename, digest]:
        pins[full] = new
        changed.append(f"{full}: {tag} -> {release['tag_name']}")

if changed:
    pins_path.write_text(json.dumps(pins, indent=2) + "\n")
    print("CHANGED")
    print("\n".join(changed))
else:
    print("SAME")
