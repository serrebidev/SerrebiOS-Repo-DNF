#!/usr/bin/bash
# forza-motorsport: set up and start Forza Motorsport from Steam, with github.com/volcmen/forza-motorsport-linux.
# Without arguments it does what is left of the setup and starts the game. Steam starts the game with: forza-motorsport run %command%
set -uo pipefail
package=/usr/share/forza-motorsport-linux
data=${XDG_DATA_HOME:-$HOME/.local/share}/serrebios/forza-motorsport
# The setup accepts only files that belong to the user, and must stay the same until it is removed.
tools=$data/tools
# Microsoft's file, kept for repeating a step.
file=$data/xgameruntime.dll
gaming_services=https://apps.microsoft.com/detail/9mwpm2cqnlhn
developer_kit=https://www.nuget.org/packages/Microsoft.GDK.Windows
xodus=$HOME/.local/libexec/xodus-forza/xodus-cli
# steam STEP: do a step in Steam, see the end of steam_game.py.
steam() { python3 /usr/libexec/serrebios-steam/steam_game.py "$1" 2440510 GE-Proton11-3-FM "forza-motorsport run" "Forza Motorsport" 180; }

say() { printf '%s\n' "$@"; }
die() {
	say "$@" >&2
	exit 1
}
ask() {
	local answer
	read -rp "$1 Type y for yes, then press Enter: " answer && [[ $answer == [Yy]* ]]
}
composed() { same_folders && "$tools/scripts/forza-composed" "$@"; }

# same_folders: the setup remembers folders by path, disk number and inode, and refuses other ones. But on Btrfs, Fedora's
# standard, the disk number can change with every start of the computer, and players reinstall or move the game. Write
# what is true now into its records. It still checks the content of everything that it installed. A new Windows folder
# of the game has lost Microsoft's file: go back to the step that copies it there.
same_folders() {
	[[ -d $tools/forza_bootstrap ]] || return 0
	PYTHONPATH=$tools python3 -B - <<'END'
import os, re, shutil, sys
from pathlib import Path
from forza_bootstrap.composed_setup import _binding
from forza_bootstrap.model import BootstrapError, canonical_json, sha256_bytes
from forza_bootstrap.platform_check import discover_steam
from forza_bootstrap.safeio import atomic_write_private_json, open_owned_root, read_private_json

base = Path.home() / ".local/state/forza-motorsport-linux/bootstrap-v2"


def read(name):
    try:
        return read_private_json(folder, name)
    except FileNotFoundError:
        return None


def intact(step):
    """The plan, or None if it is not there or damaged: then it stays as it is, and the setup refuses it."""
    plan = read(f"{step}-plan.json")
    return plan if plan and sha256_bytes(canonical_json(plan)) == state[f"{step}_plan_sha256"] else None


try:
    token = read_private_json(open_owned_root(base), "active.json")["transaction_id"]
    if not re.fullmatch("[a-f0-9]{24}", token):
        raise ValueError("invalid transaction")
    folder = open_owned_root(base / token)
    state = read("state.json")
    try:
        steam = discover_steam(os.environ)
    except BootstrapError:
        sys.exit()  # The game is not installed now, and the setup says so itself.
    changed, before = {}, dict(state)
    if plan := intact("prepare"):
        now = {"home": _binding(Path.home()), "steam": _binding(steam.steam_root), "library": _binding(steam.library_root), "game": _binding(steam.game_root)}
        if plan["bindings"] != now and all(plan["bindings"][one]["path"] == now[one]["path"] for one in ("home", "steam")):
            plan["bindings"] = now
            changed["prepare-plan.json"] = plan
            state["prepare_plan_sha256"] = sha256_bytes(canonical_json(plan))
    if state["phase"] in ("INSTALLING_FINISH", "READY_TO_ATTEMPT") and (plan := intact("finish")):
        copy = Path(plan["licensed"]["destination_logical"])
        if [str(one) for one in steam.prefix_candidates] == [plan["prefix"]["path"]] and copy.parent.is_dir():
            now = {"prefix": _binding(Path(plan["prefix"]["path"])), "system32": _binding(copy.parent)}
            if {**plan, **now} != plan:
                plan.update(now)
                changed["finish-plan.json"] = plan
                state["finish_plan_sha256"] = sha256_bytes(canonical_json(plan))
        if not copy.exists():
            state["phase"] = "INSTALLING_FINISH"
            if (base / token / "licensed").exists():
                shutil.rmtree(base / token / "licensed")
    if tool := read("tool-publication.json"):
        for path in ("stage", "destination"):
            try:
                info = os.lstat(tool[path])
            except OSError:
                continue
            if info.st_uid == os.getuid() and info.st_ino == tool["root_inode"] and info.st_dev != tool["root_device"]:
                tool["root_device"] = info.st_dev
                changed["tool-publication.json"] = tool
    if state != before:
        changed["state.json"] = state
    for name, value in changed.items():
        atomic_write_private_json(folder, name, value)
except FileNotFoundError:
    pass  # Nothing is set up yet.
except (BootstrapError, OSError, ValueError, KeyError, TypeError) as error:
    sys.exit(f"The records of the setup cannot be read: {error}")
END
}

