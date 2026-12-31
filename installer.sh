#!/bin/bash
# Build the page of Fedora's installer with installer-disks.patch: it names each disk by serial number and partitions,
# and asks before it writes. Does nothing while the published package has the same source and patch.
# Usage: installer.sh OUTPUT_DIRECTORY
set -euo pipefail
shopt -s inherit_errexit  # or a mirror that is down would look like a change
: "${RELEASE:?Set RELEASE to YYYYMMDD.revision}"
output=$1
work=$(mktemp -d)
docker run --rm -v "$work:/work:z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install dnf5-plugins
    cd /work
    dnf5 -q download --source anaconda-webui
    ls'
[ "$(find "$work" -name '*.src.rpm' | wc -l)" = 1 ]
key=$( (ls "$work"; cat installer-disks.patch installer.sh) | sha256sum | cut -d' ' -f1)
echo "$key" >"$output/anaconda-webui-key"  # changed.py keeps the published package while this is the same
if grep -q "^  \"anaconda-webui\": \".* $key\"" published.json; then
    echo "The installer has not changed"
    exit 0
fi
mkdir "$work/rpms"
docker run --rm -e RELEASE -v "$work:/work:z" -v "$PWD:/repo:ro,z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install rpm-build dnf5-plugins
    rpm -i /work/*.src.rpm
    cp /repo/installer-disks.patch /root/rpmbuild/SOURCES/
    cd /root/rpmbuild/SPECS
    # This release number is higher than any of Fedora. The repository holds x86_64 packages only.
    sed -i -E "s/^Release:.*/Release: $RELEASE%{?dist}/; s/^BuildArch:.*/Patch9999: installer-disks.patch/; s/^%build$/patch -p1 --fuzz=0 <%{PATCH9999}\n\n%build/" anaconda-webui.spec
    grep -q ^Patch9999 anaconda-webui.spec
    grep -q "^patch -p1" anaconda-webui.spec
    dnf5 -qy builddep anaconda-webui.spec
    rpmbuild -bb --define "debug_package %{nil}" anaconda-webui.spec
    cp /root/rpmbuild/RPMS/x86_64/anaconda-webui-[0-9]*.rpm /work/rpms/
    rpm2cpio /work/rpms/*.rpm | cpio -i --quiet --to-stdout "*/anaconda-webui/index.js.gz" | gunzip | grep -q anaconda-disk-confirmation'
cp "$work"/rpms/*.rpm "$output/x86_64/"
