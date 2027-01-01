#!/bin/bash
# Runs on serrebiradio.com every 10 minutes (serrebios-dnf.timer), where the signing key lives.
# GitHub builds the packages when an upstream app, build.py or the SerrebiOS overlay changed, and once a day for the
# apps without a pin, AGNow and MewPark. This signs the packages that changed and publishes them.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
repo=serrebidev/SerrebiOS-Repo-DNF
forge=https://git.serrebiradio.com/api/v1/repos/serrebi/SerrebiOS-Repo-DNF
state=/var/lib/serrebios-dnf web=/var/www/serrebios-dnf
export GNUPGHOME=/root/.gnupg-serrebios DNF_ETAG_CACHE=$state/etags.json
here=$PWD
finish() {
    # A build that gave nothing, or whose publishing stopped, is tried again, twice a day. After that it is a problem.
    if grep -q '^Build packages' $state/broken 2>/dev/null &&
        [ "$(grep -cx "$(date +%F)" $state/retries 2>/dev/null || true)" != 2 ]; then
        date +%F >>$state/retries
        rm -f $state/last-attempt
        : >$state/broken
    fi
    bash "$here/report-problems.sh" || echo "problem report failed" >&2
}
# Report problems however this script ends. Until it knows whether to build, an end counts as stopped early.
trap finish EXIT
echo "publish-update.sh: STOPPED before it could build" >$state/stopped
GH_TOKEN=$(gh auth token); export GH_TOKEN
forgejo() { curl -fsS -H @<(printf 'Authorization: token %s' "$(cat /root/forgejo-muse-token.txt)") "$@"; }