# Steam's container hides /usr. Keep the Windows files outside the verified
# setup tree so RPM updates also reach existing installations.
speech() {
	local i game linda client source=/usr/libexec/serrebios-forza dest=$data/speech file
	[[ ${FORZA_LINDA:-1} != 0 ]] || return 0
	for i in "${!command[@]}"; do
		game=${command[i]}
		case ${game,,} in
		/*/forza_steamworks_release_final.exe|/*/forza_gaming.desktop.x64_release_final.exe) ;;
		*) continue ;;
		esac
		linda=$(command -v linda) && linda=$(readlink -f "$linda") || return 1
		client=${linda%/bin/linda}/lib/linda/wine/bin/nvdaControllerClient64.dll
		[[ -s $client ]] || return 1
		mkdir -p "$dest" || return 1
		for file in "$source/forza-launch.exe" "$source/forza-speech.dll" "$client"; do
			install -m700 "$file" "$dest/.${file##*/}.$$" &&
				mv -fT "$dest/.${file##*/}.$$" "$dest/${file##*/}" || return 1
		done
		# Proton translates only the first executable's path.
		command=("${command[@]:0:i}" "$dest/forza-launch.exe" "Z:${game//\//\\}" "${command[@]:i+1}")
		return 0
	done
}

run() {
	local line launcher
	local -a command=("$@")
	[[ $# -gt 0 ]] || die "Steam starts the game with this. Open Forza Motorsport instead."
	same_folders
	# Until the setup is finished, the only start that makes sense is the setup's own, which lets Steam make its Windows folder.
	if [[ $(phase) != READY_TO_ATTEMPT ]]; then
		pgrep -u $UID -f "steam_game[.]py first-start" >/dev/null || {
			env -u LD_LIBRARY_PATH -u LD_PRELOAD notify-send -a "Forza Motorsport" "Forza Motorsport is not set up yet" "Open Forza Motorsport in app search to finish the setup. It starts the game." 2>/dev/null
			die "The setup of Forza Motorsport is not finished. Open Forza Motorsport in app search."
		}
	else
		line=$("$tools/scripts/print-steam-options") || die "The setup of Forza Motorsport is damaged."
		speech || say "Linda speech files unavailable. Starting Forza without the adapter." >&2
		set -- "${command[@]}"
		launcher='"$@"'
		eval "set -- env ${line/\%command%/$launcher}"
	fi
	exec "$@"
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
	steam stop || exit
	mkdir -p "$data/download"
	while read -r sum name; do download "$name" "$sum"; done <"$package/downloads"
	archive=$data/download/$(sed -n 's/.* \(GE-Proton.*\)/\1/p' "$package/downloads")
	bundle=$data/download/bundle
	rm -rf "$bundle" && mkdir "$bundle" && tar --zstd -xf "$data"/download/*.tar.zst -C "$bundle" || die "Could not unpack the download."
	say "Checking and installing. This takes a few minutes."
	plan_and prepare --tool-archive "$archive" --bundle-root "$(echo "$bundle"/*)" || die "The setup stopped. The message above says why."
	rm -rf "$data/download"
}

# Steam makes the game's Windows folder at the first start.
first_start() {
	steam configure && steam first-start || exit
}

# Windows' own copy, not the one that Wine brings.
microsofts() { [[ $(file -b "$1") == PE32+*x86-64* ]] && ! grep -qa "Wine builtin DLL" "$1"; }
microsoft_file() {
	local one folders=("$HOME" "$(xdg-user-dir DOWNLOAD)" "$(xdg-user-dir DESKTOP)")
	mapfile -t -O 3 folders < <(findmnt -rno TARGET -t ntfs,ntfs3,fuseblk,exfat,vfat | while IFS= read -r one; do printf '%b\n' "$one" "$one/Windows/System32"; done)
	find "${folders[@]}" -maxdepth 1 -iname xgameruntime.dll -type f -print0 2>/dev/null | while IFS= read -r -d '' one; do
		if microsofts "$one"; then
			printf '%s\n' "$one"
			break
		fi
	done
}

# windows_disks: a Windows on this computer has the file too. Its disk is opened for reading only.
windows_disks() {
	local disk disks
	mapfile -t disks < <(lsblk -rnpo PATH,FSTYPE,MOUNTPOINT | awk '$2 == "ntfs" && $3 == "" {print $1}')
	[[ ${#disks[@]} -gt 0 ]] || return 0
	say "This computer has a Windows disk. The setup looks for the file there. Your computer may ask for your password."
	for disk in "${disks[@]}"; do
		udisksctl mount -b "$disk" -o ro >/dev/null 2>&1 || continue
		keep_file
		udisksctl unmount -b "$disk" >/dev/null 2>&1
		[[ ! -s $file ]] || return 0
	done
}

keep() {
	mkdir -p "$data" && install -m600 "$1" "$file" || die "Could not copy $1."
	say "Found the Microsoft file. You can delete your copy when the game runs."
}

# keep_file: copy Microsoft's file to the setup's folder, if it is somewhere now.
keep_file() {
	local found size
	found=$(microsoft_file)
	[[ -n $found ]] || return 1
	# It may still be copied.
	size=$(stat -c %s "$found") && sleep 1 && [[ $(stat -c %s "$found") == "$size" ]] || return 1
	keep "$found"
}

# window ARGUMENTS: show a window until it is answered, or until the file is there. That ends it with 9.
window() {
	local process status
	zenity --title="Forza Motorsport" --width=700 "$@" >"$answer" 2>/dev/null &
	process=$!
	while kill -0 $process 2>/dev/null; do
		if keep_file; then
			kill $process 2>/dev/null
			return 9
		fi
		sleep 1
	done
	wait $process
	status=$?
	return $status
}

# steps PAGE TEXT..: what the player has to do. The text can be read with the arrow keys, and copied.
steps() {
	local page=$1 status
	shift
	printf '%s\n' "$@" "" \
		"Where the file goes: into your Downloads folder, $downloads. It can also stay on a USB stick. Its name must stay xgameruntime.dll." \
		"You do nothing else with it. The setup copies it to the right place, says so, and goes on by itself." \
		"Leave this window open until then. The button Open the web page opens $page" >"$answer.steps"
	while :; do
		window --text-info --height=500 --ok-label="Open the web page" --cancel-label="Back" --filename="$answer.steps"
		status=$?
		[[ $status == 0 ]] || return $status
		xdg-open "$page" >/dev/null 2>&1
	done
}

# get_file: the only thing that the player has to bring.
get_file() {
	local answer downloads picked
	local kit="Get it from Microsoft's web page" windows="Get it from a Windows computer" have="Choose the file"
	keep_file || [[ -s $file ]] || windows_disks
	[[ ! -s $file ]] || return 0
	downloads=$(xdg-user-dir DOWNLOAD)
	answer=$(mktemp) || die "Could not write to the temporary folder."
	say "The game needs one more file. A window tells you how to get it."
	until [[ -s $file ]]; do
		# The last button comes first in the window.
		window --question --switch --extra-button="Stop" --extra-button="$have" --extra-button="$windows" --extra-button="$kit" --text="The game needs one file from Microsoft that this setup may not include: xgameruntime.dll. You get it yourself, once, and decide where from. Each button explains the steps first. There, press Control+Home to read from the top.

If you have the file already, put it into your Downloads folder, or press Choose the file."
		picked=$(<"$answer")
		case $picked in
		"$kit")
			steps "$developer_kit" "This page of Microsoft has the file in its developer kit for Windows games. You do not need Windows." \
				"The license of the kit allows using it only to develop and test Windows games. It is under License Info on the page. Read it and decide yourself." \
				"Nobody has tried the kit's file with this game on SerrebiOS yet." "" \
				"Step 1. Press Open the web page below." \
				"Step 2. On the page, choose Download package. It is about 140 MB. Save it in your Downloads folder, and wait until it is complete." \
				"Step 3. The file is inside that package. To take it out, copy the next line, paste it into MATE Terminal and press Enter:" \
				"unzip -j \"$downloads\"/microsoft.gdk.windows.*.nupkg '*/bin/x64/xgameruntime.dll' -d \"$downloads\""
			;;
		"$windows")
			steps "$gaming_services" "Step 1. On the Windows computer, install Gaming Services from the Microsoft Store. Its page is $gaming_services" \
				"Step 2. There, open the folder C:\\Windows\\System32 and copy the file xgameruntime.dll to a USB stick." \
				"Step 3. Plug the stick into this computer. The setup finds the file on it, so you do not have to copy it to Downloads." \
				"If nothing happens, open the stick in the file manager once."
			;;
		"$have")
			window --file-selection --filename="$downloads/" || continue
			picked=$(<"$answer")
			if microsofts "$picked"; then
				keep "$picked"
			else
				zenity --error --title="Forza Motorsport" --width=500 --text="This is not a file that the game can use. It must be the 64-bit xgameruntime.dll from Microsoft." 2>/dev/null
			fi
			;;
		*)
			[[ -s $file ]] || { rm -f "$answer" "$answer.steps"; die "The setup stopped, because the Microsoft file is missing. Open Forza Motorsport again when you have it."; }
			;;
		esac
	done
	rm -f "$answer" "$answer.steps"
}

