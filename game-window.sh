#!/usr/bin/sh
# game-window COMMAND: run the setup of a game in the terminal window that its menu entry opened.
# A screen reader reads new text only once the window has the focus.
sleep 2
# The downloads can take longer than the time after which the computer goes to sleep.
awake="systemd-inhibit --what=idle:sleep --why=Installation"
$awake true 2>/dev/null || awake=
# After success, the game is what the player wants to hear, not this window.
$awake "$1" || {
	printf 'Press Enter to close this window. '
	read -r _
}
