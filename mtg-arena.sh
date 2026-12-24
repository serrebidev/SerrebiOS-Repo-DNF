#!/usr/bin/bash
# mtg-arena: install Magic: The Gathering Arena from Wizards and the mod Accessible Arena, keep both up to date, and start
# the game. The mod speaks through Linda, because Prism's Orca bridge finds her. "mtg-arena remove" deletes both.
set -uo pipefail
base=${XDG_DATA_HOME:-$HOME/.local/share}/serrebios-mtg-arena
export WINEPREFIX=$base/wine WINEDEBUG=-all
game="$WINEPREFIX/drive_c/Program Files (x86)/Wizards of the Coast/MTGA"
versions=https://mtgarena.downloads.wizards.com/Live/Windows32/version
mod=https://github.com/JeanStiletto/AccessibleArena

die() {
	printf '%s\n' "$@" >&2
	exit 1
}
running() { pgrep -u $UID -f 'MTGA[.]exe' >/dev/null; }

# An update can fail without keeping an installed game from starting.
install_game() {
	local url
	url=$(curl -fsSL -m 20 "$versions" | python3 -c 'import json, sys; print(json.load(sys.stdin)["CurrentInstallerURL"])' 2>/dev/null)
	[[ $url == https://mtgarena.downloads.wizards.com/*.msi ]] || return 1
	[[ $url != "$(cat "$base/game-version" 2>/dev/null)" || ! -s $game/MTGA.exe ]] || return 0
	echo "Downloading Magic: The Gathering Arena, about 150 MB."
	curl -fsSL --retry 3 -o "$base/game.msi" "$url" || return 1
	echo "Installing the game."
	WINEDLLOVERRIDES="mscoree=;winemenubuilder.exe=d" wine msiexec /i "$base/game.msi" /qn >"$base/log" 2>&1 </dev/null || return 1
	wineserver -w
	[[ -s $game/MTGA.exe ]] || return 1
	rm -f "$base/game.msi" "$base/mod-version" # an update can overwrite the mod's loader
	echo "$url" >"$base/game-version"
}

install_mod() {
	local tag work
	tag=$(curl -fsS -m 20 -o /dev/null -w '%{redirect_url}' "$mod/releases/latest") && tag=${tag##*/}
	[[ $tag == v[0-9]* ]] || return 1
	[[ $tag != "$(cat "$base/mod-version" 2>/dev/null)" || ! -s $game/Mods/AccessibleArena.dll ]] || return 0
	echo "Installing Accessible Arena $tag."
	work=$(mktemp -d) || return 1
	# The mod's own installer for Linux. Its closing text is about settings that this program makes.
	curl -fsSL --retry 3 "$mod/archive/refs/tags/$tag.tar.gz" | tar xz -C "$work" --strip-components=1 &&
		bash "$work/linux/install.sh" --release --no-service --no-shortcut --game-dir "$game" >"$base/log" 2>&1 </dev/null &&
		[[ -s $game/Mods/AccessibleArena.dll && -s $game/prism-wine/prism_orca_bridge.dll.so ]] &&
		echo "$tag" >"$base/mod-version"
	local result=$?
	rm -rf "$work"
	return $result
}

[[ $UID != 0 ]] || die "Run this as yourself, not as root."
! running || die "Magic: The Gathering Arena is running already."
case ${1:-setup} in
setup) ;;
remove)
	rm -rf "$base" "${XDG_DATA_HOME:-$HOME/.local/share}/accessible-arena"
	echo "Magic: The Gathering Arena and Accessible Arena are removed. Your cards stay in your Wizards account."
	exit
	;;
*) die "Usage: mtg-arena [setup | remove]" ;;
esac
! grep -qw rd.live.image /proc/cmdline || die "This needs an installed system, not the live session."
mkdir -p "$base" || die "Could not write to $base."
install_game || {
	[[ -s $game/MTGA.exe && -s $base/game-version ]] || die "The game was not installed." "$(tail -n 5 "$base/log" 2>/dev/null)" "Check your internet connection, then open this again."
	echo "Could not look for a new version of the game. Starting the one at hand."
}
install_mod || {
	[[ -s $base/mod-version ]] || die "Accessible Arena was not installed." "$(tail -n 5 "$base/log" 2>/dev/null)" "Check your internet connection, then open this again."
	echo "Could not look for a new version of Accessible Arena. Starting the one at hand."
}
echo "Magic: The Gathering Arena starts. The first time, it downloads about 500 MB more. F1 in the game opens the help."
cd "$game" || die "Could not open $game."
# MelonLoader, which loads the mod, is version.dll. Wine finds the speech bridges through WINEDLLPATH.
WINEDLLOVERRIDES="version=n,b;winemenubuilder.exe=d" WINEDLLPATH="$game/prism-wine" setsid --fork wine MTGA.exe </dev/null >"$base/log" 2>&1
