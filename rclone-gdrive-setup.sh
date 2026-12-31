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
#
# --name NAME connects one more Google account, at ~/Cloud/NAME.
set -euo pipefail

own='' name=gdrive
while [ $# -gt 0 ]; do
    case "$1" in
        --own) own=1 ;;
        --name) name=${2:?--name needs a name}; shift ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done
if [[ ! $name =~ ^[[:alnum:]_.+@][[:alnum:]_.+@\ -]*$ || $name == . || $name == .. || $name == *" " ]]; then
    echo "A name can have letters, numbers, spaces and _ - . + @, and starts with a letter or number." >&2
    exit 1
fi
if [ "$name" = gdrive ]; then
    folder=$HOME/GoogleDrive unit=serrebi-rclone-gdrive.service
else
    folder=$HOME/Cloud/$name unit=$(systemd-escape --template=serrebi-rclone@.service -- "$name")
fi
defaults=/usr/share/serrebi-rclone-gdrive/client.conf
if [ "$own" ]; then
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
mkdir -p "$folder"
remote=$(rclone config show "$name")
action=()
if [[ $remote != *"type = "* ]]; then
    action=(create "$name" drive)
elif [[ $remote != *"type = drive"* ]]; then
    echo "The rclone remote named $name is for another service. Rename it in Rclone Manager first." >&2
    exit 1
elif [ "$own" ]; then
    action=(update "$name")
elif ! error=$(rclone lsd "$name:" --retries 1 2>&1 >/dev/null); then
    # Sign in again if that was never finished or Google no longer accepts it. Anything else, such as no internet, stays an error.
    if [[ ! $error =~ empty\ token|invalid_grant|invalid_client|unauthorized_client|deleted_client ]]; then
        echo "$error" >&2
        exit 1
    fi
    action=(update "$name")
    # A client of your own that still works stays.
    if [[ $remote == *"client_id = "[!$'\n']* && ! $error =~ _client ]]; then client=(); fi
fi
if [ ${#action[@]} -gt 0 ]; then
    # A sign-in that still waits in another window holds the port the browser answers to.
    pkill -u "$UID" -f '^rclone config (create|update) ' || true
    # It prints the new sign-in, which belongs in no log. Google asks which account to use, even if the browser
    # is signed in to one already.
    if ! rclone config "${action[@]}" "${client[@]}" scope drive \
        auth_url 'https://accounts.google.com/o/oauth2/auth?prompt=select_account' >/dev/null; then
        # An additional account that was not finished must not stay in the list of accounts.
        if [ "${action[0]}" = create ] && [ "$name" != gdrive ]; then
            rclone config delete "$name" >/dev/null || true
            rmdir "$folder" || true
        fi
        exit 1
    fi
fi
if ! systemctl --user --quiet is-active "$unit"; then
    if mountpoint -q "$folder"; then
        if [ "$name" = gdrive ]; then
            echo "Google Drive is already at $folder."
            exit
        elif [ ${#action[@]} -eq 0 ]; then
            # Rclone Manager opened it for this session. From the next login on, the service does.
            systemctl --user enable "$unit"
            echo "Google Drive is already at $folder."
            exit
        fi
        fusermount3 -uz "$folder"
    fi
    if [ -n "$(ls -A "$folder")" ]; then
        echo "The folder ${folder#"$HOME/"} in your home folder already has files in it. Move them somewhere else, then try again." >&2
        exit 1
    fi
fi
systemctl --user daemon-reload
systemctl --user enable "$unit"
# A running mount keeps the old sign-in.
if [ ${#action[@]} -gt 0 ]; then verb=restart; else verb=start; fi
if ! systemctl --user $verb "$unit"; then
    journalctl --user --unit "$unit" --identifier rclone --lines 1 --output cat >&2
    exit 1
fi
echo "Google Drive is mounted at $folder, files on demand."
