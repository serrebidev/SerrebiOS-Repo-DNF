#!/bin/bash
# Google Drive in Caja through Online Accounts, which GNOME and Fedora took out in Fedora 44. Built from
# Fedora's newest source: gnome-online-accounts with its own switch for Google files on, and serrebios-gvfs-google, the
# one program GVfs lacks for it, from gvfs-google.patch. GVfs itself stays Fedora's. Drop both when Fedora has
# gvfsd-google again. gnome-online-accounts-gtk, the window, gets the keyboard and names for screen readers.
# Does nothing while the published packages have the same source.
# Usage: googledrive.sh OUTPUT_DIRECTORY
set -euo pipefail
shopt -s inherit_errexit  # or a mirror that is down would look like a change
: "${RELEASE:?Set RELEASE to YYYYMMDD.revision}"
output=$1
work=$(mktemp -d)
docker run --rm -v "$work:/work:z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install dnf5-plugins
    cd /work
    dnf5 -q download --source gnome-online-accounts gnome-online-accounts-gtk gvfs
    ls'
[ "$(find "$work" -name '*.src.rpm' | wc -l)" = 3 ]
key=$( (ls "$work"; cat gnome-online-accounts-gtk.patch gvfs-google.patch gvfs-google.spec googledrive.sh) | sha256sum | cut -d' ' -f1)
if grep -q "^  \"serrebios-gvfs-google\": \".* $key\"" published.json; then
    echo "Google Drive has not changed"
    exit 0
fi
mkdir "$work/rpms"
docker run --rm -e RELEASE -v "$work:/work:z" -v "$PWD:/repo:ro,z" fedora:45 bash -ec '
    printf "minrate=300k\ntimeout=15\n" >>/etc/dnf/dnf.conf
    dnf5 -qy install rpm-build dnf5-plugins
    rpm -i /work/*.src.rpm
    cp /repo/gvfs-google.patch /repo/gnome-online-accounts-gtk.patch /root/rpmbuild/SOURCES/
    cd /root/rpmbuild/SPECS
    # This release number is higher than any of Fedora.
    grep -q "^%meson " gnome-online-accounts.spec
    sed -i -E "s/^Release:.*/Release: $RELEASE%{?dist}/; s/^%meson /%meson -Dgoogle_files=true /" gnome-online-accounts.spec
    # %autosetup in this one applies every patch.
    sed -i -E "s/^Release:.*/Release: $RELEASE%{?dist}/; 0,/^Source:/s//Patch9999: gnome-online-accounts-gtk.patch\nSource:/" gnome-online-accounts-gtk.spec
    grep -q ^Patch9999 gnome-online-accounts-gtk.spec
    version=$(rpmspec -q --srpm --qf "%{version}" gvfs.spec)
    accounts=$(rpmspec -q --srpm --qf "%{version}-%{release}" gnome-online-accounts.spec)
    window=$(rpmspec -q --srpm --qf "%{version}-%{release}" gnome-online-accounts-gtk.spec)
    sed "s/@VERSION@/$version/; s/@RELEASE@/$RELEASE/; s/@ACCOUNTS@/$accounts/; s/@WINDOW@/$window/" /repo/gvfs-google.spec >gvfs-google.spec
    dnf5 -qy builddep gnome-online-accounts.spec gnome-online-accounts-gtk.spec gvfs-google.spec
    for package in gnome-online-accounts gnome-online-accounts-gtk gvfs-google; do
        rpmbuild -bb --define "debug_package %{nil}" "$package.spec"
    done
    # Without this permission a Google account offers no files.
    rpm2cpio /root/rpmbuild/RPMS/x86_64/gnome-online-accounts-libs-*.rpm | cpio -i --quiet --to-stdout "*/libgoa-backend-1.0.so.2.*" | grep -aq auth/drive
    cp /root/rpmbuild/RPMS/x86_64/*.rpm /work/rpms/'
rm "$work"/rpms/*-devel-[0-9]*.rpm
echo "$key" >"$output/googledrive-key"
cp "$work"/rpms/*.rpm "$output/x86_64/"
