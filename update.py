"""Refresh github.json pins from each app's own GitHub releases.

Prints CHANGED when any pin moved, SAME otherwise. A pin whose release cannot be
read, or has no Linux file yet, stays as it is and is named on stderr. Run on any host with
Python 3; the auto-update pipeline runs it before every build.
"""
import http.client
import json
import re
import sys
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
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
            if response.headers.get("ETag"):
                cache[url] = [response.headers["ETag"], data]
                cache_path.write_text(json.dumps(cache))
            return data
    except urllib.error.HTTPError as error:
        if error.code == 304 and url in cache:
            return cache[url][1]
        raise


# Releases that keep their name and get a new build after every change.
ROLLING = ("latest", "nightly")


def candidates(owner, repo, tag, testing=False):
    """The releases a pin may move to, newest first."""
    # Apps under a moving "latest" tag have no releases/latest entry.
    # Nightly-tracked apps (AccessiWeather: stable ships no Linux build)
    # follow the newest release of any kind.
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    base = f"https://api.github.com/repos/{owner}/{repo}/releases"
    if testing or tag.startswith("nightly-"):
        return fetch(base + "?per_page=10", headers)
    if repo == "fabric-api":
        # One repository serves every Minecraft version, so take the one the mod is built for.
        minecraft = pins["blindgoofball/united-Minecraft"][0].partition("+mc")[2]
        return [r for r in fetch(base + "?per_page=50", headers)
                if not r["prerelease"] and r["tag_name"].endswith("+" + minecraft)]
    try:
        return [fetch(base + (f"/tags/{tag}" if tag in ROLLING else "/latest"), headers)]
    except urllib.error.HTTPError as error:
        if error.code != 404:  # a rate limit must not move a stable app to a prerelease
            raise
        # Prerelease-only projects have no releases/latest; take the newest.
        return fetch(base + "?per_page=10", headers)


def find_asset(release, tag, filename):
    """The release's one asset named like filename with another version, or None."""
    version = tag.removeprefix("v")
    template = re.escape(re.sub(r"[0-9]+(?:\.[0-9]+)+|[0-9]{4,}", "VERSION", filename))
    for pattern in (re.escape(filename).replace(re.escape(version), r"[0-9A-Za-z][0-9A-Za-z.-]*"),
                    # version lives in the filename, not the moving tag
                    template.replace("VERSION", r"[0-9A-Za-z][0-9A-Za-z.-]*")):
        matches = [a for a in release["assets"]
                   if a.get("state", "uploaded") == "uploaded" and re.fullmatch(pattern, a["name"])]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def newest(full, tag, filename, digest):
    base = full.partition("@")[0]
    owner, _, repo = base.rpartition("/")
    owner, repo = owner or "serrebidev", repo or base
    # @neoforge and @addon are second files of a stable release, not testing builds.
    for release in candidates(owner, repo, tag, testing=full.endswith("@testing")):
        asset = find_asset(release, tag, filename)
        if asset:
            break
    else:
        raise LookupError(f"no single file like {filename} in the newest release")
    if not asset.get("digest"):  # older releases carry no API digest
        if asset["name"] == filename and release["tag_name"] == tag:
            asset = {**asset, "digest": digest}
        else:
            import hashlib
            with urllib.request.urlopen(asset["browser_download_url"], timeout=300) as response:
                asset = {**asset, "digest": "sha256:" + hashlib.sha256(response.read()).hexdigest()}
    return [release["tag_name"], asset["name"], asset["digest"]]


# Forks packaged only until upstream has the Linux file, and the release and file to look for there.
UPSTREAM = {"whatSnap": ("aryanchoudharypro/whatSnap", "latest", "whatSnap.tar.gz")}


def main():
    for fork, (upstream, tag, filename) in UPSTREAM.items():
        if fork in pins:
            try:
                pins[upstream] = newest(upstream, tag, filename, pins[fork][2])
            except (OSError, LookupError, ValueError, http.client.HTTPException):
                continue  # not there yet
            changed.append(f"{fork}: {pins.pop(fork)[0]} -> {upstream} {pins[upstream][0]}")
    # Fabric API goes last: it follows the Minecraft version of the mod's pin.
    for full, pin in sorted(pins.items(), key=lambda item: item[0].startswith("FabricMC/")):
        try:
            new = newest(full, *pin)
        except (OSError, LookupError, ValueError, http.client.HTTPException) as error:
            # Often a release still uploading its files. It must not hold back the other apps.
            print(f"{full}: {error}", file=sys.stderr)
            continue
        if new != pin:
            pins[full] = new
            changed.append(f"{full}: {pin[0]} -> {new[0]}")
    if changed:
        pins_path.write_text(json.dumps(pins, indent=2) + "\n")
        print("CHANGED")
        print("\n".join(changed))
    else:
        print("SAME")


if __name__ == "__main__":
    main()
