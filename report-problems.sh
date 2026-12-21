#!/bin/bash
# Called by publish-update.sh. Tells muse.ai, which repairs them from its own VM, about
# - packages that failed to build, install or start, and failed publishing: at once
# - releases without their Linux file and unpackaged Linux apps: after two daily checks, as most are still uploading
# Each problem is sent once a week at most, so a healthy repository uses no AI at all.
set -euo pipefail
PATH=$PATH:$HOME/.local/bin  # muse-cli; systemd leaves this folder out
cd "$(dirname "$(readlink -f "$0")")"
state=${STATE:-/var/lib/serrebios-dnf}
touch "$state/broken" "$state/problems" "$state/lasting"
if [ "$(date +%F)" != "$(cat "$state/problems-day" 2>/dev/null)" ]; then
    { cat "$state/waiting"; python3 coverage.py; } | sort -u >"$state/problems.new"
    comm -12 "$state/problems" "$state/problems.new" >"$state/lasting"
    mv "$state/problems.new" "$state/problems"
    date +%F >"$state/problems-day"
fi
week=$(date +%G-W%V)
[ "$(head -n 1 "$state/sent" 2>/dev/null)" = "$week" ] || echo "$week" >"$state/sent"
new=$(sort -u "$state/broken" "$state/lasting" | grep -vxFf "$state/sent") || exit 0
muse-cli send --thread "$(cat "$state/muse-thread")" --wait 60 \
    "SerrebiOS-Repo-DNF problems. Follow the standing instructions in this chat.
$new" >/dev/null
printf '%s\n' "$new" >>"$state/sent"
