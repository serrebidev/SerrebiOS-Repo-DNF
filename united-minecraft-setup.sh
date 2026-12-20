#!/bin/bash
# Stage the United Minecraft mod into ~/.minecraft.
#
# By default this installs the Fabric Loader profile for Minecraft 26.4.1
# and copies Fabric API and the mod's Fabric jar into ~/.minecraft/mods.
# With --neoforge it runs the NeoForge installer instead and copies the
# mod's NeoForge jar. NeoForge 26.4.1.3-beta is a beta; Fabric is the
# project's recommended default and the one staged without the flag.
#
# The loader installers are downloaded from the loaders' own Maven
# servers when this runs; no installer is packaged. Minecraft itself is
# never downloaded: it is the user's own purchase, installed with its
# own launcher, which then offers the staged profile.
set -euo pipefail

MC_VERSION=26.4.1
FABRIC_LOADER=0.20.1
FABRIC_INSTALLER=1.1.2
NEOFORGE_VERSION=26.4.1.3-beta
SHARE=/usr/share/serrebi-united-minecraft
MC_DIR="${MINECRAFT_DIR:-$HOME/.minecraft}"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/serrebi-united-minecraft"
mkdir -p "$MC_DIR/mods" "$CACHE"

fetch() {
    if [ ! -f "$2" ]; then
        curl -fL --retry 3 -o "$2.tmp" "$1"
        mv "$2.tmp" "$2"
    fi
}

case "${1:-}" in
    "")
        installer="$CACHE/fabric-installer-$FABRIC_INSTALLER.jar"
        fetch "https://maven.fabricmc.net/net/fabricmc/fabric-installer/$FABRIC_INSTALLER/fabric-installer-$FABRIC_INSTALLER.jar" "$installer"
        java -jar "$installer" client -dir "$MC_DIR" -mcversion "$MC_VERSION" -loader "$FABRIC_LOADER"
        cp -f "$SHARE/fabric-api.jar" "$SHARE/united-minecraft-fabric.jar" "$MC_DIR/mods/"
        echo "United Minecraft (Fabric) is staged in $MC_DIR."
        echo "Start Minecraft with the Fabric profile for $MC_VERSION."
        ;;
    --neoforge)
        installer="$CACHE/neoforge-$NEOFORGE_VERSION-installer.jar"
        fetch "https://maven.neoforged.net/releases/net/neoforged/neoforge/$NEOFORGE_VERSION/neoforge-$NEOFORGE_VERSION-installer.jar" "$installer"
        java -jar "$installer" --install-client "$MC_DIR"
        cp -f "$SHARE/united-minecraft-neoforge.jar" "$MC_DIR/mods/"
        echo "United Minecraft (NeoForge) is staged in $MC_DIR."
        echo "Start Minecraft with the NeoForge profile for $MC_VERSION."
        ;;
    *)
        echo "Usage: serrebi-united-minecraft-setup [--neoforge]" >&2
        exit 2
        ;;
esac
