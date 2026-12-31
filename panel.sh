#!/bin/bash
# Build the MATE panel, its window list and its volume control from Fedora's newest source, with the labels in
# panel-patches that screen readers need. Does nothing while the published packages have the same source and labels.
# Usage: panel.sh OUTPUT_DIRECTORY
set -euo pipefail
shopt -s inherit_errexit  # or a mirror that is down would look like a change
: "${RELEASE:?Set RELEASE to YYYYMMDD.revision}"
output=$1
work=$(mktemp -d)
docker run --rm -v "$work:/work:z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install dnf5-plugins
    cd /work
    dnf5 -q download --source mate-panel libwnck3 mate-media
    ls'
[ "$(find "$work" -name '*.src.rpm' | wc -l)" = 3 ]
key=$( (ls "$work"; cat panel-patches/*.patch panel.sh) | sha256sum | cut -d' ' -f1)
if grep -q "^  \"mate-panel\": \".* $key\"" published.json; then
    echo "The panel has not changed"
    exit 0
fi
mkdir "$work/rpms"
docker run --rm -e RELEASE -v "$work:/work:z" -v "$PWD/panel-patches:/patches:ro,z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install rpm-build dnf5-plugins
    rpm -i /work/*.src.rpm
    # The mail button: SerrebiOS has Evolution, not Thunderbird.
    sed -i "s/mozilla-thunderbird.desktop/org.gnome.Evolution.desktop/" /root/rpmbuild/SOURCES/mate-panel_fedora*.layout
    grep -q org.gnome.Evolution.desktop /root/rpmbuild/SOURCES/mate-panel_fedora-40.layout
    cd /root/rpmbuild/SPECS
    for package in mate-panel libwnck3 mate-media; do
        cp "/patches/$package.patch" /root/rpmbuild/SOURCES/
        # %autosetup in these specs applies every patch. This release number is higher than any of Fedora.
        sed -i -E "0,/^Source0:/s//Patch9999: $package.patch\nSource0:/; s/^Release:.*/Release: $RELEASE%{?dist}/" "$package.spec"
        dnf5 -qy builddep "$package.spec"
    done
    for package in mate-panel libwnck3 mate-media; do
        rpmbuild -bb --define "debug_package %{nil}" "$package.spec" &
        builds+=($!)
    done
    for build in "${builds[@]}"; do wait "$build"; done
    cp /root/rpmbuild/RPMS/x86_64/*.rpm /work/rpms/'
rm "$work"/rpms/*-devel-[0-9]*.rpm
echo "$key" >"$output/panel-key"
cp "$work"/rpms/*.rpm "$output/x86_64/"
