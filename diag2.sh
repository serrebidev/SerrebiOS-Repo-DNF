#!/bin/bash
# Temporary diagnostic: run check.py's INSIDE for speech-dispatcher-doc with tracing, in the real check image.
set -e
docker build -q -t serrebi-check:45 -f Dockerfile.check .
mkdir -p work/new
docker run --rm -e RELEASE=20261231.99 -v "$PWD:/repo:ro" -v "$PWD/work/new:/new" fedora:45 bash -ec '
  printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
  dnf5 -qy install dnf5-plugins rpm-build
  cd /tmp
  dnf5 -q download --source speech-dispatcher
  rpm -i *.src.rpm
  cp /repo/panel-patches/speech-dispatcher.patch /root/rpmbuild/SOURCES/
  cd /root/rpmbuild/SPECS
  sed -i -E "0,/^Source0:/s//Patch9999: speech-dispatcher.patch\nSource0:/; s/^Release:.*/Release: $RELEASE%{?dist}/" speech-dispatcher.spec
  dnf5 -qy builddep speech-dispatcher.spec
  rpmbuild -bb --define "debug_package %{nil}" speech-dispatcher.spec
  cp /root/rpmbuild/RPMS/*/*.rpm /new/
  ls /new
'
python3 - <<'EOF'
import re
from pathlib import Path
inside = re.search(r'INSIDE = r"""\n(.*?)\n"""', Path("check.py").read_text(), re.S).group(1)
inside = inside.replace('rpm -ql "$name" 2>/dev/null | sort >/tmp/old.files',
 'rpm -ql "$name" 2>/dev/null | sort >/tmp/old.files\n'
 'echo "DIAG old install log tail:"; tail -n 5 /tmp/old.log; echo "DIAG old rpm: $(rpm -q "$name" 2>&1)"; echo "DIAG old.files:"; cat /tmp/old.files')
inside = inside.replace('[ -z "${owners:-}" ] || { echo "BROKEN contains files that belong to Fedora packages: $owners"; exit; }',
 'echo "DIAG files=[$files] owners=[${owners:-}]"\n[ -z "${owners:-}" ] || { echo "BROKEN contains files that belong to Fedora packages: $owners"; exit; }')
assert "DIAG files" in inside and "DIAG old" in inside
Path("work/inside.sh").write_text(inside)
EOF
cp work/inside.sh inside.sh
docker run --rm --security-opt label=disable -v "$PWD:/repo:ro" -v "$PWD/work/new:/new:ro" serrebi-check:45 bash /repo/inside.sh speech-dispatcher-doc speech-dispatcher-doc-0.12.1-20261231.99.fc45.noarch 2>&1 | tail -50
