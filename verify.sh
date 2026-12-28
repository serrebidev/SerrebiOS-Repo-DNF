#!/bin/bash
set -euo pipefail
docker run --rm -v "$PWD:/repo:ro" serrebi-dnf:45 bash -ec '
    install -m644 /repo/serrebios.repo /etc/yum.repos.d/
    install -Dm644 /repo/RPM-GPG-KEY-SerrebiOS /etc/pki/rpm-gpg/RPM-GPG-KEY-SerrebiOS
    rpmkeys --import /repo/RPM-GPG-KEY-SerrebiOS
    for host in github forgejo; do
        mkdir "/tmp/$host"
        cd "/tmp/$host"
        dnf5 -qy --refresh --repo=serrebios --setopt=serrebios.skip_if_unavailable=False \
            --setopt=serrebios.baseurl="https://dnf.serrebiradio.com/$host/fedora/45/x86_64/" download --skip-unavailable "serrebi*" "mason-*" "onj-*" "trypsynth-*" "orinks-*" "brynify-*" "getlinda-*" "chase-*" "ashu-*" "nick-*" "matalvernaz-*" "chase-*" "ashu-*" "nick-*" "matalvernaz-*"
        rpmkeys --checksig *.rpm
        rpm -qp --qf "%{NAME}\\n" *.rpm | grep -vx serrebios-desktop | sort >actual
        cut -d" " -f1 /repo/catalog.txt | grep -E "^(serrebi|serrebios|mason|onj|trypsynth|orinks|brynify|getlinda|chase|ashu|nick|matalvernaz)-" | sort >expected
        diff expected actual
        sha256sum *.rpm >sums
    done
    diff /tmp/github/sums /tmp/forgejo/sums
'
