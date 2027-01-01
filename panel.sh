#!/bin/bash
# Build the MATE panel, its window list, its volume control, its power manager and Speech Dispatcher from Fedora's newest
# source, with the labels and fixes in panel-patches. Does nothing while the published packages have the same
# source and patches. The power manager's programs are checked with a system bus, as on a real system.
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
    dnf5 -q download --source mate-panel libwnck3 mate-media mate-power-manager speech-dispatcher
    ls'
[ "$(find "$work" -name '*.src.rpm' | wc -l)" = 5 ]
key=$( (ls "$work"; cat panel-patches/*.patch panel.sh) | sha256sum | cut -d' ' -f1)
# The power manager too: check.py can hold it back while the panel is published.
if [ "$(grep -cE "^  \"mate-(panel|power-manager)\": \".* $key\"" published.json)" = 2 ]; then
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
    for package in mate-panel libwnck3 mate-media mate-power-manager speech-dispatcher; do
        cp "/patches/$package.patch" /root/rpmbuild/SOURCES/
        # %autosetup in these specs applies every patch. This release number is higher than any of Fedora.
        sed -i -E "0,/^Source0:/s//Patch9999: $package.patch\nSource0:/; s/^Release:.*/Release: $RELEASE%{?dist}/" "$package.spec"
        dnf5 -qy builddep "$package.spec"
    done
    for package in mate-panel libwnck3 mate-media mate-power-manager speech-dispatcher; do
        rpmbuild -bb --define "debug_package %{nil}" "$package.spec" &
        builds+=($!)
    done
    for build in "${builds[@]}"; do wait "$build"; done
    cp /root/rpmbuild/RPMS/*/*.rpm /work/rpms/'
# Speech Dispatcher's needs the exact release of its library, so without it nobody who has it could update.
find "$work/rpms" -name "*-devel-[0-9]*.rpm" ! -name "speech-dispatcher-*" -delete
echo "$key" >"$output/panel-key"
cp "$work"/rpms/*.rpm "$output/x86_64/"
