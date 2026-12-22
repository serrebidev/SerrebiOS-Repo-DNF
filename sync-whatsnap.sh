#!/bin/bash
# Called by publish-update.sh. Keeps whatSnap's Linux releases current until upstream publishes its own, when
# update.py moves the pin there. The linux-release branch of serrebidev/whatSnap is upstream's master plus the
# Linux pull request (branch linux-port), and every push to it publishes a release.
# Names a problem on stdout, for as long as it lasts. report-problems.sh sends it, a conflict again each day.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
grep -q '^  "whatSnap": ' github.json || exit 0
fork=repos/serrebidev/whatSnap branch=${BRANCH:-linux-release}
merge() {
    local error
    error=$(gh api --silent "$fork/merges" -f base="$branch" -f head="$1" -f commit_message="Merge $2" 2>&1) && return
    case $error in
        *"HTTP 409"*) echo "whatSnap: CONFLICT merging $2 ($1) into $branch of serrebidev/whatSnap, $(date +%F)" ;;
        *) echo "whatSnap: $error" >&2 ;;  # GitHub is unreachable, say. The next run tries again.
    esac
}
merge linux-port "the Linux pull request"
# Once a day is enough for upstream: each release restarts whatSnap for everyone.
last=$(gh api "$fork/commits/$branch" --jq .commit.committer.date)
if [ $(($(date +%s) - $(date -d "$last" +%s))) -gt 72000 ]; then
    merge "$(gh api repos/aryanchoudharypro/whatSnap/commits/master --jq .sha)" "upstream's master"
fi
run=$(gh run list --repo serrebidev/whatSnap --workflow linux.yml --branch "$branch" --status completed --limit 1 \
    --json conclusion,url --jq '.[] | select(.conclusion == "failure") | .url')
[ -z "$run" ] || echo "whatSnap: FAILED BUILD of $branch: $run"
