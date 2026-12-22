#!/bin/bash
# Prepare the existing SerrebiOS games prefix for Battle.net and Hearthstone.
#
# Works only on ~/.local/wine64. Never touches ~/.wine (that prefix belongs
# to Linda, the screen reader). Downloads Blizzard's Battle.net setup program
# from battle.net at run time; no Blizzard files are in the package.
# Idempotent, no prompts, plain output. Safe to re-run.
set -uo pipefail

export WINEPREFIX="$HOME/.local/wine64"
export WINEDEBUG=-all
export WINE_SIMULATE_WRITECOPY=1
SETUP_URL='https://www.battle.net/download/getInstallerForGame?os=win&version=LIVE&gameProgram=BATTLENET_APP'
GAMES="$HOME/Games"

if [ ! -d "$WINEPREFIX" ]; then
    echo "Games prefix $WINEPREFIX not found. Nothing was done." >&2
    echo "This helper prepares an existing games prefix only." >&2
    exit 1
fi

# Lutris and the 32-bit libraries are not in the image any more. The first
# staging run installs them; later runs find them already there.
if ! rpm -q lutris >/dev/null 2>&1; then
    echo "Installing Lutris and the 32-bit libraries Battle.net needs. This first run needs an internet connection."
    if ! sudo dnf5 --refresh install serrebi-hearthstone-deps; then
        echo "The libraries were not installed. Nothing else was done." >&2
        exit 1
    fi
fi
echo "Preparing games prefix: $WINEPREFIX"

# 1. Core fonts: Battle.net needs Arial.
FONTS="$WINEPREFIX/drive_c/windows/Fonts"
if find "$FONTS" -maxdepth 1 -iname 'arial*.ttf' 2>/dev/null | grep -q .; then
    echo "Arial is already installed in the prefix (corefonts present). Skipping winetricks."
else
    echo "Arial not found. Installing corefonts with winetricks."
    if ! winetricks -q corefonts; then
        echo "corefonts could not be installed. Run this helper again." >&2
        exit 1
    fi
    echo "corefonts installed."
fi

# 2. DXVA2 backend registry value (Wine Staging, as in the Lutris script).
current=$(wine reg query 'HKEY_CURRENT_USER\Software\Wine\DXVA2' /v backend 2>/dev/null | tr -d '\r')
if printf '%s\n' "$current" | grep -qE 'REG_SZ[[:space:]]+va[[:space:]]*$'; then
    echo "DXVA2 backend is already set to va. Keeping it."
else
    if ! wine reg add 'HKEY_CURRENT_USER\Software\Wine\DXVA2' /v backend /t REG_SZ /d va /f >/dev/null; then
        echo "The DXVA2 backend could not be set. Run this helper again." >&2
        exit 1
    fi
    echo "Set DXVA2 backend to va."
fi

# 3. Pre-seeded Battle.net.config with the Lutris script values.
CFG_DIR="$WINEPREFIX/drive_c/users/$USER/AppData/Roaming/Battle.net"
CFG="$CFG_DIR/Battle.net.config"
if [ -f "$CFG" ] && grep -qE '"HardwareAcceleration"[[:space:]]*:[[:space:]]*"false"' "$CFG"; then
    echo "Battle.net.config already present with hardware acceleration off. Keeping it: $CFG"
elif [ -s "$CFG" ]; then
    # Battle.net keeps the user's own settings in this file, so change only this one.
    if ! python3 - "$CFG" <<'PYTHON'
import json
import os
import sys

path = sys.argv[1]
with open(path, encoding="utf-8-sig") as file:
    config = json.load(file)
config.setdefault("Client", {})["HardwareAcceleration"] = "false"
with open(path + ".tmp", "w", encoding="utf-8") as file:
    json.dump(config, file, indent=4)
os.replace(path + ".tmp", path)
PYTHON
    then
        echo "Hardware acceleration could not be turned off in $CFG." >&2
        exit 1
    fi
    echo "Turned hardware acceleration off in Battle.net.config: $CFG"
else
    mkdir -p "$CFG_DIR"
    cat >"$CFG" <<'JSON'
{
    "Client": {
        "GameLaunchWindowBehavior": "2",
        "GameSearch": {
            "BackgroundSearch": "true"
        },
        "HardwareAcceleration": "false",
        "Install": {
            "DownloadLimitNextPatchInBps": "0"
        },
        "Sound": {
            "Enabled": "false"
        },
        "Streaming": {
            "StreamingEnabled": "false"
        }
    }
}
JSON
    echo "Wrote Battle.net.config: $CFG"
fi

# 4. Battle.net setup program, downloaded from Blizzard at run time.
mkdir -p "$GAMES"
existing=$(find "$GAMES" -maxdepth 1 -iname '*battle.net*setup*.exe' -size +0c 2>/dev/null | head -n 1)
if [ -n "$existing" ]; then
    echo "Battle.net setup program already downloaded: $existing. Keeping it."
else
    echo "Downloading Battle.net setup program from battle.net."
    if ! curl -fL --retry 3 -o "$GAMES/Battle.net-Setup.exe.tmp" "$SETUP_URL"; then
        echo "Battle.net setup download failed. Nothing was downloaded." >&2
        rm -f "$GAMES/Battle.net-Setup.exe.tmp"
        exit 1
    fi
    mv "$GAMES/Battle.net-Setup.exe.tmp" "$GAMES/Battle.net-Setup.exe"
    echo "Downloaded: $GAMES/Battle.net-Setup.exe"
fi

# 5. Launcher scripts in ~/Games.
write_launcher() {
    local path="$1"
    if [ -f "$path" ] && grep -q 'WINE_SIMULATE_WRITECOPY=1' "$path" && grep -q 'local/wine64' "$path"; then
        echo "Launcher already present, keeping it: $path"
        cat >/dev/null
    else
        cat >"$path"
        chmod +x "$path"
        echo "Wrote launcher: $path"
    fi
}

write_launcher "$GAMES/install-battlenet.sh" <<'LAUNCHER'
#!/bin/bash
# Install Battle.net into the SerrebiOS games prefix.
export WINEPREFIX="$HOME/.local/wine64"
export WINE_SIMULATE_WRITECOPY=1
SETUP=$(find "$HOME/Games" -maxdepth 1 -iname '*battle.net*setup*.exe' 2>/dev/null | head -n 1)
if [ -z "$SETUP" ]; then
    echo "Battle.net setup program not found in $HOME/Games. Run serrebi-hearthstone-stage first." >&2
    exit 1
fi
exec wine "$SETUP" "$@"
LAUNCHER

write_launcher "$GAMES/play-battlenet.sh" <<'LAUNCHER'
#!/bin/bash
# Start Battle.net from the SerrebiOS games prefix.
export WINEPREFIX="$HOME/.local/wine64"
export WINE_SIMULATE_WRITECOPY=1
LAUNCHER="$WINEPREFIX/drive_c/Program Files (x86)/Battle.net/Battle.net Launcher.exe"
if [ ! -f "$LAUNCHER" ]; then
    echo "Battle.net is not installed in the games prefix yet. Run $HOME/Games/install-battlenet.sh first." >&2
    exit 1
fi
exec wine "$LAUNCHER" "$@"
LAUNCHER

echo "Done. Games prefix is staged for Battle.net."
echo "Install Battle.net with: $GAMES/install-battlenet.sh"
echo "Start Battle.net with: $GAMES/play-battlenet.sh"