finish() {
	# The setup looks for the password store, but does not start it.
	busctl --user --timeout=20 call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus StartServiceByName su org.freedesktop.secrets 0 >/dev/null 2>&1
	say "Checking and installing. This takes a few minutes."
	if [[ $(phase) == AWAITING_STEAM_PREFIX ]]; then
		plan_and finish --threading-dll "$file"
	else
		composed finish --threading-dll "$file" >/dev/null
	fi || die "The setup stopped. The message above says why."
}

login() {
	[[ -x $xodus ]] || die "Forza Motorsport is not set up yet."
	# After hours of downloading, the player may be in another window.
	notify-send -a "Forza Motorsport" "Forza Motorsport needs you" "Sign in to Xbox in the setup window." 2>/dev/null
	say "First your computer asks for your password, to read its hardware number. Xbox registers the computer with it." \
		"Then a window opens for signing in with your Microsoft account."
	"$xodus" login
}

signed_in() { grep -q '^PASS Xodus user sign-in' < <("$HOME/.local/bin/forza-doctor" 2>/dev/null); }

ready() {
	if ! signed_in; then
		login
		signed_in || die "You are not signed in to Xbox, and the game stops at its first picture without that. Open Forza Motorsport again to sign in."
	fi
	steam configure || exit
	say "Forza Motorsport starts. If it stops while it loads your profile, open it again."
	steam play
}

