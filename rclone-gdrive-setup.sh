#!/bin/bash
# Connect this user's Google Drive through rclone and mount it at ~/GoogleDrive.
#
# Uses the SerrebiOS OAuth client shipped in the serrebi-rclone-gdrive
# package. Google's sign-in opens in the browser; the token it returns stays
# in this user's own rclone config and nowhere else. The mount streams files
# on demand with no local cache, so nothing is downloaded until a program
# actually reads it.
set -euo pipefail

defaults=/usr/share/serrebi-rclone-gdrive/client.conf
client_id=$(sed -n 's/^client_id *= *//p' "$defaults")
client_secret=$(sed -n 's/^client_secret *= *//p' "$defaults")
if [ -z "$client_id" ] || [ -z "$client_secret" ]; then
    echo "The SerrebiOS client settings are missing from $defaults" >&2
    exit 1
fi
mkdir -p "$HOME/GoogleDrive"
if rclone listremotes | grep -qx 'gdrive:'; then
    echo "The gdrive remote already exists; it is left as it is."
else
    rclone config create gdrive drive client_id "$client_id" client_secret "$client_secret" scope drive
fi
systemctl --user daemon-reload
systemctl --user enable --now serrebi-rclone-gdrive.service
echo "Google Drive is mounted at $HOME/GoogleDrive, files on demand."
