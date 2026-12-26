#!/usr/bin/bash
# steam: start Steam so that a screen reader reads it, and Linda reads every Windows game that Steam starts.
# It comes before /usr/bin/steam in PATH, so menu entries, links and game shortcuts use it too.
set -uo pipefail
real=/usr/bin/steam
here=/usr/libexec/serrebios-steam

# Wine's start.exe waits for Linda's helpers, and they wait for every program to end. So Steam would wait forever
# for a game that has closed, or for the installer that it runs before a game. When only Wine's own programs are
# left in a game's Wine folder, end that start.exe. Linda may start her helpers again before Wine has ended, or leave
# one behind: after 8 rounds without a program, end Wine there.
# shortcut: the same workaround as in umu-run.sh, remove it when github.com/getlinda/linda/issues/233 is fixed.
prefix_of() { tr '\0' '\n' <"/proc/$1/environ" 2>/dev/null | sed -n 's/^WINEPREFIX=//p'; }
declare -A idle=()
end_starts() {
	local process other name prefix waiting
	local -A busy=() helpers=()
	waiting=$(pgrep -u $UID --older 4 -f '^start\.exe /exec .*[/\\]linda_(wine_bridge|ncalrpc_host)[0-9]+\.exe')
	for process in $(pgrep -u $UID -f '[.]exe'); do
		read -r name <"/proc/$process/comm" || continue
		case $name in
		linda_*) helpers[_$(prefix_of "$process")]=1 ;;
		start.exe | wineserver | services.exe | winedevice.exe | plugplay.exe | explorer.exe | svchost.exe | rpcss.exe | tabtip.exe | conhost.exe | xalia.exe | steam.exe) ;;
		*) [[ $(readlink "/proc/$process/exe") != */wine* ]] || busy[_$(prefix_of "$process")]=1 ;;
		esac
	done
	for process in $waiting; do
		prefix=$(prefix_of "$process")
		[[ $prefix != */compatdata/* || -n ${busy[_$prefix]-} ]] || kill "$process"
	done
	for process in $(pgrep -u $UID -f '/wineserver *$'); do
		prefix=$(prefix_of "$process")
		if [[ $prefix != */compatdata/* || -n ${busy[_$prefix]-} ]]; then
			idle[$process]=0
		else
			idle[$process]=$((${idle[$process]-0} + 1))
			[[ ${idle[$process]} -ge 8 && -n ${helpers[_$prefix]-} ]] || continue
			# Wine's server saves the registry when it is asked to end. The others stay without it, and Steam waits for them.
			kill "$process" && sleep 1
			for other in $(pgrep -u $UID -f '[.]exe'); do
				[[ $(prefix_of "$other") != "$prefix" ]] || kill -9 "$other"
			done
		fi
	done
}

[[ -x $real ]] || {
	echo "Steam is not installed. Open Steam from app search, or run: sudo dnf install steam" >&2
	exit 127
}
# The setups of games open Steam the way the player opened it last: in Big Picture or with its normal windows.
big=${XDG_DATA_HOME:-$HOME/.local/share}/serrebios/steam-big-picture
case "$*" in
steam://open/bigpicture) mkdir -p "${big%/*}" && touch "$big" ;;
"") rm -f "$big" ;;
esac
# Not by name alone, because this script has the same name.
if pgrep -u $UID -f '^[^ ]*/(steamrt64|ubuntu12_32)/steam( |$)' >/dev/null; then
	exec "$real" "$@"
fi
python3 "$here/steam_game.py" defaults
start=("$real" -cef-force-accessibility "$@")
linda=$(command -v linda) || exec "${start[@]}"
while sleep 2 && kill -0 $$; do
	end_starts
done </dev/null >/dev/null 2>&1 &
# Linda's own way to connect a game, used once for all of Steam. Inside Steam her command fails, because Steam
# replaces the system's libraries. The folder does not exist, because these settings are not for one game.
if WINEPREFIX=/nonexistent/steam "$linda" --wine-exec true 2>/dev/null; then
	# Games that speak through Prism find its bridge to the screen reader here. Proton's container has /usr in /run/host.
	prism=/usr/libexec/serrebios-prism
	WINEPREFIX=/nonexistent/steam exec "$linda" --wine-exec env -u WINEPREFIX WINEDLLPATH="/run/host$prism:$prism" \
		WINEPATH="Z:\\run\\host${prism//\//\\};Z:${prism//\//\\}" "${start[@]}"
fi
exec "${start[@]}"
