#!/usr/bin/bash
# umu-run: start Windows games so that Linda, when she is running, reads them and they speak through her.
umu=/usr/libexec/umu-run
game=${1:-}
linda=$(readlink -f "$(command -v linda)" 2>/dev/null)
info=${XDG_RUNTIME_DIR:-/run/user/$UID}/linda/wine-bridge.json
pid=$(grep -oE '"pid": *[0-9]+' "$info" 2>/dev/null | grep -oE '[0-9]+')
shims=${linda%/bin/linda}/lib/linda/wine/bin
# A user wrapper can start Linda without having the Wine libraries beside it.
if [[ ! -d $shims && -x /usr/bin/linda ]]; then
	packaged=$(readlink -f /usr/bin/linda)
	shims=${packaged%/bin/linda}/lib/linda/wine/bin
fi
if [[ -z $linda || -z $pid || ! -d $shims ]] || ! kill -0 "$pid" 2>/dev/null; then
	pid=
fi

prefix=$(readlink -m "${WINEPREFIX:-$HOME/Games/umu/${GAMEID:-umu-default}}")

# Wine's start.exe waits for Linda's helpers, and they wait for every program to end. So Proton never ends
# after a game, and the next start waits for it forever. When only Wine's own programs are left in this
# Wine folder, end that start.exe. Before that Linda would start her helpers again, and lose keys meanwhile.
# She may still do so before Wine has ended, or leave one behind: after 8 rounds without a program, end Wine here.
# mscorsvw.exe is .NET's service, which idles for minutes after each .NET installer.
# shortcut: a workaround, remove it when github.com/getlinda/linda/issues/233 is fixed.
here() {
	[[ $(tr '\0' '\n' <"/proc/$1/environ" | sed -n 's/^WINEPREFIX=//p')/ == "$prefix"/* ]]
}
idle=0
end_start() {
	local process other name waiting helpers=
	waiting=$(pgrep -u $UID --older 4 -f '^start\.exe /exec .*/linda_(wine_bridge|ncalrpc_host)[0-9]+\.exe')
	for process in $(pgrep -u $UID -f '[.]exe'); do
		read -r name <"/proc/$process/comm"
		case $name in
		linda_*) ! here "$process" || helpers=1 ;;
		start.exe | wineserver | services.exe | winedevice.exe | plugplay.exe | explorer.exe | svchost.exe | rpcss.exe | tabtip.exe | conhost.exe | mscorsvw.exe | xalia.exe | umu.exe | steam.exe) ;;
		*) [[ $(readlink "/proc/$process/exe") != */wine* ]] || ! here "$process" || { idle=0; return; } ;;
		esac
	done
	for process in $waiting; do
		! here "$process" || kill "$process"
	done
	for process in $(pgrep -u $UID -f '/wineserver *$'); do
		here "$process" || continue
		[[ $((++idle)) -ge 8 && -n $helpers ]] || return
		# Wine's server saves the registry when it is asked to end. The others stay without it.
		kill "$process" && sleep 1
		for other in $(pgrep -u $UID -f '[.]exe'); do
			! here "$other" || kill -9 "$other"
		done
		return
	done
	idle=0
}
if [[ -n $pid ]]; then
	while sleep 2 && kill -0 $$; do
		end_start
	done </dev/null >/dev/null 2>&1 &
fi

shopt -s nocasematch
if [[ $game != *.exe || ! -f $game ]]; then
	exec "$umu" "$@"
fi

export GAMEID=${GAMEID:-umu-default}
export WINEPREFIX=${WINEPREFIX:-$HOME/Games/umu/$GAMEID}
# Linda can only prepare a Wine folder that exists.
[[ -z $pid || -e $WINEPREFIX/drive_c/windows/system32/start.exe ]] || "$umu" ""

# SerrebiOS switches this game from its Windows voice to Linda. Do it before the first start too.
[[ -z $pid || $game != *"A Hero's Call.exe" ]] || serrebios-games-linda 2>/dev/null

# Audiogame Manager replaces the file that games speak to NVDA through with one for its own speech
# program. Linda has her own, and needs that one. Without her, put Audiogame Manager's back.
cache=${XDG_CACHE_HOME:-$HOME/.cache}/audiogame-manager
if [[ -d $WINEPREFIX/drive_c ]]; then
	find "$WINEPREFIX/drive_c" -path "*/windows" -prune -o -type f -iname 'nvdaControllerClient*.dll' -print0 |
		while IFS= read -r -d '' dll; do
			bits=32
			[[ $(file -b "$dll") != PE32+* ]] || bits=64
			# install, because Linda's copy is read-only.
			if [[ -n $pid ]]; then
				! grep -q NVDA2SPEECHD_HOST "$dll" || install -m644 "$shims/nvdaControllerClient$bits.dll" "$dll"
			elif grep -qi linda "$dll" && [[ -s $cache/nvdaControllerClient$bits.dll ]]; then
				install -m644 "$cache/nvdaControllerClient$bits.dll" "$dll"
			fi
		done
fi
[[ -n $pid ]] || exec "$umu" "$@"
# Games that speak through Prism find its bridge to the screen reader here. Proton's container has /usr in /run/host.
exec "$linda" --wine-exec bash -c 'prism=/usr/libexec/serrebios-prism
	export WINEDLLPATH="/run/host$prism:$prism${WINEDLLPATH:+:$WINEDLLPATH}"
	export WINEPATH="Z:\\run\\host${prism//\//\\};Z:${prism//\//\\}${WINEPATH:+;$WINEPATH}"
	exec "$@"' umu-run "$umu" "$@"