setup() {
	local state
	same_folders || exit
	state=$(phase)
	if [[ $state == NOT_STARTED || $state == ROLLED_BACK ]]; then
		say "This installs Forza Motorsport from your Steam account and starts it. Linux support is an experimental project by volunteers, and not every computer can run the game." \
			"You need the game in Steam and a Microsoft account. The game is about 145 GB, and the setup needs 45 GB more. The download can take hours. The computer stays awake meanwhile."
		ask "Continue?" || exit 0
	fi
	# Before the download of the game, which is very large. The steps that are done have used the file already.
	[[ $state == READY_TO_ATTEMPT || ($state == INSTALLING_FINISH && -s $file) ]] || get_file
	steam install || exit
	case $state in
	NOT_STARTED | ROLLED_BACK | PREPARING) prepare && first_start && finish && ready ;;
	AWAITING_STEAM_PREFIX) first_start && finish && ready ;;
	INSTALLING_FINISH) first_start && finish && ready ;;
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
	setup
	;;
login) login ;;
status) composed status && "$HOME/.local/bin/forza-doctor" ;;
remove)
	ask "This removes the setup, not the game. Continue?" || exit 0
	steam stop || exit
	composed rollback --confirm ROLLBACK
	;;
*) die "Usage: forza-motorsport [setup | login | status | remove]" ;;
esac
