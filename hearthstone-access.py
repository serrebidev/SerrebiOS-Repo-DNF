#!/usr/bin/python3
"""Fetch, stage and apply the Hearthstone Access community patch.

The patch itself is never redistributed here. Like the community patcher
(github.com/leibylucw/hearthstone-access-patcher), this downloads the current
patch zip from hearthstoneaccess.com at run time: it asks the project's
release-channels API for the stable channel's latest release, and falls back
to the patcher's own fallback URL if the API cannot be reached.

Usage:
  serrebi-hearthstone-access          stage the current patch (default)
  serrebi-hearthstone-access stage    stage the current patch
  serrebi-hearthstone-access apply    stage the current patch, then copy it
                                      into the Hearthstone folder if the game
                                      is installed in the games prefix. Uses
                                      the copy staged earlier when offline

Re-run after every Hearthstone update. Safe to re-run; no prompts.
Never touches ~/.wine (that prefix belongs to Linda, the screen reader).
"""
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

API = "https://hearthstoneaccess.com/api/v1/release-channels"
FALLBACK_URL = "https://hearthstoneaccess.com/files/pre_patch.zip"
STAGED = Path.home() / ".local/share/hearthstone-access/prepatch.zip"
FOLDERS = ("accessibility", "hearthstone_data", "strings")
GAME_CANDIDATES = (
    Path.home() / ".local/wine64/drive_c/Program Files (x86)/Hearthstone",
    Path.home() / ".local/wine64/drive_c/Program Files/Hearthstone",
)


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "serrebi-hearthstone-access"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def current_release():
    """Return (url, label) for the stable channel, or the fallback URL."""
    try:
        channels = fetch_json(API)
    except Exception:
        return FALLBACK_URL, ""
    for channel in channels:
        if channel.get("name") == "stable" and channel.get("latest_release"):
            latest = channel["latest_release"]
            label = f"Hearthstone Access patch for Hearthstone {latest['hearthstone_version']}"
            if latest.get("accessibility_version"):
                label += f" (accessibility version {latest['accessibility_version']})"
            return latest["url"], label
    return FALLBACK_URL, ""


def check_patch(path):
    """Fail loudly unless path is a zip whose patch folder holds exactly the three patch folders."""
    if not zipfile.is_zipfile(path):
        fail(f"{path} is not a zip file. Nothing was staged.")
    with zipfile.ZipFile(path) as archive:
        bad = archive.testzip()
        if bad is not None:
            fail(f"the downloaded zip is corrupt at {bad}. Nothing was staged.")
        top = set()
        for name in archive.namelist():
            if name.lower().startswith("patch/"):
                rest = name[len("patch/"):]
                if rest:
                    top.add(rest.split("/")[0].lower())
    if top != set(FOLDERS):
        fail("the downloaded zip does not contain patch folders "
             f"{', '.join(FOLDERS)} (found: {', '.join(sorted(top)) or 'none'}). Nothing was staged.")


def stage():
    url, label = current_release()
    STAGED.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading the current Hearthstone Access patch from {url}")
    with tempfile.NamedTemporaryFile(dir=STAGED.parent, suffix=".zip", delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "serrebi-hearthstone-access"})
            with urllib.request.urlopen(request, timeout=300) as response:
                shutil.copyfileobj(response, temp)
        except Exception as error:
            temp_path.unlink(missing_ok=True)
            fail(f"download failed: {error}")
    try:
        check_patch(temp_path)
    except SystemExit:
        temp_path.unlink(missing_ok=True)
        raise
    temp_path.replace(STAGED)
    STAGED.chmod(0o644)
    size = STAGED.stat().st_size
    if label:
        print(f"Staged {label}")
    else:
        print("Staged the Hearthstone Access patch (version not reported by the download source)")
    print(f"Saved to {STAGED} ({size} bytes)")
    return STAGED


def apply_patch():
    try:
        stage()  # always: after a game update an older staged patch no longer fits
    except SystemExit:
        if not STAGED.exists():
            raise
        check_patch(STAGED)
        print("Using the patch staged earlier. It may be older than the game.")
    game = next((path for path in GAME_CANDIDATES if path.is_dir()), None)
    if game is None:
        print("Hearthstone is not installed in the games prefix yet.")
        print(f"The patch is staged at {STAGED} and staging is done.")
        print("Applying is the one step that waits for the game: install Hearthstone in the "
              "~/.local/wine64 prefix, then run: serrebi-hearthstone-access apply")
        return
    with tempfile.TemporaryDirectory() as temp:
        with zipfile.ZipFile(STAGED) as archive:
            archive.extractall(temp)
        patch = next((entry for entry in Path(temp).iterdir()
                      if entry.is_dir() and entry.name.lower() == "patch"), None)
        if patch is None:
            fail("the staged zip has no patch folder. Nothing was applied.")
        by_lower = {entry.name.lower(): entry for entry in patch.iterdir()}
        for folder in FOLDERS:
            source = by_lower[folder]
            shutil.copytree(source, game / source.name, dirs_exist_ok=True)
    print(f"Applied the Hearthstone Access patch to {game}")
    print("Copied folders: " + ", ".join(FOLDERS))


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if action == "stage":
        stage()
    elif action == "apply":
        apply_patch()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
