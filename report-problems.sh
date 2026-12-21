#!/bin/bash
# Once a day, called by publish-update.sh. Tells muse.ai about problems that lasted two daily checks,
# and only when the list differs from the last one sent, so a healthy repository uses no AI at all.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
state=${STATE:-/var/lib/serrebios-dnf}
{ cat "$state/waiting"; [ ! -f "$state/build-failed" ] || cat "$state/build-failed"; python3 coverage.py; } | sort -u >"$state/problems.new"
touch "$state/problems"
comm -12 "$state/problems" "$state/problems.new" >"$state/lasting"
mv "$state/problems.new" "$state/problems"
date +%F >"$state/problems-day"
[ -s "$state/lasting" ] || { rm -f "$state/reported"; exit 0; }
! cmp -s "$state/lasting" "$state/reported" || exit 0
muse-cli send --thread "$(cat "$state/muse-thread")" --wait 60 \
    "SerrebiOS-Repo-DNF problems, two days running. Follow the standing instructions in this chat.
$(cat "$state/lasting")" >/dev/null
cp "$state/lasting" "$state/reported"
