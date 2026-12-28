#!/bin/bash
# Connect this user's Google Drive through rclone and mount it at ~/GoogleDrive.
#
# Uses the SerrebiOS OAuth client shipped in the serrebi-rclone-gdrive
# package. Google's sign-in opens in the browser; the token it returns stays
# in this user's own rclone config and nowhere else. The mount streams files
# on demand, so nothing is downloaded until a program actually reads it.
# Google Drive in app search (serrebios-cloud) runs this too.
#
# serrebi-rclone-gdrive-setup --own reads your own client ID and client secret
# from two lines of input. Google lets only 100 people use a client it has not
# verified, and your own has no such limit.
set -euo pipefail

defaults=/usr/share/serrebi-rclone-gdrive/client.conf
if [ "${1:-}" = --own ]; then
    read -r client_id
    read -r client_secret
else
    client_id=$(sed -n 's/^client_id *= *//p' "$defaults")
    client_secret=$(sed -n 's/^client_secret *= *//p' "$defaults")
fi
if [ -z "$client_id" ] || [ -z "$client_secret" ]; then
    echo "The client ID or client secret is missing." >&2
    exit 1
fi
client=(client_id "$client_id" client_secret "$client_secret")
mkdir -p "$HOME/GoogleDrive"
remote=$(rclone config show gdrive)
action=()
if [[ $remote != *"type = "* ]]; then
    action=(create gdrive drive)
elif [[ $remote != *"type = drive"* ]]; then
    echo "The rclone remote named gdrive is for another service. Rename it in Rclone Manager first." >&2
    exit 1
elif [ "${1:-}" = --own ]; then
    action=(update gdrive)
elif ! error=$(rclone lsd gdrive: --retries 1 2>&1 >/dev/null); then
    # Sign in again if that was never finished or Google no longer accepts it. Anything else, such as no internet, stays an error.
    if [[ ! $error =~ empty\ token|invalid_grant|invalid_client|unauthorized_client|deleted_client ]]; then
        echo "$error" >&2
        exit 1
    fi
    action=(update gdrive)
    # A client of your own that still works stays.
    if [[ $remote == *"client_id = "[!$'\n']* && ! $error =~ _client ]]; then client=(); fi
fi
if [ ${#action[@]} -gt 0 ]; then
    # A sign-in that still waits in another window holds the port the browser answers to.
    pkill -u "$UID" -f '^rclone config (create|update) gdrive ' || true
    # It prints the new sign-in, which belongs in no log.
    rclone config "${action[@]}" "${client[@]}" scope drive >/dev/null
fi
unit=serrebi-rclone-gdrive.service
if ! systemctl --user --quiet is-active $unit; then
    if mountpoint -q "$HOME/GoogleDrive"; then
        echo "Google Drive is already at $HOME/GoogleDrive."
        exit
    fi
    if [ -n "$(ls -A "$HOME/GoogleDrive")" ]; then
        echo "The folder GoogleDrive in your home folder already has files in it. Move them somewhere else, then try again." >&2
        exit 1
    fi
fi
systemctl --user daemon-reload
systemctl --user enable $unit
# A running mount keeps the old sign-in.
if [ ${#action[@]} -gt 0 ]; then verb=restart; else verb=start; fi
if ! systemctl --user $verb $unit; then
    journalctl --user --unit $unit --identifier rclone --lines 1 --output cat >&2
    exit 1
fi
echo "Google Drive is mounted at $HOME/GoogleDrive, files on demand."
