#!/bin/bash
# serrebios-plex, serrebios-emby: open the server's page. "update", which serrebios-NAME.service runs as root, installs or updates the server.
# Neither maker lets others distribute the server, so the package has only this, and the server comes from its maker.
set -euo pipefail
name=${0##*[/-]}
case $name in
plex) title="Plex Media Server" package=plexmediaserver service=plexmediaserver page=http://127.0.0.1:32400/web ;;
emby) title="Emby Server" package=emby-server service=emby-server page=http://127.0.0.1:8096/ ;;
*) exit 2 ;;
esac

if [[ ${1-} == update ]]; then
	new=true
	! rpm -q --quiet $package || new=false
	if [[ $name == plex ]]; then
		dnf5 -y --repofrompath=plex,https://repo.plex.tv/rpm/ --setopt=plex.gpgcheck=1 \
			--setopt=plex.gpgkey=https://downloads.plex.tv/plex-keys/PlexSign.v2.key --setopt=plex.includepkgs=$package --refresh install $package
	else
		# Emby does not sign its package. GitHub's checksum shows that it is the one Emby uploaded.
		read -r version url digest < <(curl -fsSL --retry 3 https://api.github.com/repos/MediaBrowser/Emby.Releases/releases/latest | python3 -c '
import json, re, sys
release = json.load(sys.stdin)
one = next(one for one in release["assets"] if re.fullmatch(r"emby-server-rpm_[0-9.]+_x86_64[.]rpm", one["name"]))
print(release["tag_name"], one["browser_download_url"], one["digest"].removeprefix("sha256:"))')
		if [[ $(rpm -q --qf '%{version}' $package) != "$version" ]]; then
			work=$(mktemp -d /var/tmp/serrebios-emby.XXXXXX)
			trap 'rm -rf "$work"' EXIT
			curl -fsSL --retry 3 -o "$work/emby-server.rpm" "$url"
			echo "$digest  $work/emby-server.rpm" | sha256sum -c --quiet
			dnf5 -y --setopt=localpkg_gpgcheck=0 install "$work/emby-server.rpm"
		fi
	fi
	# Only the first time, so that it stays off for someone who turned it off.
	! $new || systemctl enable --now $service
	exit
fi

rpm -q --quiet $package || notify-send "$title is being installed" "It comes from its maker. Its page opens when it is ready." || true
for _ in $(seq 600); do
	! curl -s -o /dev/null "$page" || exec xdg-open "$page"
	[[ $(systemctl is-failed serrebios-$name.service) != failed ]] || break
	sleep 1
done
notify-send "$title did not start" "Read why with: journalctl -u serrebios-$name -u $service" || true
exit 1
