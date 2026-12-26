#!/usr/bin/python3
"""Play browser games that work with a screen reader: each game in GAMES has a command of its own, a link to this file.

Each opens in its own window of Chrome, Chromium or Brave, with a profile of its own that keeps the saved game.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

SHARE = "file:///usr/share/serrebios-browser-games"
PAGES = "https://matalvernaz.github.io"
# script runs in the page. release is a GitHub repository whose newest release has a user script for it.
GAMES = {
    "cookie-clicker-access": {"title": "Cookie Clicker Access", "url": "https://orteil.dashnet.org/cookieclicker/",
                              "release": "matalvernaz/Cookie-Clicker-Access", "comment": "Bake cookies, with the accessibility mod"},
    "trimps": {"title": "Trimps", "url": f"{SHARE}/trimps/index.html", "comment": "Lead the Trimps, an incremental game"},
    "autotrimps": {"title": "Trimps with AutoTrimps", "url": f"{SHARE}/trimps/index.html", "profile": "trimps",
                   "script": f"document.head.append(Object.assign(document.createElement('script'), {{src: '{PAGES}/AutoTrimps/AutoTrimps2.js'}}));",
                   "comment": "The same saved game, with the mod that plays for you"},
    "dodecadragons": {"title": "DodecaDragons", "url": f"{SHARE}/dodecadragons/index.html", "comment": "Grow your dragon and your empire"},
    "festerwood": {"title": "Festerwood", "url": f"{PAGES}/festerwood/", "comment": "Spread a disease, an idle game"},
    "goblin-inc": {"title": "Goblin Inc.", "url": f"{PAGES}/goblin-inc/", "comment": "Manage a corporate dungeon"},
    "magictap": {"title": "MagicTap", "url": f"{PAGES}/MagicTap/", "comment": "Gather mana, an idle game"},
    "space-company": {"title": "Space Company", "url": f"{PAGES}/SpaceCompany/", "comment": "Mine space, an incremental game"},
    "swarm-simulator": {"title": "Swarm Simulator", "url": f"{PAGES}/swarm/", "comment": "Grow a swarm of bugs"},
}
BROWSERS = ("google-chrome-stable", "chromium-browser", "brave-browser")


def fetch(address):
    with urllib.request.urlopen(address, timeout=15) as answer:
        return answer.read()


def user_script(repository, folder):
    """The newest user script, or the one from the last time when it cannot be downloaded."""
    script, version = folder / "mod.js", folder / "mod-version"
    try:
        release = json.loads(fetch(f"https://api.github.com/repos/{repository}/releases/latest"))
        if not script.exists() or not version.exists() or version.read_text() != release["tag_name"]:
            asset = next(one for one in release["assets"] if one["name"].endswith(".user.js"))
            data = fetch(asset["browser_download_url"])
            if asset["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
                raise ValueError("the download is damaged")
            script.write_bytes(data)
            version.write_text(release["tag_name"])
    except (OSError, ValueError, LookupError, StopIteration) as problem:
        if not script.exists():
            sys.exit(f"The mod could not be downloaded: {problem}")
        print(f"The mod was not updated: {problem}", file=sys.stderr)
    return script.read_text(encoding="utf-8")


def with_script(command, url, script):
    """Open url in the browser with script added to it, and wait until the browser is closed.

    It goes through the browser's debugging pipe, which no other program can reach. Chrome no longer loads extensions from a folder.
    Returns the function that sends the browser a request, and its process.
    """
    to_browser, requests = os.pipe()
    answers, from_browser = os.pipe()
    browser = subprocess.Popen(["/bin/sh", "-c", f'exec 3<&{to_browser} 4>&{from_browser}; exec "$@"', "sh", *command, "--remote-debugging-pipe",
                                "--app=data:text/html,Loading"], pass_fds=(to_browser, from_browser))
    os.close(to_browser)
    os.close(from_browser)
    stream, count = os.fdopen(answers, "rb"), 0

    def ask(method, session=None, **values):
        nonlocal count
        count += 1
        request = {"id": count, "method": method, "params": values} | ({"sessionId": session} if session else {})
        os.write(requests, json.dumps(request).encode() + b"\0")
        text = b""
        while part := stream.read(1):
            if part != b"\0":
                text += part
                continue
            answer, text = json.loads(text), b""
            if answer.get("id") == count:
                if "error" in answer:
                    raise OSError(answer["error"]["message"])
                return answer["result"]
        raise OSError("the browser did not start with the mod. Close this game's other window first")

    page = next(one for one in ask("Target.getTargets")["targetInfos"] if one["type"] == "page")
    session = ask("Target.attachToTarget", targetId=page["targetId"], flatten=True)["sessionId"]
    # Only in the game itself, not in the frames of advertisements.
    ask("Page.addScriptToEvaluateOnNewDocument", session,
        source=f"if (window === top && location.href.startsWith({json.dumps(url)})) addEventListener('load', () => {{\n{script}\n}});")
    ask("Page.enable", session)
    ask("Page.navigate", session, url=url)
    return lambda method, **values: ask(method, session, **values), browser, stream


def main():
    name = Path(sys.argv[0]).name
    if name not in GAMES:
        sys.exit("Start this as one of: " + ", ".join(GAMES))
    if os.getuid() == 0:
        sys.exit("Run this as yourself, not as root.")
    game = GAMES[name]
    browser = next(filter(None, map(shutil.which, BROWSERS)), None)
    if not browser:
        sys.exit("This needs Google Chrome, Chromium or Brave.")
    folder = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "serrebios-browser-games" / game.get("profile", name)
    folder.mkdir(parents=True, exist_ok=True)
    command = [browser, f"--user-data-dir={folder}", "--force-renderer-accessibility", "--no-first-run", "--no-default-browser-check",
               "--password-store=basic", "--allow-file-access-from-files"]
    script = user_script(game["release"], folder) if "release" in game else game.get("script")
    if not script:
        os.execv(browser, [*command, f"--app={game['url']}"])
    _, process, stream = with_script(command, game["url"], script)
    while stream.read(65536):  # the browser would stop if nobody read this
        pass
    sys.exit(process.wait())


if __name__ == "__main__":
    try:
        main()
    except OSError as problem:
        sys.exit(f"The game did not open: {problem}")
