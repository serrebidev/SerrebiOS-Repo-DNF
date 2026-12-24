#!/usr/bin/bash
# shadow-rine: install the audio game Shadow Rine with Audiogame Manager, which calls it Shadow Line, and start it.
# It answers everything that Audiogame Manager and the game would ask.
set -uo pipefail
export WINEPREFIX=${XDG_DATA_HOME:-$HOME/.local/share}/audiogame-manager/protonBottles/shadow-line GAMEID=shadow-line STORE=none
games=${XDG_CONFIG_HOME:-$HOME/.config}/storm-games/audiogame-manager/games.conf
folder="$WINEPREFIX/drive_c/Program Files (x86)/GalaxyLaboratory/ShadowRine_FullVoice"

die() {
	printf '%s\n' "$@" >&2
	exit 1
}
# The last thing that Audiogame Manager does.
installed() { [[ -s $folder/play_sr.exe ]] && grep -qs 'umuGameId=shadow-line' "$games"; }
running() { pgrep -u $UID -f 'play_sr[.]exe' >/dev/null; }

install_game() {
	local windows closer
	windows=$(mktemp -d) || die "Could not write to the temporary folder."
	# In place of yad's windows: say what is being done, and answer OK. The texts tell the player to do what choose_settings does.
	cat >"$windows/yad" <<'YAD'
#!/usr/bin/bash
for one; do [[ $one != --text=* ]] || text=${one#--text=}; done
case " $* " in
*" --text-info "*) grep -iE "could not|did not|error|requires" >&3 ;;
*" --progress "*) echo "$text" >&3 && cat >/dev/null ;;
*) echo "$text" >&3 ;;
esac
exit 0
YAD
	chmod +x "$windows/yad"
	echo "Installing Shadow Rine. The game is a 500 MB download. The first time, Proton and other parts for Windows games add about 3 GB. You have nothing to do until the game opens."
	# The game's installer opens the game when it is done, and waits until somebody closes it.
	while sleep 5; do pkill -u $UID -f 'play_sr[.]exe'; done &
	closer=$!
	PATH=$windows:$PATH audiogame-manager -I "Shadow Line" 3>&1 </dev/null >"$windows/log" 2>&1
	kill "$closer" 2>/dev/null
	installed || die "The installation stopped. Its last messages:" "$(tail -n 5 "$windows/log")" "Open Shadow Rine again to repeat it."
	rm -rf "$windows"
}

# The game's own settings file after choosing English Menu and NVDA in it. Without it, the game starts in Japanese with
# two messages that cannot be read. Its other settings are the game's defaults. The player's own file stays.
choose_settings() {
	local settings="$folder/SystemData/config.dat"
	[[ ! -s $settings ]] || return 0
	base64 -d <<'DATA' | gzip -d >"$settings.new" && mv "$settings.new" "$settings" || die "Could not write the game's settings."
H4sIAAAAAAACA52VPWzTQBTHry1qi8QQCSSoGAgjAwsjAypf5UMCZUSoKDknr45T+874zm4cdWBjYEViYMnAUCGEOrKBBAMLA0wM
CCExsCHEgDKAzLtL2pLeDU/Y+st3v/j38i4nx12VFqzG2BJjrDHP7LHI9o4DbAZPZsOmOGOvLg8sPvgPP4Q5TPRrHv8o5qTHP7LP
b5jvv/N5yjeTu5hNjz+/zz+G6S4NHP8hZkjsf+uC2/8TzDOi3/Wsf9usi+h/ueb6bzDviH7jhuu/x3wk+i8uuf4nzFei3/L43zDf
if6ix/+JGRH97Yuu/xszN0Pzb3n8BSTHif7V865/Askpot+/4vqnkZwl+nWPfw7JdaL/dsX1byJZJfqpx28h6RF95vn9BZI+0W94
nt9NJPeJ/sizfw+QPCL6Q4//GMlTov9j2fWfI3lJ3b9V13+N5APRb912/TUpVDQA+3+dqBSgY18nPVkq0OtQMvOyschc65hlzD3r
zv5PApl1JqXrk0o7VWuTRrENvg5ZIjtg15GACkuZ2x4LGbUhjXkpUx1JYfuIuQhzHo5vDsKkkDEbjaoKRGGGw19VhZoZbv2pKgW7
o1LtDDd4JiIRNmXQg7ZWMhcdW1pDX0cizTWbw5niaWQbEHliPzYg49rOz+zeEOeJJaZEwtMg1FE8bm4t4wkYgS3gDAoQ2tYbFyuV
hmRvzoMYmjzL5EaHq65FbSl0JuMYsua4q9lpWESF3fe/Myew8iYIAAA=
DATA
}

[[ $UID != 0 ]] || die "Run this as yourself, not as root."
! grep -qw rd.live.image /proc/cmdline || die "This needs an installed system, not the live session."
! running || die "Shadow Rine is running already."
installed || install_game
choose_settings
echo "Shadow Rine starts. Press Space on Start Game, and Enter at the title screen."
cd "$folder" || die "Could not open $folder."
setsid --fork umu-run "$folder/play_sr.exe" </dev/null >/dev/null 2>&1
