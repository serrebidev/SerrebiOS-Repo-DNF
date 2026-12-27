#!/bin/bash
set -euo pipefail
: "${WORK:?Set WORK to a private build directory outside the checkout}"
: "${RELEASE:?Set RELEASE to YYYYMMDD.revision}"
mkdir -p "$WORK"/{"stage/$1",out,github}
docker run --rm -e RELEASE -e GH_TOKEN -e GITHUB_TOKEN -e SERREBI_RCLONE_CLIENT_CONF -v "$PWD:/repo:ro" -w /repo \
    -v "${SOURCE:-$PWD/../SerrebiOS}:/src:ro" -v "$WORK/github:/github" -v "$WORK/stage/$1:/opt" -v "$WORK/out:/output" \
    serrebi-dnf:45 python3 build.py "$@"
