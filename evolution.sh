#!/bin/bash
# Build Evolution, its data server and Exchange support from GNOME's newest commits, as one set.
# Does nothing while the published set was built from the same commits. Usage: evolution.sh OUTPUT_DIRECTORY
set -euo pipefail
shopt -s inherit_errexit  # or a git server that is down would look like a change
: "${RELEASE:?Set RELEASE to YYYYMMDD.revision}"
output=$1
builder=${SOURCE:-$PWD/../SerrebiOS}/kiwi/build-evolution-rpms.sh
inputs() {
    sha256sum <"$builder"
    for package in evolution-data-server evolution evolution-ews; do
        git ls-remote --exit-code "https://gitlab.gnome.org/GNOME/$package.git" HEAD
        git ls-remote --exit-code "https://src.fedoraproject.org/rpms/$package.git" refs/heads/f45
    done
}
found=$(inputs)
key=$(sha256sum <<<"$found" | cut -d' ' -f1)
if grep -q "^  \"evolution\": \".* $key\"" published.json; then
    echo "Evolution has not changed"
    exit 0
fi
rpms=$(mktemp -d)
# Leave a slow mirror, as the Dockerfile does.
{ echo "printf 'minrate=300k\\ntimeout=15\\n' >>/etc/dnf/dnf.conf"; cat "$builder"; } |
    docker run --rm -i -e RELEASE -v "$rpms:/rpms" fedora:45 bash -s
# Tests, developer documentation and the Perl tools are of no use on a desktop.
rm -f "$rpms"/*-tests-[0-9]*.rpm "$rpms"/*-doc-[0-9]*.rpm "$rpms"/*-devel-docs-[0-9]*.rpm "$rpms"/*-perl-[0-9]*.rpm
echo "$key" >"$output/evolution-key"
cp "$rpms"/*.rpm "$output/x86_64/"
