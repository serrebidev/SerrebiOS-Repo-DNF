#!/usr/bin/bash
# forza-motorsport: set up and start Forza Motorsport from Steam, with github.com/volcmen/forza-motorsport-linux.
# Without arguments it does the next step of the setup. Steam starts the game with: forza-motorsport run %command%
set -uo pipefail
package=/usr/share/forza-motorsport-linux
data=${XDG_DATA_HOME:-$HOME/.local/share}/serrebios/forza-motorsport
# The setup accepts only files that belong to the user, and must stay the same until it is removed.
tools=$data/tools
xodus=$HOME/.local/libexec/xodus-forza/xodus-cli
options="forza-motorsport run %command%"

say() { printf '%s\n' "$@"; }
die() {
	say "$@" >&2
	exit 1
}
ask() {
	local answer
	read -rp "$1 Type y for yes, then press Enter: " answer && [[ $answer == [Yy]* ]]
}
composed() { "$tools/scripts/forza-composed" "$@"; }

run() {
	local line launcher linda pid prefix
	[[ $# -gt 0 ]] || die "Steam starts the game with this. Put this line in the game's launch options: $options"
	# Until the setup is finished, the first start only lets Steam make its Windows folder.
	if [[ $(phase) == READY_TO_ATTEMPT ]]; then
		line=$("$tools/scripts/print-steam-options") || die "The setup of Forza Motorsport is damaged."
		launcher='"$@"'
		eval "set -- env ${line/\%command%/$launcher}"
	fi
	linda=$(readlink -f "$(command -v linda)" 2>/dev/null)
	pid=$(grep -oE '"pid": *[0-9]+' "${XDG_RUNTIME_DIR:-/run/user/$UID}/linda/wine-bridge.json" 2>/dev/null | grep -oE '[0-9]+')
	if [[ -z $linda || -z $pid ]] || ! kill -0 "$pid" 2>/dev/null; then
		exec "$@"
	fi
	prefix=$(readlink -m "${STEAM_COMPAT_DATA_PATH:-/nonexistent}")
	while sleep 2 && kill -0 $$; do
		end_start "$prefix"
	done </dev/null >/dev/null 2>&1 &
	exec "$linda" --wine-exec "$@"
}

# Wine's start.exe waits for Linda's helpers, and they wait for every program to end. So Steam would show the game
# as running forever. When only Wine's own programs are left in this Wine folder, end that start.exe.
# shortcut: the same workaround as in umu-run.sh, remove it when github.com/getlinda/linda/issues/233 is fixed.
end_start() {
	local process name waiting
	here() { [[ $(tr '\0' '\n' <"/proc/$1/environ" | sed -n 's/^WINEPREFIX=//p')/ == "$prefix"/* ]]; }
	waiting=$(pgrep -u $UID --older 4 -f '^start\.exe /exec .*/linda_(wine_bridge|ncalrpc_host)[0-9]+\.exe') || return
	for process in $(pgrep -u $UID -f '[.]exe'); do
		read -r name <"/proc/$process/comm"
		case $name in
		start.exe | linda_* | wineserver | services.exe | winedevice.exe | plugplay.exe | explorer.exe | svchost.exe | rpcss.exe | tabtip.exe | conhost.exe | xalia.exe | umu.exe | steam.exe) ;;
		*) [[ $(readlink "/proc/$process/exe") != */wine* ]] || ! here "$process" || return ;;
		esac
	done
	for process in $waiting; do
		! here "$process" || kill "$process"
	done
}

phase() {
	local state=$HOME/.local/state/forza-motorsport-linux/bootstrap-v2 id
	id=$(jq -r .transaction_id "$state/active.json" 2>/dev/null) && jq -r .phase "$state/$id/state.json" 2>/dev/null || echo NOT_STARTED
}

# plan_and STEP ARGUMENTS: the setup wants the checksum of its plan typed back. The question before this is that consent.
plan_and() {
	local step=$1 plan
	shift
	plan=$(composed plan "$@") || return
	composed "$step" "$@" --confirm "$(sed -n 's/^PLAN_SHA256=//p' <<<"$plan")" >/dev/null
}

download() { # NAME SHA256
	local file=$data/download/$1
	if ! sha256sum --status -c <<<"$2  $file" 2>/dev/null; then
		say "Downloading $1."
		curl -fL --retry 3 -C - --no-progress-meter -o "$file" "$(<"$package/release-url")/$1" || die "The download stopped. Open this again to continue it."
		sha256sum --status -c <<<"$2  $file" || { rm -f "$file"; die "$1 is damaged and was deleted. Open this again to download it."; }
	fi
}

# The setup records the commit it installs from, and refuses a folder without one or with changes.
commit() {
	local git=(git -C "$tools" -c user.name=SerrebiOS -c user.email=serrebios@localhost -c commit.gpgSign=false -c core.hooksPath=/dev/null)
	"${git[@]}" init -q && "${git[@]}" add -A && "${git[@]}" commit -qm "forza-motorsport-linux from $package"
}

prepare() {
	local archive bundle
	if [[ $(phase) != PREPARING ]]; then
		rm -rf "$tools" && mkdir -p "$data" && cp -R "$package" "$tools" && commit || die "Could not write to $data."
	fi
	say "This sets up Forza Motorsport, app 2440510, for Steam. It is an experimental project by volunteers, and not every computer can run the game." \
		"You need the game from Steam, a Microsoft account, and the file xgameruntime.dll from a Windows computer of your own." \
		"This step downloads about 550 MB. It needs 12 GB of free space while it works, and 30 GB where the game is for the next step."
	ask "Close Steam before you continue. Continue?" || exit 0
	mkdir -p "$data/download"
	while read -r sum name; do download "$name" "$sum"; done <"$package/downloads"
	archive=$data/download/$(sed -n 's/.* \(GE-Proton.*\)/\1/p' "$package/downloads")
	bundle=$data/download/bundle
	rm -rf "$bundle" && mkdir "$bundle" && tar --zstd -xf "$data"/download/*.tar.zst -C "$bundle" || die "Could not unpack the download."
	say "Checking and installing. This takes a few minutes."
	plan_and prepare --tool-archive "$archive" --bundle-root "$(echo "$bundle"/*)" || die "The setup stopped. The message above says why."
	rm -rf "$data/download"
}

copy_options() { ! printf %s "$options" | timeout 5 xclip -selection clipboard 2>/dev/null || say "It is on the clipboard."; }

prefix_steps() {
	say "" "Step 1 of 2 is done. Now let Steam prepare the game:" \
		"1. Start Steam. If it was open, restart it." \
		"2. Open the properties of Forza Motorsport, then Compatibility. Force the use of a compatibility tool, and choose GE-Proton11-3-FM." \
		"3. In the same properties, under General, put this line in Launch options:" "$options"
	copy_options
	say "4. Start the game once. It may stop at its first picture. That is expected." \
		"5. Close the game, or press Stop in Steam. Then open Forza Motorsport Setup again."
}

# Windows' own copy, not the one that Wine brings.
microsoft_file() {
	local folders=("$HOME" "$(xdg-user-dir DOWNLOAD)" "$(xdg-user-dir DESKTOP)") file
	mapfile -t -O 3 folders < <(findmnt -rno TARGET -t ntfs,ntfs3,fuseblk,exfat,vfat | while IFS= read -r file; do printf '%b\n' "$file" "$file/Windows/System32"; done)
	find "${folders[@]}" -maxdepth 1 -iname xgameruntime.dll -type f -print0 2>/dev/null | while IFS= read -r -d '' file; do
		if [[ $(file -b "$file") == PE32+* ]] && ! grep -qa "Wine builtin DLL" "$file"; then
			printf '%s\n' "$file"
			break
		fi
	done
}

finish() {
	local file=$data/xgameruntime.dll found
	if [[ $(phase) == AWAITING_STEAM_PREFIX ]] || [[ ! -s $file ]]; then
		found=$(microsoft_file)
		[[ -n $found ]] || {
			prefix_steps
			die "" "If you have done that, the file xgameruntime.dll is missing. Copy it from C:\\Windows\\System32 on a Windows computer of your own to your Downloads folder, then open this again." \
				"Windows has it after the Gaming Services app from the Microsoft Store is installed. Do not download it from a DLL website."
		}
		say "Found $found."
		ask "Did you start the game once with GE-Proton11-3-FM, and close it again?" || { prefix_steps; exit 0; }
		install -m600 "$found" "$file" || die "Could not copy $found."
	fi
	# The setup looks for the password store, but does not start it.
	busctl --user --timeout=20 call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus StartServiceByName su org.freedesktop.secrets 0 >/dev/null 2>&1
	say "Checking and installing. This takes a few minutes."
	if [[ $(phase) == AWAITING_STEAM_PREFIX ]]; then
		plan_and finish --threading-dll "$file"
	else
		composed finish --threading-dll "$file" >/dev/null
	fi || die "The setup stopped. The message above says why. If it speaks of the prefix or the reviewed modules, start the game once with GE-Proton11-3-FM and close it."
}

login() {
	[[ -x $xodus ]] || die "Forza Motorsport is not set up yet."
	say "First your computer asks for your password, to read its hardware number. Xbox registers the computer with it." \
		"Then a window opens for signing in with your Microsoft account."
	"$xodus" login
}

signed_in() { grep -q '^PASS Xodus user sign-in' < <("$HOME/.local/bin/forza-doctor" 2>/dev/null); }

ready() {
	if ! signed_in; then
		say "" "The game stops at its first picture until you have signed in to Xbox."
		! ask "Sign in now?" || login
		signed_in || say "You are not signed in yet. Open Forza Motorsport Setup again to sign in."
	fi
	say "" "Forza Motorsport is ready. Start your screen reader first, then the game from Steam. If the first start stops while it loads your profile, start it again." \
		"The launch options in Steam must be:" "$options"
	copy_options
}

setup() {
	case $(phase) in
	NOT_STARTED | ROLLED_BACK | PREPARING) prepare && prefix_steps ;;
	AWAITING_STEAM_PREFIX | INSTALLING_FINISH) finish && ready ;;
	READY_TO_ATTEMPT) ready ;;
	*) die "The removal was interrupted. Run: forza-motorsport remove" ;;
	esac
}

[[ $UID != 0 ]] || die "Run this as yourself, not as root."
command=${1:-setup}
shift || true
case $command in
run) run "$@" ;;
setup)
	if grep -qw rd.live.image /proc/cmdline; then die "This needs an installed system, not the live session."; fi
	[[ -d ${XDG_DATA_HOME:-$HOME/.local/share}/Steam ]] || die "Install Steam and Forza Motorsport first. Start Steam from app search, sign in, install the game, and close Steam. Then open this again."
	setup
	;;
login) login ;;
status) composed status && "$HOME/.local/bin/forza-doctor" ;;
remove)
	ask "This removes the setup, not the game. Close Steam first. Continue?" || exit 0
	composed rollback --confirm ROLLBACK
	;;
*) die "Usage: forza-motorsport [setup | login | status | remove]" "In Steam's launch options: $options" ;;
esac
