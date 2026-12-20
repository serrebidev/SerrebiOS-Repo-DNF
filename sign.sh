#!/bin/bash
set -euo pipefail
: "${WORK:?Set WORK to the build directory}"
: "${GNUPGHOME:?Set GNUPGHOME to the private signing directory}"
docker run --rm --network none -v "$WORK/out:/out" -v "$GNUPGHOME:/signing" \
    -v "$PWD/RPM-GPG-KEY-SerrebiOS:/key:ro" -e GNUPGHOME=/signing serrebi-dnf:45 bash -ec '
    rpmkeys --import /key
    cd /out/x86_64
    key=C46B5B1091632364DBB47090AB1EF6AE2F749D47
    for rpm in *.rpm; do
        if ! rpmkeys -Kv "$rpm" | grep -qi "signature.*: OK"; then
            rpmsign --define "_openpgp_sign_id $key" --addsign "$rpm"
        fi
        rpmkeys -Kv "$rpm" | grep -i "signature.*: OK"
    done
    createrepo_c --update .
    gpg --batch --yes --armor --local-user "$key" --detach-sign repodata/repomd.xml
'
