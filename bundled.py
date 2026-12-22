"""Record the newest release of each app the SerrebiOS updater downloads, so publish-update.sh sees new ones.

Usage: python3 bundled.py UPDATER STATE_FILE, where UPDATER is SerrebiOS's serrebi-apps-update.
An app that cannot be read, or whose files are still uploading, keeps the release in STATE_FILE.
"""
import http.client
import json
import re
import runpy
import sys
from pathlib import Path


def main(updater, state):
    known = json.loads(state.read_text()) if state.exists() else {}
    for app in updater["APPS"]:
        if app.get("github") or app["id"] == "teamtalk":  # pinned in github.json and teamtalk.json
            continue
        try:
            release = updater["latest"](app)
            names = [asset["name"] for asset in release["assets"]]
            name = next((n for n in names if re.fullmatch(app["asset"], n)), None)
            if not name or (app.get("key") and name + ".minisig" not in names):
                raise LookupError("the newest release has no complete Linux download")
            known[app["id"]] = release["tag_name"]
        except (OSError, LookupError, ValueError, http.client.HTTPException) as error:
            print(f"{app['id']}: {error}", file=sys.stderr)
    state.write_text(json.dumps(known, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(runpy.run_path(sys.argv[1]), Path(sys.argv[2]))
