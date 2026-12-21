"""Move the teamtalk.json pin to the newest stable TeamTalk for Linux and save its archive.

TeamTalk is not on GitHub: the download page at bearware.dk names the current
stable Ubuntu x86_64 build, and BearWare refuses the builders' addresses, so
each version's archive is also kept with our release.
Usage: RELEASE=20261220.1 python3 teamtalk.py DOWNLOAD_DIRECTORY
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

pin_path = Path(__file__).with_name("teamtalk.json")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "serrebi-teamtalk"})
    with urllib.request.urlopen(request, timeout=300) as reply:
        return reply.read()


page = fetch("https://bearware.dk/?page_id=353").decode()
match = re.search(r'https://bearware\.dk/teamtalk/v(\d+(?:\.\d+)+)/(teamtalk-v\1-ubuntu26-x86_64\.tgz)"', page)
if not match:
    raise SystemExit("no stable TeamTalk Linux x86_64 download on BearWare")
version, name = match.group(1), match.group(2)
# Always save the archive: the build uses this copy, because BearWare
# refuses the build container's own download.
data = fetch(match.group(0)[:-1])
(Path(sys.argv[1]) / name).write_bytes(data)
if version == json.loads(pin_path.read_text())["version"]:
    print("SAME")
else:
    pin = {"version": version, "url": match.group(0)[:-1], "release": os.environ["RELEASE"],
           "sha256": hashlib.sha256(data).hexdigest()}
    pin_path.write_text(json.dumps(pin, indent=2) + "\n")
    print("CHANGED", version)
