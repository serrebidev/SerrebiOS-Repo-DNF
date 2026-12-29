#!/bin/bash
set -euo pipefail
# Only mount the public repository inputs, even if the checkout contains local build state.
inputs=$(mktemp -d)
trap 'rm -rf "$inputs"' EXIT
cp serrebios.repo RPM-GPG-KEY-SerrebiOS published.json catalog.txt "$inputs/"
docker run --rm -v "$inputs:/repo:ro,Z" fedora:45 bash -ec '
    set -o pipefail
    export LC_ALL=C
    dnf5 -qy install dnf5-plugins jq diffutils >/dev/null
    install -m644 /repo/serrebios.repo /etc/yum.repos.d/
    install -Dm644 /repo/RPM-GPG-KEY-SerrebiOS /etc/pki/rpm-gpg/RPM-GPG-KEY-SerrebiOS
    rpmkeys --import /repo/RPM-GPG-KEY-SerrebiOS
    jq -r "keys[]" /repo/published.json | sort >/tmp/expected
    test -s /tmp/expected
    # The catalog lists apps. The manifest also covers desktop integration and Fedora rebuilds.
    cut -d" " -f1 /repo/catalog.txt | grep -E "^[a-z0-9]+-[a-z0-9.-]+$" | sort >/tmp/apps
    comm -23 /tmp/apps /tmp/expected >/tmp/missing
    if test -s /tmp/missing; then cat /tmp/missing; exit 1; fi
    for host in github forgejo; do
        mkdir "/tmp/$host"
        cd "/tmp/$host"
        repo=(--repo=serrebios --setopt=serrebios.skip_if_unavailable=False
              --setopt=serrebios.baseurl="https://dnf.serrebiradio.com/$host/fedora/45/x86_64/")
        dnf5 -qy --refresh "${repo[@]}" repoquery --qf "%{name}\\n" | sort >available
        diff /tmp/expected available
        dnf5 -qy "${repo[@]}" download "*"
        rpmkeys --checksig *.rpm
        rpm -qp --qf "%{NAME}\\n" *.rpm | sort >actual
        diff /tmp/expected actual
        sha256sum *.rpm >sums
    done
    diff /tmp/github/sums /tmp/forgejo/sums
'
