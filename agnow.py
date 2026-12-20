"""Move the agnow.json pin to the newest AGNow client for Linux and save its archive.

AGNow's download needs an account: set AGNOW_USERNAME and AGNOW_PASSWORD.
Usage: RELEASE=20261220.1 python3 agnow.py DOWNLOAD_DIRECTORY
"""
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

site = "https://agnow.brynify.me/api/"
pin_path = Path(__file__).with_name("agnow.json")
session = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
login = json.dumps({"username": os.environ["AGNOW_USERNAME"], "password": os.environ["AGNOW_PASSWORD"]}).encode()
session.open(urllib.request.Request(site + "login", login, {"Content-Type": "application/json"}), timeout=60).close()
with session.open(site + "linuxclient", timeout=60) as reply:
    version = json.load(reply)["version"]
if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version):
    raise SystemExit(f"unexpected AGNow version: {version!r}")
if version == json.loads(pin_path.read_text())["version"]:
    print("SAME")
else:
    name = f"agnow-linux-{version}.tar.gz"
    with session.open(site + "linuxclient/file/" + name, timeout=300) as reply:
        data = reply.read()
    (Path(sys.argv[1]) / name).write_bytes(data)
    pin = {"version": version, "release": os.environ["RELEASE"], "sha256": hashlib.sha256(data).hexdigest()}
    pin_path.write_text(json.dumps(pin, indent=2) + "\n")
    print("CHANGED", version)
