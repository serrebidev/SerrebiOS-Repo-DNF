"""Move the mewpark.json pin to the newest MewPark for Linux, stable or beta, and save its archive.

MewPark's download needs a Brynify account: set BRYNIFY_USERNAME and BRYNIFY_PASSWORD.
Usage: RELEASE=20261224.1 python3 mewpark.py DOWNLOAD_DIRECTORY
"""
import hashlib
import html
import http.cookiejar
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

site = "https://account.brynify.me"


def numbers(version):
    return [int(part) for part in version.split(".")]


def newest(page):
    """The version, address and SHA-256 of the newest Linux archive in any channel, or None without one."""
    text = html.unescape(re.sub(r"<(?!a\s)[^>]+>", " ", page))  # keep only the links
    found = re.findall(r'href="(/downloads/file/[0-9]+)"[^>]*>[^<]*?Mewpark-([0-9]+(?:\.[0-9]+)*)-linux\.tar\.gz'
                       r"[^<]*?SHA-256\s+([0-9a-f]{64})", text)
    links = re.findall(r"<a\s[^>]*>[^<]*mewpark[^<]*linux", page, re.I)
    if "MewPark:" not in page or len(links) != len(found):
        raise SystemExit("cannot read the MewPark downloads page: the sign-in failed or the page changed")
    if not found:  # The page lists the newest versions only, and some come without a Linux archive.
        return None
    link, version, sha256 = max(found, key=lambda item: numbers(item[1]))
    return version, site + link, sha256


def main(folder):
    pin_path = Path(__file__).with_name("mewpark.json")
    session = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    login = {"next": "/downloads", "username": os.environ["BRYNIFY_USERNAME"], "password": os.environ["BRYNIFY_PASSWORD"]}
    session.open(site + "/login", urllib.parse.urlencode(login).encode(), timeout=60).close()
    with session.open(site + "/downloads", timeout=60) as reply:
        found = newest(reply.read().decode())
    pinned = json.loads(pin_path.read_text())["version"]
    if not found or numbers(found[0]) <= numbers(pinned):
        print("SAME" if found else f"SAME, no Linux archive is listed: keeping {pinned}")
        return
    version, link, sha256 = found
    with session.open(link, timeout=300) as reply:
        data = reply.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit("MewPark's archive does not match its SHA-256")
    (folder / f"mewpark-linux-{version}.tar.gz").write_bytes(data)
    pin_path.write_text(json.dumps({"version": version, "release": os.environ["RELEASE"], "sha256": sha256}, indent=2) + "\n")
    print("CHANGED", version)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
