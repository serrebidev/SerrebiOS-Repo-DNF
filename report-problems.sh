#!/bin/bash
# Called at the end of every publish-update.sh run. Tells muse.ai, which repairs them from its own VM, about
# - packages that failed to build, install or start, failed publishing, and sync-whatsnap.sh problems: at once
# - releases without their Linux file, unpackaged Linux apps, failed AGNow, MewPark and TeamTalk checks, and a server
#   script that stops early: after two daily checks, as most of these pass by themselves
# A problem is sent again after a week, or when it comes back after two days without it, so a healthy repository uses
# no AI at all. The owner gets an e-mail when muse.ai cannot be reached, and when it has not solved a problem in 3 days.
set -euo pipefail
PATH=$PATH:$HOME/.local/bin  # muse-cli; systemd leaves this folder out
cd "$(dirname "$(readlink -f "$0")")"
state=${STATE:-/var/lib/serrebios-dnf}
touch "$state"/{broken,whatsnap,waiting,checks,stopped,problems,lasting,sent,muse-thread}
today=$(date +%F) day=$(($(date +%s) / 86400)) daily=
mail_owner() { mail -s "$1" "$(cat "$state/alert-email")" || echo "no e-mail sent: $1" >&2; }
if [ "$today" != "$(cat "$state/problems-day" 2>/dev/null)" ]; then
    daily=1
    { cat "$state"/{waiting,checks,stopped}; python3 coverage.py || echo "coverage check failed" >&2; } | sort -u >"$state/problems.new"
    comm -12 "$state/problems" "$state/problems.new" >"$state/lasting"
    mv "$state/problems.new" "$state/problems"
    echo "$today" >"$state/problems-day"
fi

# Each line of sent holds the day a problem was sent, the day it was last seen, both counted from 1970, and the problem.
sort -u "$state"/{broken,whatsnap,lasting} >"$state/current"
awk -v day="$day" -v unsent="$state/unsent" '
    BEGIN { printf "" >unsent }
    FILENAME == ARGV[1] {
        if ($1 ~ /^[0-9]+$/ && $2 ~ /^[0-9]+$/) { line = $0; sub(/^[0-9]+ [0-9]+ /, "", line); sent[line] = $1; seen[line] = $2 }
        next
    }
    !NF { next }
    !($0 in sent) || day - sent[$0] >= 7 || day - seen[$0] >= 2 { print >unsent; delete sent[$0]; next }
    { seen[$0] = day }
    END { for (line in sent) if (day - seen[line] < 2) print sent[line], seen[line], line }
' "$state/sent" "$state/current" >"$state/sent.new"
mv "$state/sent.new" "$state/sent"

if [ -n "$daily" ]; then
    stuck=$(awk -v day="$day" '$2 == day && day - $1 == 3 { sub(/^[0-9]+ [0-9]+ /, ""); print }' "$state/sent")
    [ -z "$stuck" ] || mail_owner "DNF repository: muse.ai has not solved a problem in 3 days" \
        <<<"$stuck"$'\n\n'"It may be waiting for your answer in its chat \"SerrebiOS DNF\"."
fi

deliver() {
    local thread rules text
    text="SerrebiOS-Repo-DNF problems. Follow the standing instructions in this chat."$'\n'$(cat "$state/unsent")
    thread=$(cat "$state/muse-thread")
    # A chat gets the instructions first, and again when they change.
    rules="$thread $(cksum <muse-instructions.md)"
    [ "$rules" = "$(cat "$state/muse-rules" 2>/dev/null)" ] || text="$(cat muse-instructions.md)"$'\n\n'"$text"
    error=$(muse-cli send --thread "$thread" --wait 60 "$text" 2>&1 >/dev/null) && echo "$rules" >"$state/muse-rules"
}
new_chat() {
    local thread
    thread=$(muse-cli session-start --title "SerrebiOS DNF" | jq -er .session_id) && echo "$thread" >"$state/muse-thread"
}
if [ -s "$state/unsent" ]; then
    # Somebody can delete the chat.
    if [ -s "$state/muse-thread" ] && deliver || { [[ ${error-session not found} == *"session not found"* ]] && new_chat && deliver; }; then
        sed "s/^/$day $day /" "$state/unsent" >>"$state/sent"
    else
        echo "muse.ai: ${error-no new chat}" >&2
        if [ "$today" != "$(cat "$state/alert-day" 2>/dev/null)" ]; then
            mail_owner "DNF repository problems cannot reach muse.ai" <<<"$(cat "$state/unsent")"$'\n\n'"Error: ${error-no new chat}"$'\n'"If the login expired, refresh cookies.txt in /root/.config/muse-cli on serrebiradio.com."
            echo "$today" >"$state/alert-day"
        fi
        exit 1
    fi
elif [ -n "$daily" ]; then
    # Say so before there is a problem to send.
    muse-cli status >/dev/null 2>&1 || mail_owner "muse.ai login on serrebiradio.com expired" \
        <<<"DNF repository problems cannot reach muse.ai. Refresh cookies.txt in /root/.config/muse-cli."
fi