# A conflict with a pushed change can have stopped the last run in the middle of its rebase.
git rebase --abort 2>/dev/null || true
git fetch -q origin main
git reset -q --hard origin/main
# Each script keeps the old pin of an app it cannot read and names it on stderr.
{ python3 update.py; python3 sona.py; python3 sourceapps.py; python3 sourceapps.py linda.json; } 2>&1 >/dev/null | tee $state/waiting >&2
bash sync-whatsnap.sh >$state/whatsnap || echo "whatSnap: sync-whatsnap.sh FAILED" | tee -a $state/waiting >&2
gh api repos/serrebidev/SerrebiOS/contents/overlay/usr/local/bin/serrebi-apps-update -H "Accept: application/vnd.github.raw" >$state/updater
python3 bundled.py $state/updater $state/bundled.json 2>&1 >/dev/null | tee -a $state/waiting >&2
overlay=$(gh api repos/serrebidev/SerrebiOS/git/trees/main --jq '.tree[] | select(.path == "overlay") | .sha')
[ -n "$overlay" ]
attempt="$(date +%F) $overlay $(cat github.json agnow.json mewpark.json teamtalk.json sona.json sourceapps.json linda.json $state/bundled.json ./*.py hearthstone-stage.sh umu-run.sh ./*.c ./*.h forza-motorsport.sh steam.sh game-window.sh shadow-rine.sh mtg-arena.sh media-server.sh rclone-gdrive-setup.sh serrebi-rclone-gdrive.service serrebi-rclone@.service build.sh evolution.sh panel.sh panel-patches/* googledrive.sh gvfs-google.* gnome-online-accounts-gtk.patch installer.sh installer-disks.patch vantage-patches/* Dockerfile Dockerfile.check | sha256sum | cut -d' ' -f1)"
git checkout -q github.json teamtalk.json sona.json sourceapps.json linda.json
: >$state/stopped
[ "$attempt" != "$(cat $state/last-attempt 2>/dev/null)" ] || exit 0
# The number must always rise, or an unchanged version would not count as an update.
today=$(date +%Y%m%d)
last=$(gh release list --repo $repo --limit 1000 --json tagName --jq '.[].tagName' | sort -V | tail -n 1)
if [ "${last%.*}" -ge "$today" ]; then release=${last%.*}.$((${last#*.} + 1)); else release=$today.1; fi

# Only now: an attempt that is written down is not tried again today.
echo "$attempt" >$state/last-attempt
# report-problems.sh sends this if the script stops early. The end replaces it.
echo "Build packages: the newest build or its publishing failed" >$state/broken
# A restart of the server is no failure: build again after it. A build stopped by its time limit is one.
trap '[ "$(systemctl is-system-running)" != stopping ] || { rm -f $state/last-attempt; : >$state/broken; }; exit 1' TERM

echo "building $release"
# gh prints the address of the new run, which ends in its number.
run=$(gh workflow run build.yml --repo $repo --ref main -f release="$release" | grep -oE '[0-9]+$')
[ -n "$run" ]
# Ask again after any error: a fresh run can return 404 briefly, and one failed request is not a failed build.
result=0 status=
for _ in {1..320}; do
    sleep 30
    status=$(gh run view "$run" --repo $repo --json status,conclusion --jq '.status + " " + .conclusion' 2>/dev/null) || continue
    [[ $status != completed* ]] || break
done
[ "$status" = "completed success" ] || result=1
rm -rf $state/next
mkdir -p $state/next/out/x86_64
# A failed build has no packages. A failed AGNow check does, so those are still published.
# One lost connection must not throw away a finished build.
for try in {1..5}; do
    rm -rf $state/new; mkdir -p $state/new
    ! gh run download "$run" --repo $repo --name packages --dir $state/new || break
    [ "$try" -lt 5 ] || { result=1; rm -rf $state/new; mkdir -p $state/new; break; }
    sleep 30
done

cd $state/new
shopt -s nullglob
files=(*.rpm *.tar.gz *.tgz) rpms=(*.rpm) names=()
for rpm in "${rpms[@]}"; do
    [[ $rpm == *-"$release".fc45.x86_64.rpm || $rpm == *-"$release".fc45.noarch.rpm ]]
    names+=("${rpm%-*}")
done
cd - >/dev/null

if [ ${#rpms[@]} -gt 0 ]; then
    for rpm in $state/out/x86_64/*.rpm; do
        name=$(basename "$rpm"); name=${name%-*-*}
        if grep -q "^  \"$name\":" $state/new/published.json && ! printf '%s\n' "${names[@]%-*}" | grep -qxF "$name"; then
            ln "$rpm" $state/next/out/x86_64/
        fi
    done
    cp $state/new/*.rpm $state/next/out/x86_64/
    if ! docker image inspect serrebi-dnf:45 >/dev/null 2>&1; then
        docker build -t serrebi-dnf:45 - < Dockerfile
    fi
    WORK=$state/next bash sign.sh >$state/sign.log
    [ "$(ls $state/next/out/x86_64/*.rpm | wc -l)" = "$(grep -c '":' $state/new/published.json)" ]
    for signed in $state/next/out/x86_64/*-"$release".fc45.*.rpm; do cp "$signed" $state/new/; done

    title="SerrebiOS Fedora 45 packages $release"
    notes=$(printf 'Updated packages:\n\n'; printf -- '- %s\n' "${names[@]}")
    (cd $state/new && gh release create "$release" --repo $repo --target main --title "$title" --notes "$notes" "${files[@]}")
    id=$(jq -n --arg tag "$release" --arg title "$title" --arg notes "$notes" \
        '{tag_name: $tag, target_commitish: "main", name: $title, body: $notes}' |
        forgejo -H 'Content-Type: application/json' --data-binary @- $forge/releases | jq .id)
    for file in "${files[@]}"; do
        forgejo -o /dev/null -F "attachment=@$state/new/$file" "$forge/releases/$id/assets?name=$file"
    done

    # repomd.xml and its signature go last, so clients never see metadata for missing files.
    chmod -R u=rwX,go=rX $state/next/out
    install -m 644 $state/next/out/x86_64/repodata/*.zst $web/repodata/
    install -m 644 catalog.txt serrebios.repo RPM-GPG-KEY-SerrebiOS $web/
    rm -rf $state/old; mv $state/out $state/old; mv $state/next/out $state/out
    install -m 644 $state/out/x86_64/repodata/repomd.xml.asc $web/repodata/
    install -m 644 $state/out/x86_64/repodata/repomd.xml $web/repodata/
    rm -rf $state/old
    echo "published $release: ${names[*]}"
else
    echo "no package changed"
fi

if [ -f $state/new/published.json ]; then
    cp $state/new/{github.json,agnow.json,mewpark.json,teamtalk.json,sona.json,sourceapps.json,linda.json,desktop-files,published.json} .
    # These three name the release that keeps their archive, and without packages there was none.
    [ ${#rpms[@]} -gt 0 ] || git checkout -q agnow.json mewpark.json teamtalk.json
    git add github.json agnow.json mewpark.json teamtalk.json sona.json sourceapps.json linda.json desktop-files published.json
    if ! git diff --cached --quiet; then
        git commit -q -m "Auto-update $release"
        git pull -q --rebase origin main
        git push -q origin HEAD:main
        # Forgejo's mirror can push the same commit first, which makes this push fail.
        git push -q "https://github.com/$repo.git" HEAD:main ||
            [ "$(gh api repos/$repo/commits/main --jq .sha)" = "$(git rev-parse HEAD)" ]
    fi
fi
python3 added.py >$state/added.txt && install -m 644 $state/added.txt $web/repodata/added.txt
# A run fails for a broken package, which is named, or for AGNow, MewPark and TeamTalk, whose sites refuse the check now and then.
if [ -f $state/new/published.json ]; then
    # An ALREADY package is published, so it is not checked again until it changes. Its problem stays until then.
    touch $state/already $state/new/failed
    awk -F: 'NR == FNR { changed[$0]; next } !($1 in changed)' <(printf '%s\n' "${names[@]%-*}") $state/already |
        cat - $state/new/failed >$state/broken
    grep ': ALREADY ' $state/broken >$state/already || true
    sed -i -E '/^[0-9]+ [0-9]+ Build packages/d' $state/sent 2>/dev/null || true
    # report-problems.sh sends these if they last.
    gh run view "$run" --repo $repo --json jobs --jq '.jobs[].steps[] | select(.conclusion == "failure") | .name |
        capture("^Report a failed (?<app>.*) check$") | "\(.app): CHECK FAILED in the newest build"' >$state/checks || true
fi
rm -rf $state/new $state/next
exit $result
