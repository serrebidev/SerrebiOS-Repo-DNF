"""Run in a Fedora 45 build container. Only package the selected SerrebiOS files."""
import datetime
import hashlib
import io
import os
import re
import runpy
import shutil
import subprocess
import sys
import urllib.request
import urllib.error
import time
import json
import traceback
import tarfile
from pathlib import Path

overlay = Path("/src/overlay")
updater = runpy.run_path(str(overlay / "usr/local/bin/serrebi-apps-update"))
release = os.environ["RELEASE"]
assert re.fullmatch(r"[0-9]+[.][0-9]+", release)
output = Path("/output")
root = Path("/tmp/payload")
# AutoReqProv is off because the apps bundle most libraries, so name the system ones here.
GUI = "gtk3 glibc libstdc++ libSM"
# The United Minecraft setup command, written into its package by github().
# It lives here, not in a loose script file, so editing it changes build.py
# and the publish pipeline rebuilds the package.
UNITED_SETUP = """#!/bin/bash
# Stage the United Minecraft mod into ~/.minecraft.
#
# By default this installs the Fabric Loader profile for the mod's Minecraft version
# and copies Fabric API and the mod's Fabric jar into ~/.minecraft/mods.
# With --neoforge it runs the NeoForge installer instead and copies the
# mod's NeoForge jar. NeoForge builds are often betas; Fabric is the
# project's recommended default and the one staged without the flag.
#
# The loader installers are downloaded from the loaders' own Maven
# servers when this runs; no installer is packaged. Minecraft itself is
# never downloaded: it is the user's own purchase, installed with its
# own launcher, which then offers the staged profile.
set -euo pipefail

MC_VERSION=@MINECRAFT@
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
        # The Fabric installer adds its profile to the launcher's profile
        # file; a machine that never ran a launcher has none, so seed the
        # empty file the launcher itself would have created.
        if [ ! -f "$MC_DIR/launcher_profiles.json" ]; then
            printf '{"profiles":{},"version":3}\\n' > "$MC_DIR/launcher_profiles.json"
        fi
        FABRIC_INSTALLER=$(curl -fsSL --retry 3 https://meta.fabricmc.net/v2/versions/installer |
            python3 -c 'import json, sys; print(next(v["version"] for v in json.load(sys.stdin) if v["stable"]))')
        installer="$CACHE/fabric-installer-$FABRIC_INSTALLER.jar"
        fetch "https://maven.fabricmc.net/net/fabricmc/fabric-installer/$FABRIC_INSTALLER/fabric-installer-$FABRIC_INSTALLER.jar" "$installer"
        java -jar "$installer" client -dir "$MC_DIR" -mcversion "$MC_VERSION"
        cp -f "$SHARE/fabric-api.jar" "$SHARE/united-minecraft-fabric.jar" "$MC_DIR/mods/"
        echo "United Minecraft (Fabric) is staged in $MC_DIR."
        echo "Start Minecraft with the Fabric profile for $MC_VERSION."
        ;;
    --neoforge)
        # NeoForge numbers its builds after Minecraft: 26.4.1.3-beta is for 26.4.1, 26.4.0.34-beta for 26.4.
        case "$MC_VERSION" in *.*.*) series=$MC_VERSION ;; *) series=$MC_VERSION.0 ;; esac
        NEOFORGE_VERSION=$(curl -fsSL --retry 3 https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml |
            sed -n 's:.*<version>\\(.*\\)</version>.*:\\1:p' | grep -F "$series." | grep "^$series" | sort -V | tail -n 1) || true
        if [ -z "$NEOFORGE_VERSION" ]; then
            echo "No NeoForge build for Minecraft $MC_VERSION was found." >&2
            exit 1
        fi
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
"""
failed = []


def attempt(name, step, *args):
    """Run one build step. A broken upstream must not hold back the other packages."""
    for last in (False, True):  # a download or mirror can fail once
        try:
            return step(*args)
        except Exception as error:
            traceback.print_exc()
            shutil.rmtree(root, ignore_errors=True)
            if last:
                failed.append(f"{name}: BROKEN does not build: {type(error).__name__}: {error}".replace("\n", " ")[:500])
                return
        time.sleep(60)


def download(url, path, sha256):
    """Put the pinned file at path. A copy there that is damaged or of another version is replaced."""
    for _ in range(2):
        if not path.exists():
            urllib.request.urlretrieve(url, path)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == sha256:
                return
        path.unlink()
    raise ValueError(f"{path.name} does not match its SHA-256")


def release_file(repo, tag, filename, path, sha256):
    """Download a file of a GitHub release. Some projects replace the files of one release, also after update.py has
    looked: then ask GitHub for the checksum that the file has now."""
    url = f"https://github.com/{repo}/releases/download/{tag}/{filename}"
    try:
        download(url, path, sha256)
    except ValueError:
        assets = github_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}")["assets"]
        now, = (asset["digest"] for asset in assets if asset["name"] == filename)
        download(url, path, now.removeprefix("sha256:"))


def unchanged(name, source, recipe):
    """Whether the published package has the same source and was built the same way. changed.py then keeps it.

    shortcut: a new version of a library it is linked to does not count, change the recipe if Fedora breaks one.
    """
    import inspect
    import json

    key = hashlib.sha256((source + inspect.getsource(recipe)).encode()).hexdigest()
    (output / f"{name}-key").write_text(key)
    return json.loads(Path("published.json").read_text()).get(name, "").endswith(f" {key}")


LIBRARIES = {"caster": " /usr/bin/ffmpeg pipewire-utils pulseaudio-utils speech-dispatcher-utils avahi-tools glib2", "scrcpy": " android-tools",
             "accessible-iptv": " sdl2-compat", "blindrss": " sdl2-compat webkit2gtk4.1", "paperback": " webkit2gtk4.1",
             "blindrss-classic": " libwayland-server", "fastsm": " libwayland-server",
             "fastplay": " openssl3-libs speech-dispatcher-libs",
             "blindpilot": " webkit2gtk4.1", "plexible": " libglvnd-opengl", "tone-generator": " portaudio",
             # The names BlindFB's own launcher looks for. It does not start without them.
             "blindfb": " gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugin-libav",
             "ficary": " /usr/bin/ffmpeg libsecret", "genericmud": " libsecret",
             "playpalace": " nss nspr alsa-lib at-spi2-atk mesa-libgbm libxkbcommon cups-libs libsecret", "claude-web": " curl xdg-utils"}

# These programs would keep their settings beside themselves in /opt, where users cannot write.
LAUNCHERS = {
    "paperback": """export PAPERBACK_CONFIG_DIR="${PAPERBACK_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/Paperback}"
""",
    "playpalace": "set -- --force-renderer-accessibility \"$@\"\n",
    # It reads .env from the folder it starts in. Without one it answers only this computer. A second start opens the page.
    "claude-web": """config=${XDG_CONFIG_HOME:-$HOME/.config}/claude-web
mkdir -p "$config"
cd "$config"
page=http://127.0.0.1:${CLAUDE_WEB_PORT:-3001}
if [ $# = 0 ]; then
    if curl -s -o /dev/null "$page"; then exec xdg-open "$page"; fi
    set -- --no-window
fi
""",
    # Fedora's adb, so that only one version of its server runs.
    "scrcpy": "export ADB=/usr/bin/adb\n",
    # It uses its folder in ~/.config, which it shares with BlindRSS, once there is a config.json.
    "blindrss-classic": """config=${XDG_CONFIG_HOME:-$HOME/.config}/BlindRSS/config.json
if [ ! -e "$config" ]; then
    mkdir -p "${config%/*}"
    printf '{"download_path": "%s/Downloads/BlindRSS"}\\n' "$HOME" >"$config"
fi
"""}


def package(name, version, summary, requires, files, scriptlets="", epoch=0, extra=""):
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]+)*", version):
        raise ValueError(version)
    # People ask for "paperback", not "trypsynth-paperback".
    provides = "" if name == "serrebios-desktop" else f"Provides: {name.split('-', 1)[1]} = {version}-{release}.fc45\n"
    # rpmbuild rejects an empty Requires tag, and a blank line would end the preamble.
    requires_line = f"Requires: {requires}\n" if requires.strip() else ""
    spec = Path("/tmp/package.spec")
    spec.write_text(f"""%global source_date_epoch_from_changelog 0
%global __os_install_post %{{nil}}
%global debug_package %{{nil}}
%global _build_id_links none
%global _binary_payload w6.zstdio
Name: {name}
Epoch: {epoch}
Version: {version}
Release: {release}.fc45
Summary: {summary}
License: LicenseRef-SerrebiOS-distribution
URL: https://github.com/serrebidev/SerrebiOS-Repo-DNF
AutoReqProv: no
{requires_line}{provides}{extra}
%description
{summary} for the SerrebiOS Fedora 45 desktop.

%install
mkdir -p %{{buildroot}}
cp -a {root}/. %{{buildroot}}/

%files
%defattr(-,root,root,-)
{files}
{scriptlets}""")
    # Some archives have files only their builder may read, such as the music of Freight Fate.
    subprocess.run(["chmod", "-R", "a+rX", str(root)], check=True)
    subprocess.run(["rpmbuild", "-bb", "--define", f"_rpmdir {output}", str(spec)], check=True)
    shutil.rmtree(root)


def build_tinyasr(work, source, dest):
    archive = work / "tinyasr-0.2.0.crate"
    download(f"https://static.crates.io/crates/tinyasr/{archive.name}", archive,
             "7a0cfc01e26b2181615c656d724995c92ce12b193ab7099814110a23196ff119")
    with tarfile.open(archive) as crate:
        crate.extractall(work, filter="data")
    project = work / "tinyasr-0.2.0"
    # The published manifest turns off automatic discovery of src/main.rs.
    shutil.copyfile(project / "Cargo.toml.orig", project / "Cargo.toml")
    shutil.copyfile(source, project / "src/main.rs")
    subprocess.run(["cargo", "build", "--release", "--locked", "--offline", "--bin", "tinyasr"], cwd=project, check=True)
    program = "/usr/libexec/serrebios-tinyasr"
    license_file = "/usr/share/licenses/serrebios-tinyasr/LICENSE"
    for path, built in [(program, "target/release/tinyasr"), (license_file, "LICENSE")]:
        target = dest / path[1:]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(project / built, target)
    return [program, license_file]


def desktop():
    # Fedora owns these files. The hidden entry in /etc/skel overrides Orca for new accounts.
    fedora = {"/etc/dnf/automatic.conf", "/usr/share/anaconda/interactive-defaults.ks",
              "/etc/xdg/autostart/orca-autostart.desktop",
              # Fedora owns these too: geoclue2, anaconda and evolution-data-server ship
              # the originals, so the package cannot own the overlay's overrides.
              "/etc/xdg/autostart/geoclue-demo-agent.desktop",
              "/etc/xdg/autostart/liveinst-setup.desktop",
              "/etc/xdg/autostart/org.gnome.Evolution-alarm-notify.desktop"}
    files = [name for name in Path("desktop-files").read_text().splitlines() if name not in fedora]
    for name in files:
        target = root / name.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(overlay / name.lstrip("/"), target)
        target.chmod(0o755 if any(p in name for p in ("/bin/", "/xinitrc.d/", "/dispatcher.d/")) else 0o644)
    files.extend(build_tinyasr(Path("/tmp"), overlay.parent / "tinyasr.rs", root))
    # The same filename lets an administrator override the rule in /etc.
    rule = "/usr/lib/udev/rules.d/92-battery-pcie.rules"
    helper = "/usr/libexec/serrebios-battery-pcie"
    for path in (rule, helper):
        (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        files.append(path)
    (root / rule[1:]).write_text(
        'ACTION=="add|change|remove", SUBSYSTEM=="power_supply", RUN+="/usr/libexec/serrebios-battery-pcie"\n')
    (root / helper[1:]).write_text("""#!/bin/bash
policy=/sys/module/pcie_aspm/parameters/policy
marker=/run/serrebios-pcie-powersave
[[ -w $policy ]] || exit 0
exec 9>/run/serrebios-pcie.lock
flock 9 || exit 1
current=$(cat "$policy")
if systemd-ac-power; then
    [[ -e $marker ]] || exit 0
    if [[ $current == *'[powersave]'* ]]; then
        echo default > "$policy" || exit 1
    fi
    rm -f "$marker"
elif [[ $? == 1 && $current == *'[default]'* && " $current " == *' powersave '* ]]; then
    for battery in /sys/class/power_supply/*; do
        [[ -f $battery/type && $(<"$battery/type") == Battery ]] || continue
        [[ -f $battery/scope && $(<"$battery/scope") == Device ]] && continue
        [[ -f $battery/status && $(<"$battery/status") == Discharging ]] || continue
        touch "$marker" || exit 1
        echo powersave > "$policy" || { rm -f "$marker"; exit 1; }
        break
    done
fi
""")
    (root / helper[1:]).chmod(0o755)
    # Keep Linda in the login environment, including its AT-SPI and audio sockets.
    launcher = "/usr/libexec/serrebios-linda-priority"
    bus = "/usr/lib/systemd/user/at-spi-dbus-bus.service.d/priority.conf"
    for path in (launcher, bus):
        (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        files.append(path)
    (root / bus[1:]).write_text("[Service]\nCPUWeight=500\nIOWeight=1000\n")
    # Sound answers Linda, so it waits on nobody either.
    for unit in ("pipewire.service", "pipewire-pulse.service", "wireplumber.service"):
        path = f"/usr/lib/systemd/user/{unit}.d/50-serrebios-priority.conf"
        (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        (root / path[1:]).write_text("[Service]\nCPUWeight=500\nIOWeight=1000\n")
        files.append(path)
    # A weight only counts against its neighbours, so every level above Linda needs one too. Builds, containers and
    # updates still get all the processor time nobody else wants.
    for unit, section, weight in (("system/user.slice", "Slice", 500), ("system/user@.service", "Service", 500),
                                  ("system/lightdm.service", "Service", 500), ("system/brltty.service", "Service", 800),
                                  ("user/session.slice", "Slice", 500)):
        path = f"/usr/lib/systemd/{unit}.d/50-serrebios-priority.conf"
        (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        (root / path[1:]).write_text(f"[{section}]\nCPUWeight={weight}\nIOWeight={weight}\n")
        files.append(path)
    # Memory kept for Linda counts only as far as every level above her keeps as much.
    for unit, section in (("system/user.slice", "Slice"), ("system/user-.slice", "Slice"),
                          ("system/user@.service", "Service"), ("user/session.slice", "Slice")):
        path = f"/usr/lib/systemd/{unit}.d/50-serrebios-memory.conf"
        (root / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        (root / path[1:]).write_text(f"[{section}]\nMemoryMin=536870912\n")
        files.append(path)
    (root / launcher[1:]).write_text("""#!/bin/sh
# Fall back to direct startup if the user manager cannot create the scope.
# Once Linda starts, leave recovery to the session guard.
# The weights only order work that competes, and MemoryMin only keeps Linda's own
# pages resident. A build beside her keeps every cycle and byte nobody else wants.
systemd-run --user --scope --quiet --slice=session.slice -p CPUWeight=800 -p IOWeight=1000 \
    -p MemoryMin=536870912 -p OOMScoreAdjust=-500 \
    /bin/sh -c '/usr/local/bin/linda; exit 0' || exec /usr/local/bin/linda
""")
    (root / launcher[1:]).chmod(0o755)
    for path in ("etc/xdg/autostart/linda.desktop", "usr/local/bin/serrebios-session-guard"):
        entry = root / path
        entry.write_text(entry.read_text().replace("/usr/local/bin/linda", launcher))
    commands = {"ubuntu-install": "ubuntu", "arch-install": "archlinux", "aur-install": "archlinux",
                "apt": "debian", "apt-get": "debian", "apt-cache": "debian", "apt-mark": "debian"}
    tools = "claude codex agy muse muse-cli musecli claudio rtk freebuff firecrawl-mcp brave-mcp brave-devtools brave-devtools-mcp minecraft-launcher pcloud tty-clock"
    commands.update(dict.fromkeys(tools.split(), "serrebios-tool"))
    for command, program in commands.items():
        path = f"/usr/local/bin/{command}"
        (root / path.lstrip("/")).symlink_to(program)
        files.append(path)
    files = ["%config(noreplace) " + path if path.startswith(("/etc/dconf/", "/etc/keyd/", "/etc/yum.repos.d/",
                                                              "/etc/sysctl.d/", "/etc/systemd/zram-generator.conf",
                                                              "/etc/firefox/"))
             else path for path in files]
    # The in-place system tweaks kiwi/config-hook.sh makes at image build, so a
    # dnf upgrade delivers them too and nobody needs a new image for them.
    scriptlets = """
%post
if [ -f /etc/speech-dispatcher/speechd.conf ]; then
    # A value the user chose stays.
    grep -Eq '^[[:space:]]*DefaultModule[[:space:]]' /etc/speech-dispatcher/speechd.conf || echo 'DefaultModule reloq' >>/etc/speech-dispatcher/speechd.conf || true
    grep -Eq '^[[:space:]]*DefaultRate[[:space:]]' /etc/speech-dispatcher/speechd.conf || echo 'DefaultRate 22' >>/etc/speech-dispatcher/speechd.conf || true
fi
if [ -f /etc/brltty.conf ] && ! grep -Eiq '^[[:space:]]*api-parameters[[:space:]]+([^#]*,)?[[:space:]]*auth[[:space:]]*=' /etc/brltty.conf; then
    echo 'api-parameters Auth=keyfile:/etc/brlapi.key+user:1000+user:lightdm+polkit' >>/etc/brltty.conf || true
fi
if [ -f /usr/share/selinux/packages/serrebios-brltty.cil ] && command -v semodule >/dev/null; then
    semodule -n -i /usr/share/selinux/packages/serrebios-brltty.cil /usr/share/selinux/packages/serrebios-updates.cil || true
fi
if [ -f /etc/nix/nix.conf ]; then
    # Linda is no longer built here, so what that needed can go. Once: someone may set these again.
    if [ ! -e /var/lib/serrebios/linda-package ]; then
        sed -i '/^keep-outputs = true$/d; /^keep-derivations = true$/d' /etc/nix/nix.conf &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/linda-package
    fi
fi
command -v dconf >/dev/null && dconf update || true
# The zram settings in this file apply now. Its size and algorithm change at the next start,
# and a file the user edited is kept, so this reads back what is really there.
[ -f /etc/sysctl.d/99-serrebios-zram.conf ] && sysctl -q -p /etc/sysctl.d/99-serrebios-zram.conf || true
%posttrans
if command -v systemctl >/dev/null; then
    systemctl daemon-reload >/dev/null 2>&1 || :
    systemctl try-restart dnf5-automatic.timer >/dev/null 2>&1 || :
    systemctl start --no-block serrebios-cpu-power.service >/dev/null 2>&1 || :
    # Each of these is turned on once, so that whoever turns it off keeps it off.
    if [ ! -e /var/lib/serrebios/greeter-speech ]; then
        systemctl enable serrebios-greeter-speech.service >/dev/null 2>&1 &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/greeter-speech
    fi
    systemctl disable serrebi-apps-update.timer >/dev/null 2>&1 || :
    systemctl disable source-app-update@sona-tools.timer source-app-update@postroom.timer source-app-update@sona-media-center.timer source-app-update@sona-mud.timer >/dev/null 2>&1 || :
    systemctl disable fauxdacious-update.timer openevv-update.timer source-app-update@fenrir.timer source-app-update@fastroute.timer source-app-update@whisper.timer >/dev/null 2>&1 || :
    rm -rf /var/cache/fauxdacious-src /var/cache/openevv-src >/dev/null 2>&1 || :
    if [ ! -e /var/lib/serrebios/dnf-desktop-v2 ]; then
        systemctl --global enable serrebios-distrobox-update.timer serrebios-linda-speech-sync.service serrebios-linda-speech-sync.path &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/dnf-desktop-v2
    fi
    if [ ! -e /var/lib/serrebios/firewall-cast ] && command -v firewall-offline-cmd >/dev/null; then
        firewall-offline-cmd --add-service=serrebios-cast >/dev/null 2>&1 &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/firewall-cast
        # The running firewall learns the service at its next start. Until then it gets the ports, without a reload.
        for port in $(firewall-offline-cmd --info-service=serrebios-cast 2>/dev/null | sed -n 's/^ *ports: //p'); do
            firewall-cmd --add-port="$port" >/dev/null 2>&1 || :
        done
    fi
    if [ ! -e /var/lib/serrebios/speechd-socket ]; then
        systemctl --global enable speech-dispatcher.socket &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/speechd-socket
    fi
    if [ ! -e /var/lib/serrebios/notification-history ]; then
        systemctl --global enable serrebios-notification-history.service &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/notification-history
    fi
    if [ ! -e /var/lib/serrebios/programs-update ]; then
        systemctl --global enable serrebios-programs-update.timer &&
        systemctl enable --now serrebios-programs-update.timer &&
        mkdir -p /var/lib/serrebios && touch /var/lib/serrebios/programs-update
    fi
fi
exit 0
"""
    package("serrebios-desktop", "1", "SerrebiOS desktop tools and cloud integration",
            "util-linux-core systemd-udev ntfs-3g python3 python3-gobject gtk3 python3-caja caja rclone fuse3 zenity mate-terminal python3-requests python3-rpm minisign getlinda-linda serrebi-rclone-gdrive serrebi-web-search serrebi-teamtalk serrebi-reloq-c serrebios-steam-access serrebios-umu-launcher serrebios-ocrdesktop serrebios-fenrir serrebios-fastroute serrebios-whisper serrebios-fauxdacious serrebios-openevv serrebios-headsetcontrol python3-numpy python3-pyudev plocate xinput libcanberra-gtk3 sound-theme-freedesktop ocean-sound-theme /usr/bin/ffmpeg pipewire-utils pulseaudio-utils intel-media-driver power-profiles-daemon microcode_ctl serrebi-caster >= 0.6.0 serrebi-scrcpy uxplay android-tools nodejs-npm uv curl tar\n"
            # Not Requires: an older system gets this voice's repository from this very update.
            "Recommends: rhvoice-voice-slt\n"
            # More sound packs for System Sounds.
            "Recommends: chase-sound-packs\n"
            # Not Requires: a day its check fails must not hold back the desktop.
            "Recommends: serrebios-gvfs-google",
            "\n".join(files), scriptlets)


def apps():
    def one(app):
        key = app["id"]
        updater["update"](app)
        path = Path("/opt") / key
        version = (path / ".release-tag").read_text().strip().removeprefix("v")
        assert os.access(path / app["exe"], os.X_OK)
        (root / "opt").mkdir(parents=True)
        shutil.copytree(path, root / "opt" / key, symlinks=True)
        if key in ("blinddl", "blindpilot"):  # the same libraries SerrebiOS strips in kiwi/config-hook.sh
            libraries = [p for p in (root / "opt" / key).rglob("*")
                         if p.is_file() and not p.is_symlink() and re.search(r"[.]so([.][0-9].*)?$", p.name)]
            subprocess.run(["strip", "--strip-unneeded", *libraries], check=True)
        files = [f"/opt/{key}", f"/usr/local/bin/{key}", f"/usr/local/share/applications/{key}.desktop"]
        for item in files[1:]:
            dest = root / item.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if Path(item).is_symlink():
                dest.symlink_to(os.path.relpath(Path(item).resolve(), Path(item).parent))
            else:
                shutil.copy2(item, dest)
        package("serrebi-" + key, version, app["comment"], GUI + LIBRARIES.get(key, ""), "\n".join(files))

    for app in updater["APPS"]:
        if not app.get("github") and app["id"] != "teamtalk":
            attempt(app["id"], one, app)


def webapps():
    import json
    import tarfile

    # AGNow's own download needs an account, so each version is also kept with our release.
    pin = json.loads(Path("agnow.json").read_text())
    version = pin["version"]
    archive = Path("/github") / f"agnow-linux-{version}.tar.gz"
    download(f"https://github.com/serrebidev/SerrebiOS-Repo-DNF/releases/download/{pin['release']}/{archive.name}",
             archive, pin["sha256"])
    dest = root / "opt/agnow"
    dest.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")
    link = root / "usr/bin/agnow"
    link.parent.mkdir(parents=True)
    link.symlink_to("../../opt/agnow/agnow")
    menu = root / "usr/share/applications/brynify-agnow.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("[Desktop Entry]\nType=Application\nName=AGNow\nComment=Play audio games that run on a server\n"
                    "Exec=/opt/agnow/agnow\nCategories=Game;\n")
    package("brynify-agnow", version, "AGNow - Play audio games that run on a server",
            GUI + " libcurl pipewire-libs pulseaudio-libs speech-dispatcher speech-dispatcher-libs",
            f"/opt/agnow\n/usr/bin/agnow\n/usr/share/applications/{menu.name}")


def mewpark():
    import tarfile

    # Its download needs an account too, so each version is also kept with our release.
    pin = json.loads(Path("mewpark.json").read_text())
    version = pin["version"]
    archive = Path("/github") / f"mewpark-linux-{version}.tar.gz"
    download(f"https://github.com/serrebidev/SerrebiOS-Repo-DNF/releases/download/{pin['release']}/{archive.name}",
             archive, pin["sha256"])
    dest = root / "opt/mewpark"
    dest.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(dest, filter="data")
    (dest / "Mewpark").chmod(0o755)
    link = root / "usr/bin/mewpark"
    link.parent.mkdir(parents=True)
    link.symlink_to("../../opt/mewpark/Mewpark")
    menu = root / "usr/share/applications/brynify-mewpark.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("[Desktop Entry]\nType=Application\nName=MewPark\nComment=Visit an amusement park and water park online, by ear\n"
                    "Exec=/opt/mewpark/Mewpark\nCategories=Game;\n")
    package("brynify-mewpark", version, "MewPark - Online amusement park and water park to play by ear",
            "glibc libstdc++ glibmm2.68 libcurl pipewire-libs pulseaudio-libs speech-dispatcher speech-dispatcher-libs",
            f"/opt/mewpark\n/usr/bin/mewpark\n/usr/share/applications/{menu.name}")


def teamtalk():
    import json

    # TeamTalk is not on GitHub: teamtalk.py keeps this pin current from BearWare's page.
    pin = json.loads(Path("teamtalk.json").read_text())
    archive = Path("/github") / f"teamtalk-v{pin['version']}-ubuntu26-x86_64.tgz"
    # BearWare refuses the builders' addresses, so the archive is kept
    # with our release, like AGNow's.
    download(f"https://github.com/serrebidev/SerrebiOS-Repo-DNF/releases/download/{pin['release']}/{archive.name}",
             archive, pin["sha256"])
    root.mkdir(parents=True, exist_ok=True)
    source = updater["unpack"](archive, root)
    dest = root / "opt/teamtalk"
    dest.parent.mkdir(parents=True)
    source.rename(dest)
    if (root / "unpacked").exists():
        (root / "unpacked").rmdir()
    for needed in ("client/teamtalk5", "client/libTeamTalk5.so", "License.txt"):
        if not (dest / needed).is_file():
            raise ValueError(needed)
    (dest / "client/teamtalk5").chmod(0o755)
    launcher = root / "usr/bin/teamtalk"
    launcher.parent.mkdir(parents=True)
    launcher.write_text('#!/bin/sh\nset -eu\nsettings=${XDG_CONFIG_HOME:-$HOME/.config}/TeamTalk\n'
                        'mkdir -p -m 700 "$settings"\ncd /opt/teamtalk/client\n'
                        'export LD_LIBRARY_PATH="$PWD${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
                        'exec ./teamtalk5 -cfg "$settings/TeamTalk5.ini" "$@"\n')
    launcher.chmod(0o755)
    menu = root / "usr/share/applications/serrebi-teamtalk.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("[Desktop Entry]\nType=Application\nName=TeamTalk 5\nComment=Join voice and video conferences\n"
                    "Exec=/usr/bin/teamtalk\nCategories=Network;Chat;\n")
    package("serrebi-teamtalk", pin["version"], "TeamTalk 5 - Join voice and video conferences",
            "qt6-qtbase-gui qt6-qtmultimedia qt6-qtspeech qt6-qtspeech-speechd libXScrnSaver speech-dispatcher openssl3-libs",
            f"/opt/teamtalk\n/usr/bin/teamtalk\n/usr/share/applications/{menu.name}")


def fedora_dotnet(folder, name):
    """Let a .NET program run on Fedora's .NET, and take out Microsoft's, which this repository does not carry."""
    config, deps = folder / f"{name}.runtimeconfig.json", folder / f"{name}.deps.json"
    settings = json.loads(config.read_text(encoding="utf-8-sig"))
    options = settings["runtimeOptions"]
    options["frameworks"] = [{"name": one["name"], "version": one["version"].split(".")[0] + ".0.0"} for one in options.pop("includedFrameworks")]
    options["rollForward"] = "Major"  # Sonarr is made for .NET 6, which Fedora no longer has
    config.write_text(json.dumps(settings, indent=2))
    parts = json.loads(deps.read_text(encoding="utf-8-sig"))
    packs = [name for name, library in parts["libraries"].items() if library["type"] == "runtimepack"]
    for target in parts["targets"].values():
        for pack in packs:
            files = target.pop(pack, {})
            for file in [*files.get("runtime", {}), *files.get("native", {})]:
                (folder / Path(file).name).unlink(missing_ok=True)
        for library in target.values():
            for pack in packs:
                library.get("dependencies", {}).pop(pack.split("/")[0], None)
    for pack in packs:
        del parts["libraries"][pack]
    deps.write_text(json.dumps(parts, indent=2))
    (folder / name).unlink()  # it starts only the .NET beside it
    left = [file for file in ("libcoreclr.so", "libhostfxr.so", "System.Private.CoreLib.dll") if (folder / file).exists()]
    if left or not packs:
        raise ValueError(f"Microsoft's .NET is still there: {left}")


def server(source, title, version, program, port, comment, options):
    """A .NET server with a web page. Its menu entry turns it on for this person and opens the page."""
    key = title.lower()
    dest = root / "opt" / key
    dest.mkdir(parents=True)
    source.rename(dest / "bin")
    shutil.rmtree(root / "unpacked", ignore_errors=True)
    fedora_dotnet(dest / "bin", program)
    # DNF updates it, not its own updater.
    for updater_file in (dest / "bin").glob("JackettUpdater*"):
        updater_file.unlink()
    shutil.rmtree(dest / "bin" / f"{program}.Update", ignore_errors=True)
    (dest / "package_info").write_text(f"PackageVersion={version}\nPackageAuthor=SerrebiOS\nReleaseVersion={version}\n"
                                       "UpdateMethod=External\nUpdateMethodMessage=SerrebiOS updates it.\n")
    start = root / "usr/libexec" / f"serrebios-{key}"
    start.parent.mkdir(parents=True)
    # Jackett lets other computers in without a password until told otherwise.
    private = ("[ -e \"${XDG_CONFIG_HOME:-$HOME/.config}/Jackett/ServerConfig.json\" ] || set -- --ListenPrivate \"$@\"\n" if title == "Jackett" else "")
    start.write_text(f"#!/bin/sh\nexport DOTNET_CLI_TELEMETRY_OPTOUT=1\n{private}exec /usr/bin/dotnet /opt/{key}/bin/{program}.dll {options} \"$@\"\n")
    start.chmod(0o755)
    unit = root / f"usr/lib/systemd/user/{key}.service"
    unit.parent.mkdir(parents=True)
    unit.write_text(f"[Unit]\nDescription={title}\n\n[Service]\nExecStart=/usr/libexec/serrebios-{key}\nRestart=on-failure\nRestartSec=30\n"
                    "TimeoutStopSec=30\n\n[Install]\nWantedBy=default.target\n")
    command = root / "usr/bin" / key
    command.parent.mkdir(parents=True)
    command.write_text(f"""#!/bin/sh
# Turn {title} on, now and at every login, and open its page. To turn it off: systemctl --user disable --now {key}
systemctl --user daemon-reload && systemctl --user enable --now {key} || exit 1
for _ in $(seq 60); do
	curl -s -o /dev/null http://127.0.0.1:{port}/ && exec xdg-open http://127.0.0.1:{port}/
	sleep 1
done
notify-send "{title} did not start" "Read its log with: journalctl --user -u {key}"
exit 1
""")
    command.chmod(0o755)
    menu = root / f"usr/share/applications/serrebios-{key}.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text(f"[Desktop Entry]\nType=Application\nName={title}\nComment={comment}\nExec=/usr/bin/{key}\nCategories=Network;\n")
    package(f"serrebios-{key}", version, f"{title} - {comment}", "aspnetcore-runtime-10.0 libicu sqlite-libs curl xdg-utils libnotify",
            f"/opt/{key}\n/usr/bin/{key}\n/usr/libexec/serrebios-{key}\n/usr/lib/systemd/user/{key}.service\n/usr/share/applications/{menu.name}")


def github():
    import json
    import tarfile

    programs = {
        "serrebi-search": ("web-search", "serrebi-search", "Search", "Accessible web search", "Network;"),
        "BlindBack": ("blindback", "blindback", "BlindBack", "Folder backup", "Utility;"),
        "whatSnap": ("whatsnap", "whatSnap", "whatSnap", "Accessible WhatsApp client", "Network;"),
        "Plexible": ("plexible", "Plexible", "Plexible", "Accessible Plex client", "AudioVideo;Player;"),
        "Caster": ("caster", "Caster", "Caster", "Cast media and screen content", "AudioVideo;"),
        "scrcpy": ("scrcpy", "scrcpy", "scrcpy", "Show and control an Android phone", "Utility;"),
        "InstallTheCli-s": ("installthecli", "InstallTheCli", "InstallTheCli", "Install AI command line tools", "Development;"),
        "tone-generator": ("tone-generator", "ToneGenerator", "Tone Generator", "Generate audio test tones", "AudioVideo;Audio;"),
        "BlindRSS": ("blindrss-classic", "BlindRSS", "BlindRSS Classic", "Python feed reader", "Network;News;"),
        "FastSM": ("fastsm", "FastSM", "FastSM", "Accessible Mastodon and Bluesky client", "Network;"),
        "FastChat": ("fastchat", "FastChat", "FastChat", "Accessible AI chat client", "Network;"),
        "FastEdit": ("fastedit", "fastedit", "FastEdit", "Accessible audio editor", "AudioVideo;Audio;"),
        "FastGH": ("fastgh", "FastGH", "FastGH", "Accessible GitHub client", "Development;RevisionControl;"),
        "FastPlay": ("fastplay", "FastPlay", "FastPlay", "Accessible audio player", "AudioVideo;Player;"),
        "paperback": ("paperback", "paperback", "Paperback", "Accessible ebook and document reader", "Office;Viewer;"),
        "scriptview": ("scriptview", "scriptview", "ScriptView", "Inspect Mac script formats", "Utility;"),
        "AccessiWeather": ("accessiweather", "AccessiWeather", "AccessiWeather", "Accessible weather app", "Utility;"),
        "saltwake": ("saltwake", "Saltwake", "Saltwake", "Audio-first watersports game", "Game;"),
        "Freight-Fate": ("freight-fate", "FreightFate", "Freight Fate", "Audio-first trucking simulation", "Game;"),
        "freight-fate-dispatch": ("freight-fate-dispatch", "FreightFateDispatch", "Freight Fate Dispatch", "Freight Fate dispatch companion", "Game;"),
        "waning": ("waning", "waning", "Waning", "Audio game", "Game;"),
        "wickets": ("wickets", "wickets", "Wickets", "Games you play by ear", "Game;"),
        "genericmud": ("genericmud", "genericMud", "genericMud", "Accessible MUD client that talks", "Game;"),
        "ficary": ("ficary", "ficary", "Ficary", "Fan fiction downloader, reader and audiobook maker", "Office;Viewer;"),
        "claude-web": ("claude-web", "claude-web", "Claude Web", "Use Claude Code in the web browser", "Development;"),
        "PlayPalace-clients": ("playpalace", "playpalace-electron", "PlayPalace", "Online games for screen reader users", "Game;"),
    }
    cli = {"codestats": "cs", "gitkeep": "gitkeep", "podfeed": "podfeed"}
    versions = {"FastSM": "0.5.0", "FastGH": "0.2.0",
                "FastChat": "1", "FastEdit": "1", "FastPlay": "1", "phonon-linux": "1",
                # These follow the build of every change, which has no number of its own.
                "paperback": "1.3.0", "codestats": "1.1.2", "whatSnap": "0.2.0"}
    prefixes = {"serrebidev": "serrebi", "masonasons": "mason", "OnjLouis": "onj", "trypsynth": "trypsynth",
                "orinks": "orinks", "orinks-games": "orinks", "getlinda": "getlinda",
                "blindgoofball": "serrebi", "aryanchoudharypro": "serrebi", "FabricMC": "serrebi", "hozosch": "serrebi",
                "Genymobile": "serrebi", "matalvernaz": "matalvernaz",
                "Sonarr": "serrebios", "Radarr": "serrebios", "Prowlarr": "serrebios", "Jackett": "serrebios"}
    # Servers with a web page: the name of the program, its port, what it does and the command that starts it.
    servers = {"Sonarr": ("Sonarr", 8989, "Finds and downloads TV series", "-nobrowser"),
               "Radarr": ("Radarr", 7878, "Finds and downloads films", "-nobrowser"),
               "Prowlarr": ("Prowlarr", 9696, "Manages search sites for Sonarr and Radarr", "-nobrowser"),
               "Jackett": ("jackett", 9117, "Lets Sonarr and Radarr search more torrent sites", "--NoUpdates")}

    def one(full, tag, filename, digest):
        base, _, variant = full.partition("@")
        owner, _, repo = base.rpartition("/")
        owner, repo = owner or "serrebidev", repo or base
        prefix = prefixes[owner]
        version = versions.get(repo, tag.removeprefix("v"))
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
            match = re.search(r"[0-9]+(?:\.[0-9]+)+", tag)
            if match:
                version = match.group(0)
        if repo == "FastGH":
            version = re.search(r"[0-9]+(?:\.[0-9]+)+", filename).group(0)
        if repo == "facebook-cli":  # tag v0.1.5-blindfb.131 -> RPM version 0.1.5.131
            version = ".".join(re.findall(r"[0-9]+", tag))
        if repo == "AccessiWeather":  # nightly tags carry only a date
            version = re.search(r"[0-9]{8}", tag).group(0)
        if repo == "Freight-Fate" and variant:  # alpha-20261229054753 and 2.0-tester-20261231 take turns, so only the time can rise
            version = re.search(r"[0-9]{8,14}", tag).group(0).ljust(14, "0")
        archive = Path("/github") / f"{owner}-{filename}"
        release_file(f"{owner}/{repo}", tag, filename, archive, digest.removeprefix("sha256:"))
        root.mkdir()
        if repo in ("fabric-api", "united-Minecraft"):
            # United Minecraft ships as one package holding Fabric API and both
            # loader jars of the mod, so each download is stashed under a fixed
            # name and the package is built by whichever pin is handled last.
            stash = Path("/tmp/united-minecraft-stash")
            stash.mkdir(exist_ok=True)
            if repo == "fabric-api":
                shutil.copyfile(archive, stash / "fabric-api.jar")
            elif variant == "neoforge":
                shutil.copyfile(archive, stash / "united-minecraft-neoforge.jar")
            else:
                shutil.copyfile(archive, stash / "united-minecraft-fabric.jar")
                (stash / "version").write_text(version)
                (stash / "minecraft").write_text(re.fullmatch(r".*[+]mc([0-9.]+)", tag).group(1))
            jars = ("fabric-api.jar", "united-minecraft-fabric.jar", "united-minecraft-neoforge.jar")
            if all((stash / name).exists() for name in jars):
                dest = root / "usr/share/serrebi-united-minecraft"
                dest.mkdir(parents=True)
                for name in jars:
                    shutil.copyfile(stash / name, dest / name)
                setup = root / "usr/local/bin/serrebi-united-minecraft-setup"
                setup.parent.mkdir(parents=True, exist_ok=True)
                setup.write_text(UNITED_SETUP.replace("@MINECRAFT@", (stash / "minecraft").read_text()))
                setup.chmod(0o755)
                package("serrebi-united-minecraft", (stash / "version").read_text().strip(),
                        "United Minecraft accessibility mod for Minecraft Java",
                        "java-25-openjdk speech-dispatcher",
                        "/usr/share/serrebi-united-minecraft\n/usr/local/bin/serrebi-united-minecraft-setup")
            else:
                shutil.rmtree(root)
        elif repo in cli:
            binary = root / "usr/bin" / cli[repo]
            binary.parent.mkdir(parents=True)
            shutil.copyfile(archive, binary)
            binary.chmod(0o755)
            package(f"{prefix}-{repo}", version, f"{cli[repo]} command line tool by {owner}",
                    # Fedora's clearsilver has another cs.
                    "glibc" + ("\nConflicts: clearsilver python3-cs" if repo == "codestats" else ""), f"/usr/bin/{cli[repo]}")
        elif repo in servers:
            server(updater["unpack"](archive, root), repo, version, *servers[repo])
        elif repo == "facebook-cli":
            with tarfile.open(archive) as tar:
                tar.extractall(root, filter="data")
            (root / "usr/bin").mkdir(parents=True)
            binary = root / "usr/bin/fb"
            shutil.move(str(root / "fb"), binary)
            binary.chmod(0o755)
            for extra in root.iterdir():
                if extra.name != "usr":
                    if extra.is_dir() and not extra.is_symlink():
                        shutil.rmtree(extra)
                    else:
                        extra.unlink()
            package("serrebi-facebook-cli", version, "Facebook and Messenger command line client",
                    "glibc", "/usr/bin/fb")
        elif repo == "phonon-linux":
            with tarfile.open(archive) as tar:
                tar.extractall(root, filter="data")
            src = root / "phonon-speechd-x86_64"
            module = root / "usr/lib64/speech-dispatcher-modules"
            module.mkdir(parents=True)
            shutil.move(str(src / "sd_phonon"), module / "sd_phonon")
            (module / "sd_phonon").chmod(0o755)
            libs = root / "usr/lib64/phonon"
            libs.mkdir(parents=True)
            for lib in (src / "lib").iterdir():
                shutil.move(str(lib), libs / lib.name)
            share = root / "usr/share"
            shutil.move(str(src / "share/phonon"), share / "phonon")
            conf = root / "etc/speech-dispatcher/modules"
            conf.mkdir(parents=True)
            shutil.move(str(src / "phonon.conf"), conf / "phonon.conf")
            shutil.rmtree(src)
            package("mason-phonon-linux", version, "Phonon speech module for Speech Dispatcher",
                    "speech-dispatcher glibc",
                    "/usr/lib64/speech-dispatcher-modules/sd_phonon\n/usr/lib64/phonon\n/usr/share/phonon\n/etc/speech-dispatcher/modules/phonon.conf")
        elif repo == "orca-remote":
            dest = root / "usr/share/serrebi-orca-remote"
            dest.mkdir(parents=True)
            shutil.copyfile(archive, dest / filename)
            package("serrebi-orca-remote", version, "Orca Remote extension for import in Orca",
                    "orca", "/usr/share/serrebi-orca-remote")
        elif repo == "Accessible-IPTV-Client":
            data = subprocess.check_output(["ar", "p", archive, "data.tar.zst"])
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                tar.extractall(root, filter="data")
            launcher = root / "usr/share/applications/accessible-iptv-client.desktop"
            launcher.write_text(launcher.read_text().replace("Name=Accessible IPTV Client", "Name=Accessible IPTV Client Classic"))
            package("serrebi-iptv-classic", version, "Accessible IPTV Client Classic",
                    "python3 python3-wxpython4 python3-vlc python3-cryptography python3-psutil python3-zeroconf python3-chromecast python3-chardet vlc /usr/bin/ffmpeg",
                    "/usr/bin/accessible-iptv-client\n/usr/lib/accessible-iptv-client\n/usr/share/applications/accessible-iptv-client.desktop\n/usr/share/doc/accessible-iptv-client\n/usr/share/man/man1/accessible-iptv-client.1*")
        elif repo == "Reloq-C":
            # One package from two assets of the same release: the Linux tar and
            # the Linda add-on, which the image links into /opt/reloq-c/reloqC.
            import zipfile
            stash = Path("/tmp/reloq-stash")
            stash.mkdir(parents=True, exist_ok=True)
            if variant == "addon":
                addon = stash / "reloqC"
                addon.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(archive) as archive_zip:
                    archive_zip.extractall(addon)
            else:
                source = updater["unpack"](archive, root)
                payload = stash / "payload"
                if payload.exists():
                    shutil.rmtree(payload)
                source.rename(payload)
                if (root / "unpacked").exists():
                    (root / "unpacked").rmdir()
                (stash / "version").write_text(version)
            if (stash / "payload/sd_reloq").exists() and (stash / "reloqC/manifest.ini").exists():
                dest = root / "opt/reloq-c"
                dest.parent.mkdir(parents=True)
                shutil.copytree(stash / "payload", dest)
                shutil.copytree(stash / "reloqC", dest / "reloqC")
                for needed in ("sd_reloq", "reloq.conf", "reloqC/manifest.ini",
                               "reloqC/synthDrivers/reloqC/libreloq_eci.so"):
                    if not (dest / needed).is_file():
                        raise ValueError(needed)
                module = root / "usr/lib64/speech-dispatcher-modules/sd_reloq"
                module.parent.mkdir(parents=True)
                module.symlink_to("../../../opt/reloq-c/sd_reloq")
                conf = root / "etc/speech-dispatcher/modules/reloq.conf"
                conf.parent.mkdir(parents=True)
                shutil.copyfile(dest / "reloq.conf", conf)
                package("serrebi-reloq-c", (stash / "version").read_text().strip(),
                        "ReLoq C speech synthesizer for Speech Dispatcher and Linda",
                        "speech-dispatcher glibc libstdc++",
                        "/opt/reloq-c\n/usr/lib64/speech-dispatcher-modules/sd_reloq\n/etc/speech-dispatcher/modules/reloq.conf")
            else:
                shutil.rmtree(root)
        else:
            key, exe, title, comment, category = programs[repo]
            if variant == "testing":
                if repo == "saltwake":
                    exe = "saltwake"
                key, title = key + "-testing", title + " (testing)"
            if filename.endswith(".zip"):
                import zipfile
                out = root / "unpacked"
                out.mkdir()
                with zipfile.ZipFile(archive) as archive_zip:
                    archive_zip.extractall(out)
                entries = list(out.iterdir())
                source = entries[0] if len(entries) == 1 and entries[0].is_dir() else out
            elif filename.endswith(".AppImage"):
                archive.chmod(0o755)
                subprocess.run([str(archive), "--appimage-extract"], cwd=root, stdout=subprocess.DEVNULL, check=True)
                source = root / "squashfs-root"
            else:
                source = updater["unpack"](archive, root)
            dest = root / "opt" / key
            dest.parent.mkdir(parents=True)
            source.rename(dest)
            if (root / "unpacked").exists():
                (root / "unpacked").rmdir()
            (dest / exe).chmod(0o755)
            if not os.access(dest / exe, os.X_OK):
                raise ValueError(exe)
            # Some of these programs are scripts, which readelf refuses.
            if b"libjpeg.so.8" in subprocess.run(["readelf", "-d", str(dest / exe)], capture_output=True).stdout:
                shutil.copyfile("/usr/local/lib/libjpeg.so.8", dest / "libjpeg.so.8")
                (dest / "libjpeg.so.8").chmod(0o755)
                subprocess.run(["patchelf", "--add-rpath", "$ORIGIN", str(dest / exe)], check=True)
            # With this file the orinks games save beside themselves, where users cannot write.
            (dest / "portable.txt").unlink(missing_ok=True)
            link = root / "usr/bin" / key
            link.parent.mkdir(parents=True)
            if key in LAUNCHERS:
                link.write_text(f'#!/bin/sh\nset -eu\n{LAUNCHERS[key]}exec /opt/{key}/{exe} "$@"\n')
                link.chmod(0o755)
            else:
                link.symlink_to(f"../../opt/{key}/{exe}")
            files = f"/opt/{key}\n/usr/bin/{key}"
            if key == "scrcpy":
                (dest / "adb").unlink()
            # Claude Web is a server: its window shows its address, and closing that window stops it.
            terminal = "Terminal=true\n" if key == "claude-web" else ""
            if key not in ("scriptview", "scrcpy"):  # one prints to the terminal, the other needs a phone's number
                menu = root / "usr/share/applications" / f"{prefix}-{key}.desktop"
                files += f"\n/usr/share/applications/{menu.name}"
                menu.parent.mkdir(parents=True)
                menu.write_text(f"[Desktop Entry]\nType=Application\nName={title}\nComment={comment}\nExec=/usr/bin/{key}\n{terminal}Categories={category}\n")
            package(f"{prefix}-" + key, version, f"{title} - {comment}", GUI + LIBRARIES.get(key, ""),
                    files,
                    # Upstream's whatSnap has a lower number than the fork's previews it replaced.
                    epoch=int(owner == "aryanchoudharypro"))

    for full, pin in json.loads(Path("github.json").read_text()).items():
        attempt(full, one, full, *pin)


def helpers():
    # Local scripts, not downloads: the access helper fetches the Hearthstone Access
    # patch from hearthstoneaccess.com when run, and the stage helper downloads
    # Blizzard's Battle.net setup from battle.net when run. No patch, game or
    # Blizzard files are ever packaged here.
    dest = root / "usr/local/bin/serrebi-hearthstone-access"
    dest.parent.mkdir(parents=True)
    shutil.copyfile("hearthstone-access.py", dest)
    dest.chmod(0o755)
    package("serrebi-hearthstone-access", "1", "Hearthstone Access patch helper",
            "python3 wine", "/usr/local/bin/serrebi-hearthstone-access")
    dest = root / "usr/local/bin/serrebi-hearthstone-stage"
    dest.parent.mkdir(parents=True)
    shutil.copyfile("hearthstone-stage.sh", dest)
    dest.chmod(0o755)
    package("serrebi-hearthstone-stage", "1", "Hearthstone Battle.net prefix staging helper",
            "wine winetricks curl", "/usr/local/bin/serrebi-hearthstone-stage")
    # Google Drive through Fedora's rclone. The client file holds the
    # SerrebiOS desktop OAuth client, which is meant to be distributed; no
    # user's token is ever packaged, each user authorizes their own Drive
    # when they run the setup command. The mount streams files on demand.
    dest = root / "usr/local/bin/serrebi-rclone-gdrive-setup"
    dest.parent.mkdir(parents=True)
    shutil.copyfile("rclone-gdrive-setup.sh", dest)
    dest.chmod(0o755)
    # The client file is not in git. It comes from the private path
    # SERREBI_RCLONE_CLIENT_CONF names, or from a copy kept beside the
    # checkout, and the package is never built without it.
    client_conf = Path(os.environ.get("SERREBI_RCLONE_CLIENT_CONF",
                                      "/root/serrebi-private/rclone-gdrive-client.conf"))
    if not client_conf.exists():
        client_conf = Path("rclone-gdrive-client.conf")
    if not client_conf.exists():
        raise FileNotFoundError(
            "No rclone client file: set SERREBI_RCLONE_CLIENT_CONF or place "
            "rclone-gdrive-client.conf beside the checkout.")
    share = root / "usr/share/serrebi-rclone-gdrive"
    share.mkdir(parents=True)
    shutil.copyfile(client_conf, share / "client.conf")
    unit = root / "usr/lib/systemd/user/serrebi-rclone-gdrive.service"
    unit.parent.mkdir(parents=True)
    shutil.copyfile("serrebi-rclone-gdrive.service", unit)
    # More Google accounts, and any account that Rclone Manager connects at login.
    shutil.copyfile("serrebi-rclone@.service", unit.with_name("serrebi-rclone@.service"))
    package("serrebi-rclone-gdrive", "1", "Google Drive through rclone, files on demand",
            "rclone fuse3",
            "/usr/local/bin/serrebi-rclone-gdrive-setup\n/usr/share/serrebi-rclone-gdrive\n"
            "/usr/lib/systemd/user/serrebi-rclone-gdrive.service\n/usr/lib/systemd/user/serrebi-rclone@.service")
    # Metapackage: no payload, its Requires are the package.
    root.mkdir(parents=True, exist_ok=True)
    package("serrebi-hearthstone-deps", "1", "Hearthstone dependencies",
            "wine winetricks lutris mesa-vulkan-drivers(x86-32) vulkan-loader(x86-32) "
            "mesa-dri-drivers(x86-32) mesa-libGL(x86-32) mesa-libEGL(x86-32) gnutls(x86-32) "
            "openldap(x86-32) libgpg-error(x86-32) sqlite(x86-32)", "")


def github_json(url):
    """GET a GitHub API JSON document, with the workflow token when present.

    build.py runs inside the Fedora container during the publish build,
    where the unauthenticated API limit on the shared runner address is
    quickly exhausted. Retry rate-limit replies with backoff.
    """
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code not in (403, 429) or attempt == 5:
                raise
            delay = error.headers.get("Retry-After")
            wait = float(delay) if delay and delay.isdigit() else min(120, 10 * 2 ** attempt)
            print(f"GitHub API {error.code} for {url}; retrying in {wait:.0f}s")
            time.sleep(wait)


def sona():
    import base64
    import json
    import tarfile
    import urllib.request
    import zipfile

    # The Sona programs by chasecichorz have few releases, so sona.py pins
    # commits. The first four are built the way SerrebiOS's source-app-update did,
    # into the same /opt layout. The others go where Sona's own packages put them, below /usr.
    def fetch(app, repo, sha):
        work = Path(f"/tmp/sona-{app}")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        git = ["git", "-C", str(work)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "remote", "add", "origin", repo if "://" in repo else f"https://github.com/{repo}.git"], check=True)
        subprocess.run([*git, "fetch", "-q", "--depth", "1", "origin", sha], check=True)
        subprocess.run([*git, "checkout", "-q", "FETCH_HEAD"], check=True)
        assert subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() == sha
        return work

    def wrapper(path, line):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\n{line} "$@"\n')
        path.chmod(0o755)

    def gtk3(path):
        # These programs ask for GTK 3 only. With GTK 4 installed too, Python would then load the newer GDK.
        text = path.read_text()
        path.write_text(re.sub(r'^( *)gi\.require_version\("Gtk", "3\.0"\)$',
                               r'\1gi.require_version("Gtk", "3.0")\n\1gi.require_version("Gdk", "3.0")',
                               text, flags=re.M))

    def put(source, target, mode=0o644):
        """Install a file, or a folder of Python code, for a program that asks for GTK 3 only."""
        target = root / target
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copyfile(source, target)
            target.chmod(mode)
        for path in [target] if target.is_file() else target.rglob("*.py"):
            if b'gi.require_version("Gtk", "3.0")' in path.read_bytes():
                gtk3(path)

    def command(name, text):
        path = root / "usr/bin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + text)
        path.chmod(0o755)

    def finish(app, version, summary, requires):
        """Package everything in root. The program's own folders belong to it, others are shared."""
        name = app.removeprefix("chase-")
        own = [f"/usr/share/{name}", f"/usr/share/licenses/{name}"]
        files = [f"/{path.relative_to(root)}" for path in sorted(root.rglob("*")) if path.is_symlink() or not path.is_dir()]
        files = [path for path in own if (root / path[1:]).is_dir()] + [
            path for path in files if not path.startswith(tuple(f"{folder}/" for folder in own))]
        package(app, version, f"{summary} by chasecichorz", requires, "\n".join(f'"{path}"' for path in files))

    # Each program requires what all of its features use. gobject-introspection has the xlib description GTK 3 loads,
    # and spd-say says nothing without speech-dispatcher itself.
    PYTHON = "python3 python3-gobject gtk3 gobject-introspection"
    SPEECH = "speech-dispatcher speech-dispatcher-utils"
    # Programs that only need their files put in place: what they are, what they need, and where each file goes.
    PLAIN = {
        "alt-f4-closer": ("Alt+F4 Closer - Lets Alt+F4 close the window in front", f"{PYTHON} {SPEECH} python3-xlib", {
            "alt-f4-closer.py": "usr/bin/alt-f4-closer", "alt-f4-closer.desktop": "usr/share/applications/alt-f4-closer.desktop"}),
        "audiovault-desktop": ("AudioVault Desktop - Accessible AudioVault catalog", f"{PYTHON} python3-beautifulsoup4", {
            "app.py": "usr/share/audiovault-desktop/app.py", "catalog.py": "usr/share/audiovault-desktop/catalog.py",
            "audiovault-desktop.desktop": "usr/share/applications/audiovault-desktop.desktop"}),
        "codex-access": ("Codex Access - Speech and an accessible window for OpenAI Codex",
                         f"{PYTHON} {SPEECH} python3-websockets", {
            **{f"{name}.py": f"usr/share/codex-access/{name}.py" for name in ("access", "dialogs", "overlay")},
            "skills/sona-codex-access/SKILL.md": "etc/codex/skills/sona-codex-access/SKILL.md"}),
        "sona-chat": ("Sona Chat - Accessible Mumble voice chat", f"{PYTHON} {SPEECH} chase-sona-chat-engine openssl xdg-utils", {
            "sona-barnard": "usr/bin/sona-barnard", "sona-barnard.desktop": "usr/share/applications/sona-barnard.desktop"}),
        "sona-jukebox": ("Sona Jukebox - A shared listening room for the computers at home",
                         f"{PYTHON} {SPEECH} python3-mutagen mpv", {
            "sona-jukebox": "usr/bin/sona-jukebox", "sona-jukebox.desktop": "usr/share/applications/sona-jukebox.desktop"}),
        "sona-magnifier": ("Sona Magnifier - Screen magnifier with color filters and reading aloud",
                           f"{PYTHON} {SPEECH} python3-cairo python3-xlib python3-numpy python3-speechd at-spi2-core", {
            "sona_magnifier": "usr/share/sona-magnifier/sona_magnifier",
            "data/sona-magnifier.desktop": "usr/share/applications/sona-magnifier.desktop"}),
        "sona-sonobus": ("SonoBus window - Play music and talk together with little delay",
                         f"{PYTHON} {SPEECH} chase-sonobus xdg-utils", {
            "sona-sonobus": "usr/bin/sona-sonobus", "sona-sonobus.desktop": "usr/share/applications/sona-sonobus.desktop"}),
        "sona-telegram": ("Sona Telegram - Accessible Telegram client",
                          # Its calls need the bad plugins and libnice's.
                          f"{PYTHON} {SPEECH} adwaita-icon-theme gstreamer1-plugins-base gstreamer1-plugins-good "
                          "gstreamer1-plugins-bad-free libnice-gstreamer1 gstreamer1-plugin-libav hicolor-icon-theme shared-mime-info "
                          "libcanberra-gtk3 sound-theme-freedesktop xdg-user-dirs xdg-utils\nRequires: tdlib >= 1.8.70", {
            "sona_telegram": "usr/share/sona-telegram/sona_telegram", "packaging/sona-telegram": "usr/bin/sona-telegram",
            "data/sona-telegram.desktop": "usr/share/applications/sona-telegram.desktop",
            "data/sona-telegram-autostart.desktop": "etc/xdg/autostart/sona-telegram.desktop",
            "data/sona-telegram.svg": "usr/share/icons/hicolor/scalable/apps/sona-telegram.svg",
            "data/org.sona.Telegram.metainfo.xml": "usr/share/metainfo/org.sona.Telegram.metainfo.xml"}),
        "sona-virtual-machines": ("Sona Virtual Machines - QEMU and KVM virtual machines by keyboard and screen reader",
                                  f"{PYTHON} python3-libvirt libvirt-client libvirt-daemon-driver-qemu libvirt-daemon-driver-storage-core "
                                  "libvirt-daemon-driver-network libvirt-daemon-driver-nodedev libvirt-daemon-driver-secret "
                                  "qemu-kvm qemu-system-aarch64 qemu-system-arm qemu-system-ppc qemu-system-riscv qemu-system-s390x "
                                  "qemu-img edk2-ovmf edk2-aarch64 edk2-riscv64 swtpm swtpm-tools virtiofsd passt xorriso hwdata spice-gtk3 gtk-vnc2 vte291 "
                                  "gstreamer1-plugins-base gstreamer1-plugins-good", {
            "sonavm": "usr/share/sona-virtual-machines/sonavm",
            "sona-virtual-machines.desktop": "usr/share/applications/sona-virtual-machines.desktop"}),
        "talking-maps": ("Talking Maps - Maps, weather, places nearby and directions",
                         f"{PYTHON} {SPEECH} python3-cairo tzdata", {
            "talking-maps": "usr/bin/talking-maps",
            "talking-maps.desktop": "usr/share/applications/io.github.jhdrummer3.TalkingMaps.desktop"}),
        "virtual-cables": ("Virtual Cables - Virtual audio cables for PipeWire",
                           f"{PYTHON} {SPEECH} pipewire-utils pulseaudio-utils pavucontrol /usr/bin/ffmpeg", {
            "virtual-cables": "usr/bin/virtual-cables", "virtual-cables.desktop": "usr/share/applications/virtual-cables.desktop",
            **{f"virtual-cable{kind}@.service": f"usr/lib/systemd/user/virtual-cable{kind}@.service"
               for kind in ("", "-feed", "-listen", "-stream")}}),
    }
    # What starts the programs whose code is a folder.
    START = {
        "audiovault-desktop": 'exec /usr/bin/python3 -B /usr/share/audiovault-desktop/app.py "$@"\n',
        "codex-access": """SONA_CODEX_BIN=${SONA_CODEX_BIN:-$(command -v codex)} || {
    echo "Codex is not installed. On SerrebiOS, run: codex" >&2
    exit 1
}
export SONA_CODEX_BIN
exec /usr/bin/python3 -B /usr/share/codex-access/access.py "$@"
""",
        "sona-magnifier": 'PYTHONPATH=/usr/share/sona-magnifier exec /usr/bin/python3 -B '
                          '-c "import sys; from sona_magnifier.launch import main; sys.exit(main())" "$@"\n',
        "sona-virtual-machines": 'PYTHONPATH=/usr/share/sona-virtual-machines exec /usr/bin/python3 -B '
                                 '-c "import sys; from sonavm.app import main; sys.exit(main())" "$@"\n',
    }

    def terminal_entry(app, name, comment, categories):
        path = root / f"usr/share/applications/{app}.desktop"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[Desktop Entry]\nType=Application\nName={name}\nComment={comment}\nExec={app}\n"
                        f"Icon=utilities-terminal\nTerminal=true\nCategories={categories}\n")

    def plain(app, work, version):
        summary, requires, files = PLAIN[app]
        for source, target in files.items():
            put(work / source, target, 0o755 if target.startswith("usr/bin/") else 0o644)
        if app in START:
            command(app, START[app])
        if app == "codex-access":
            terminal_entry(app, "Codex Access", "OpenAI Codex with speech and an accessible window", "Development;")
        elif app == "alt-f4-closer":  # its first two lines ask Nix for Python
            path = root / "usr/bin/alt-f4-closer"
            path.write_text("#!/usr/bin/python3\n" + re.sub(r"\A(#!.*\n)+", "", path.read_text()))
        elif app == "sona-chat":
            (root / "usr/bin/sona-chat").symlink_to("sona-barnard")
        elif app == "sona-jukebox":
            # The sounds are worked out once here, not on each computer.
            sounds = root / "usr/share/sona-jukebox/sounds"
            subprocess.run([sys.executable, "sona-jukebox", "--make-sounds", str(sounds)], cwd=work, check=True)
            put(work / "sona-jukebox", "usr/share/sona-jukebox/sona-jukebox", 0o755)
            command("sona-jukebox", "SONA_JUKEBOX_SOUNDS=/usr/share/sona-jukebox/sounds exec /usr/share/sona-jukebox/sona-jukebox \"$@\"\n")
        return summary, requires

    def sona_chat_engine(work, version):
        subprocess.run(["go", "build", "-trimpath", "-mod=readonly", "-buildvcs=false", "-o", str(root / "usr/bin/sona-chat-engine"),
                        "./cmd/sona-chat-engine"], cwd=work, check=True)
        return "Sona Chat engine - The Mumble client under Sona Chat's window", "glibc openal-soft opus opusfile rnnoise /usr/bin/ffmpeg"

    def station(work, version):
        # Fedora has another program named station.
        subprocess.run(["go", "build", "-trimpath", "-mod=readonly", "-buildvcs=false", "-o", str(root / "usr/bin/sona-station"), "."],
                       cwd=work, check=True)
        put(work / "README.txt", "usr/share/station/README.txt")
        terminal_entry("sona-station", "Station", "Radio broadcasting, made for screen readers", "AudioVideo;Audio;")
        return "Station - Radio broadcasting from the terminal", f"{SPEECH} glibc /usr/bin/ffmpeg pulseaudio-utils"

    def sonobus(work, version):
        subprocess.run(["cmake", "-G", "Ninja", "-B", "build", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_CXX_STANDARD=17",
                        "-DCMAKE_CXX_FLAGS=-ffat-lto-objects"], cwd=work, check=True)
        subprocess.run(["cmake", "--build", "build", "--target", "SonoBus_Standalone", "aooserver"], cwd=work, check=True)
        put(work / "build/SonoBus_artefacts/Release/Standalone/sonobus", "usr/bin/sonobus", 0o755)
        put(work / "build/aooserver", "usr/bin/sonobus-aooserver", 0o755)
        subprocess.run(["strip", str(root / "usr/bin/sonobus"), str(root / "usr/bin/sonobus-aooserver")], check=True)
        put(work / "doc/control-socket.md", "usr/share/sonobus/control-socket.md")
        return ("SonoBus with a control socket - Music and talk over the internet with little delay",
                "glibc libstdc++ alsa-lib freetype libcurl opus libX11 libXext libXinerama libXrandr libXcursor libglvnd-glx "
                "pipewire-jack-audio-connection-kit-libs")

    def fun_with_language(work, version):
        # The pronouncing dictionary is pinned where the program's own recipe pins it.
        url = re.search(r'https://raw[.]githubusercontent[.]com/cmusphinx/cmudict/[0-9a-f]{40}/cmudict[.]dict',
                        (work / "package.nix").read_text())[0]
        urllib.request.urlretrieve(url, work / "cmudict.dict")
        wordnet = next(Path("/usr/share").glob("wordnet*/dict/data.noun"), None) or next(Path("/usr/share").glob("wordnet*/data.noun"))
        subprocess.run([sys.executable, "-m", "fun_with_language.build_index", "--wordnet", str(wordnet.parent), "--cmudict", "cmudict.dict",
                        "--hunspell", "/usr/share/hunspell/en_US.dic", "--out", "fun_with_language/words.sqlite"], cwd=work, check=True)
        subprocess.run([sys.executable, "-m", "fun_with_language.sounds", "fun_with_language/sounds"], cwd=work, check=True)
        put(work / "fun_with_language", "usr/share/fun-with-language/fun_with_language")
        put(work / "data/fun-with-language.desktop", "usr/share/applications/fun-with-language.desktop")
        put(work / "data/fun-with-language.svg", "usr/share/icons/hicolor/scalable/apps/fun-with-language.svg")
        put(work / "DATA-LICENSES.txt", "usr/share/licenses/fun-with-language/DATA-LICENSES.txt")
        command("fun-with-language", 'PYTHONPATH=/usr/share/fun-with-language exec /usr/bin/python3 -B -m fun_with_language "$@"\n')
        return ("Fun with Language - Talking dictionary, thesaurus and word games",
                f"{PYTHON} {SPEECH} python3-cairo python3-enchant python3-pyphen python3-speechd hunspell-en-US pipewire-utils hicolor-icon-theme")

    def space_battles(work, version):
        subprocess.run(["bash", "tools/get-steam-audio.sh"], cwd=work, check=True)
        godot = ["godot", "--headless", "--path", "game", "--import"]
        # Steam Audio stops Godot at the end of the first import. The second one is clean.
        subprocess.run(godot, cwd=work)
        subprocess.run(godot, cwd=work, check=True)
        assert (work / "game/.godot/extension_list.cfg").exists()
        shutil.copytree(work / "game", root / "usr/share/space-battles/game")
        put(work / "sona/space-battles.desktop", "usr/share/applications/space-battles.desktop")
        for name in ("CREDITS.txt", "README.txt"):
            put(work / name, f"usr/share/space-battles/{name}")
        command("space-battles", 'exec godot --path /usr/share/space-battles/game "$@"\n')
        return "Space Battles - Audio space combat game", "godot libstdc++ speech-dispatcher"

    def sound_packs(work, version):
        # Not the April 1st one: it is no pack to choose, and only Sona's own desktop plays it.
        for pack in work.glob("sona-*"):
            shutil.copytree(pack, root / "usr/share/sounds" / pack.name)
        put(work / "README.txt", "usr/share/doc/sound-packs/README.txt")
        return "Sona sound packs - Five sets of desktop sounds", "sound-theme-freedesktop"

    def teamtalk_sdk():
        """Address and SHA-256 of BearWare's TeamTalk SDK, from Sona's own list."""
        pin = github_json("https://raw.githubusercontent.com/sona-linux/Sona/HEAD/program-versions.json")["teamtalk-sdk"]
        name = pin["file"].replace("@VERSION@", pin["version"])
        assert re.fullmatch(r"[0-9a-z.]+", pin["version"]) and re.fullmatch(r"[\w.]+", name)
        algorithm, _, digest = pin["hash"].partition("-")
        assert algorithm == "sha256"
        return pin["version"], f"https://bearware.dk/{pin['folder']}/v{pin['version']}/{name}", base64.b64decode(digest).hex()

    def teamtalk_bot(work, version):
        share = root / "usr/share/teamtalk-bot"
        for name in ("bot", "locale"):
            shutil.copytree(work / name, share / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("StreamerBot.py", "downloader.py", "mpv.py", "config_default.json", "project.env", "README.md"):
            put(work / name, f"usr/share/teamtalk-bot/{name}")
        # What Fedora does not have: Playwright drives Google Chrome for the video sites, pyshorteners shortens links.
        subprocess.run(["/usr/bin/python3", "-m", "pip", "install", "-q", "--no-deps", "--no-compile", "--no-cache-dir", "--target",
                        str(share / "vendor"), "playwright", "pyee", "pyshorteners"], check=True)
        sdk, address, digest = teamtalk_sdk()
        command("sona-teamtalk-bot", f"""# BearWare lets only licence owners pass its TeamTalk SDK on, so each account gets it from BearWare.
set -eu
sdk=${{XDG_DATA_HOME:-$HOME/.local/share}}/sona-teamtalk-bot/sdk-{sdk}
if [ ! -e "$sdk/TeamTalkPy/TeamTalk5.py" ]; then
    mkdir -p "${{sdk%/*}}"
    work=$(mktemp -d "$sdk.XXXXXX")
    trap 'rm -rf "$work"' EXIT
    trap 'exit 1' HUP INT TERM
    echo "Downloading BearWare's TeamTalk SDK, 40 megabytes, once."
    # Sona Media Center tells people what is wrong when it reads this file name.
    curl -fsSL --retry 2 --connect-timeout 20 -o "$work/sdk.7z" {address} &&
        echo "{digest}  $work/sdk.7z" | sha256sum -c --quiet && 7z x -y -bd -o"$work" "$work/sdk.7z" >/dev/null || {{
        echo "libTeamTalk5.so could not be downloaded from BearWare." >&2
        exit 1
    }}
    mkdir "$work/sdk"
    mv "$work"/tt5sdk_*/Library/TeamTalk_DLL/libTeamTalk5.so "$work"/tt5sdk_*/Library/TeamTalkPy "$work"/tt5sdk_*/License.txt "$work/sdk/"
    mv -T "$work/sdk" "$sdk"
    rm -rf "$work"
    trap - EXIT HUP INT TERM
fi
export SONA_TEAMTALK_BOT=1 SONA_LIBMPV=/usr/lib64/libmpv.so.2 PATH="$PATH:/opt/sona-media-center/lib"
export PYTHONPATH="/usr/share/teamtalk-bot/vendor:$sdk" LD_LIBRARY_PATH="$sdk${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"
exec /usr/bin/python3 -B /usr/share/teamtalk-bot/StreamerBot.py "$@"
""")
        # go-librespot, for Spotify, is in Sona Media Center.
        return ("Sona TeamTalk Bot - Plays music in a TeamTalk channel, from Sona Media Center",
                "python3 python3-babel python3-beautifulsoup4 python3-cryptography python3-patool python3-portalocker python3-pydantic "
                "python3-requests python3-httpx python3-h2 python3-websockets python3-greenlet yt-dlp mpv mpv-libs /usr/bin/ffmpeg "
                "pulseaudio-utils xorg-x11-server-Xvfb curl 7zip openssl3-libs alsa-lib pulseaudio-libs libstdc++ chase-sona-media-center\n"
                "Recommends: google-chrome-stable")

    def sona_studio(work, version):
        # Its recipe pins the engine, JUCE and the free VST2 header by commit.
        recipe = (work / "package.nix").read_text()
        source = {}
        for name in ("tracktion_engine", "JUCE", "FST"):
            found = re.search(rf'owner = "([\w-]+)";\s*repo = "{name}";\s*rev = "([0-9a-f]{{40}})"', recipe)
            host = "https://git.iem.at" if name == "FST" else "https://github.com"
            source[name] = fetch(f"studio-{name}", f"{host}/{found[1]}/{name}.git", found[2])
        subprocess.run(["git", "-C", str(source["tracktion_engine"]), "apply", str(work / "engine/tracktion-click.patch")], check=True)
        subprocess.run(["cmake", "-G", "Ninja", "-S", "engine", "-B", "build", "-DCMAKE_BUILD_TYPE=Release", "-DCLAP_DIR=/usr",
                        f"-DJUCE_DIR={source['JUCE']}", f"-DTRACKTION_DIR={source['tracktion_engine']}", f"-DFST_DIR={source['FST']}"],
                       cwd=work, check=True)
        subprocess.run(["cmake", "--build", "build", "--target", "sona-studio-engine"], cwd=work, check=True)
        engine = next(path for path in (work / "build").rglob("sona-studio-engine") if path.is_file())
        put(engine, "usr/bin/sona-studio-engine", 0o755)
        subprocess.run(["strip", str(root / "usr/bin/sona-studio-engine")], check=True)
        put(work / "sonastudio", "usr/share/sona-studio/sonastudio")
        subprocess.run([sys.executable, "-B", "-m", "sonastudio.drums", str(root / "usr/share/sona-studio/drums")], cwd=work, check=True)
        for name in ("guide.html", "sound-editor-guide.html", "README.md"):
            put(work / name, f"usr/share/doc/sona-studio/{name}")
        for name in ("sona-studio", "sona-sound-editor"):
            put(work / name, f"usr/share/sona-studio/{name}", 0o755)
            put(work / f"{name}.desktop", f"usr/share/applications/{name}.desktop")
            # Fedora keeps LV2 plugins in lib64, where the engine does not look.
            command(name, f"""export SONA_STUDIO_PLUGIN_PATH="${{SONA_STUDIO_PLUGIN_PATH:-/usr}}" SONA_STUDIO_DRUMS=/usr/share/sona-studio/drums
export LV2_PATH="${{LV2_PATH:-$HOME/.lv2:/usr/local/lib/lv2:/usr/lib/lv2:/usr/lib64/lv2}}"
exec /usr/bin/python3 -B /usr/share/sona-studio/{name} "$@"
""")
        for path in source.values():
            shutil.rmtree(path)
        return ("Sona Studio - Make music and edit sound by ear and with the keyboard",
                f"{PYTHON} {SPEECH} serrebios-surge-xt glibc libstdc++ libatomic alsa-lib freetype fontconfig libX11 libXext libXinerama libXrandr "
                "libXcursor pipewire-jack-audio-connection-kit-libs /usr/bin/ffmpeg pulseaudio-utils 7zip-standalone-all aubio "
                "xdg-user-dirs xdg-utils zynaddsubfx-lv2")

    def surge():
        # The synthesizer that plays Sona Studio's loops. Fedora does not package it.
        release_info = github_json("https://api.github.com/repos/surge-synthesizer/surge/releases/tags/Nightly")
        asset = max((a for a in release_info["assets"] if re.fullmatch(r"surge-xt-linux-x86_64-NIGHTLY-[0-9-]{10}-[0-9a-f]+\.tar\.gz", a["name"])),
                    key=lambda a: a["updated_at"])
        version = asset["name"].split("NIGHTLY-")[1][:10].replace("-", "")
        if unchanged("serrebios-surge-xt", asset["name"].rsplit("-", 1)[1], surge):
            # Its sounds were not built either, and stay published too.
            sounds = json.loads(Path("published.json").read_text())["serrebios-surge-xt-data"].split()[1]
            (output / "serrebios-surge-xt-data-key").write_text(sounds)
            return
        archive = Path("/tmp/surge-xt.tar.gz")
        urllib.request.urlretrieve(asset["browser_download_url"], archive)
        assert archive.stat().st_size == asset["size"]
        root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as tar:
            for member in tar:
                parts = Path(member.name).parts
                for wanted, target in (("Surge XT.vst3", "usr/lib/vst3"), ("surge-xt", "usr/share")):
                    if wanted in parts and not (wanted == "surge-xt" and "share" not in parts):
                        member.name = str(Path(target, *parts[parts.index(wanted):]))
                        tar.extract(member, root, filter="data")
        archive.unlink()
        for library in (root / "usr/lib/vst3").rglob("*.so"):
            subprocess.run(["strip", str(library)], check=True)
        assert (root / "usr/share/surge-xt/patches_factory").is_dir() and (root / "usr/lib/vst3/Surge XT.vst3").is_dir()
        # Its sounds are ten times as large as the plugin and seldom change, so they are a package of their own.
        whole, plugin = root.with_name("surge-whole"), "usr/lib/vst3/Surge XT.vst3"
        shutil.rmtree(whole, ignore_errors=True)
        root.rename(whole)
        (root / "usr/share").mkdir(parents=True)
        shutil.move(whole / "usr/share/surge-xt", root / "usr/share/surge-xt")
        # Its changelog names each nightly, and everyone would download all the sounds again for it.
        shutil.rmtree(root / "usr/share/surge-xt/doc", ignore_errors=True)
        package("serrebios-surge-xt-data", "1", "Surge XT sounds - Factory sounds of the synthesizer plugin", "filesystem", "/usr/share/surge-xt")
        (root / plugin).parent.mkdir(parents=True)
        shutil.move(whole / plugin, root / plugin)
        shutil.rmtree(whole)
        package("serrebios-surge-xt", version, "Surge XT - Synthesizer plugin with its factory sounds",
                "serrebios-surge-xt-data glibc libstdc++ alsa-lib freetype fontconfig libX11 libxcb xcb-util-cursor xcb-util-keysyms xcb-util libxkbcommon-x11 cairo pango",
                '"/usr/lib/vst3/Surge XT.vst3"')

    BUILT = {"sona-chat-engine": sona_chat_engine, "station": station, "sonobus": sonobus, "fun-with-language": fun_with_language,
             "space-battles": space_battles, "sona-studio": sona_studio, "sound-packs": sound_packs, "teamtalk-bot": teamtalk_bot}

    def one(app, repo, sha, version):
        name = f"chase-{app}"
        if app in PLAIN or app in BUILT:
            recipe = BUILT.get(app, plain)
            if unchanged(name, sha + repr(PLAIN.get(app)) + repr(START.get(app)) + (repr(teamtalk_sdk()) if app == "teamtalk-bot" else ""), recipe):
                return
            work = fetch(app, repo, sha)
            root.mkdir(parents=True, exist_ok=True)
            summary, requires = plain(app, work, version) if app in PLAIN else recipe(work, version)
            put(work / "LICENSE", f"usr/share/licenses/{app}/LICENSE")
            finish(name, version, summary, requires)
            shutil.rmtree(work)
            return
        work = fetch(app, repo, sha)
        if app == "sona-tools":
            dest = root / "opt/sona-tools"
            (dest / "lib").mkdir(parents=True)
            (dest / "lib/sona-sound").write_text(
                (work / "sona-tools/sona-sound").read_text().replace("/run/current-system/sw/share", "/usr/share"))
            shutil.copyfile(work / "dictate-worker.py", dest / "lib/dictate-worker.py")
            shutil.copyfile(work / "LICENSE", dest / "LICENSE")
            subprocess.run([sys.executable, "-m", "py_compile", *map(str, (dest / "lib").iterdir())], check=True)
            shutil.rmtree(dest / "lib/__pycache__")
            wrapper(root / "usr/local/bin/sona-sound", "exec /usr/bin/python3 /opt/sona-tools/lib/sona-sound")
            (dest / ".revision").write_text(sha + "\n")
            package("chase-sona-tools", version, "Sona sound tools and dictation worker by chasecichorz",
                    f"{PYTHON} {SPEECH} alsa-utils pipewire-utils pulseaudio-utils libnotify sound-theme-freedesktop", "/opt/sona-tools\n/usr/local/bin/sona-sound")
        elif app == "sona-media-center":
            gtk3(work / "sona-media-center")
            dest = root / "opt/sona-media-center"
            (dest / "lib").mkdir(parents=True)
            for name in ("sona-media-center", "sona-media-center-pandora-event"):
                shutil.copyfile(work / name, dest / "lib" / name)
                (dest / "lib" / name).chmod(0o755)
            # Spotify goes through go-librespot, which Fedora does not package.
            librespot = Path("/tmp/go-librespot.tar.gz")
            urllib.request.urlretrieve("https://github.com/devgianlu/go-librespot/releases/latest/download/"
                                       "go-librespot_linux_x86_64.tar.gz", librespot)
            with tarfile.open(librespot) as tar:
                tar.extractall(dest / "lib", members=[m for m in tar if m.name == "go-librespot"], filter="data")
            for name in ("LICENSE", "README.md"):
                shutil.copyfile(work / name, dest / name)
            menu = root / "usr/local/share/applications/sona-media-center.desktop"
            menu.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / "sona-media-center.desktop", menu)
            wrapper(root / "usr/local/bin/sona-media-center",
                    "PATH=$PATH:/opt/sona-media-center/lib exec /opt/sona-media-center/lib/sona-media-center")
            (dest / ".revision").write_text(sha + "\n")
            package("chase-sona-media-center", version,
                    "Sona Media Center - Radio, podcasts, music, audiobooks and CDs by chasecichorz",
                    f"{PYTHON} {SPEECH} mpv vlc vlc-plugins-extra pianobar cdparanoia yt-dlp python3-discid python3-mutagen python3-websockets "
                    # Apple Music plays in Firefox, and Spotify's own app on a hidden display.
                    "firefox xorg-x11-server-Xvfb xdotool /usr/bin/ffmpeg pipewire-utils pulseaudio-utils util-linux xdg-utils chase-teamtalk-bot",
                    "/opt/sona-media-center\n/usr/local/bin/sona-media-center\n/usr/local/share/applications/sona-media-center.desktop")
        elif app == "sona-mud":
            gtk3(work / "sona-mud")
            dest = root / "opt/sona-mud"
            (dest / "lib").mkdir(parents=True)
            (dest / "include").mkdir(parents=True)
            tag = github_json("https://api.github.com/repos/ValveSoftware/steam-audio/releases/latest")["tag_name"]
            archive = Path("/tmp/steam-audio.zip")
            urllib.request.urlretrieve(
                f"https://github.com/ValveSoftware/steam-audio/releases/download/{tag}/steamaudio_{tag.removeprefix('v')}.zip",
                archive)
            with zipfile.ZipFile(archive) as steam:
                for member in steam.namelist():
                    if member.endswith("lib/linux-x64/libphonon.so"):
                        (dest / "lib/libphonon.so").write_bytes(steam.read(member))
                    elif "/include/" in member and member.endswith(".h"):
                        (dest / "include" / Path(member).name).write_bytes(steam.read(member))
            (dest / "lib/steam-audio-version").write_text(tag + "\n")
            subprocess.run(["cc", "-O2", "-shared", "-fPIC", "-I", str(dest / "include"),
                            "-o", str(dest / "lib/libsonamudaudio.so"), "audio_engine.c",
                            "-L", str(dest / "lib"), "-Wl,-rpath,/opt/sona-mud/lib",
                            "-lphonon", "-lsndfile", "-lpulse-simple", "-lpulse", "-lpthread", "-lm"],
                           cwd=work, check=True)
            shutil.copytree(work / "sonamud", dest / "sonamud")
            for name in ("sona-mud", "LICENSE", "README.md"):
                shutil.copyfile(work / name, dest / name)
            menu = root / "usr/local/share/applications/sona-mud.desktop"
            menu.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / "sona-mud.desktop", menu)
            wrapper(root / "usr/local/bin/sona-mud", "exec /usr/bin/python3 /opt/sona-mud/sona-mud")
            (dest / ".revision").write_text(sha + "\n")
            package("chase-sona-mud", version, "Sona MUD - Accessible MUD and MOO client by chasecichorz",
                    f"{PYTHON} {SPEECH} python3-lupa libsndfile pulseaudio-libs innoextract xdg-utils",
                    "/opt/sona-mud\n/usr/local/bin/sona-mud\n/usr/local/share/applications/sona-mud.desktop")
        elif app == "postroom":
            root.mkdir(parents=True, exist_ok=True)
            subprocess.run(["sh", "packaging/stage.sh", str(root), "/usr"], cwd=work, check=True)
            package("chase-postroom", version, "Postroom - Accessible GTK email client by chasecichorz",
                    f"python3 python3-gobject gtk4 gobject-introspection {SPEECH} libsecret libglvnd-gles pipewire-utils",
                    "/usr/share/postroom\n/usr/bin/postroom\n/usr/share/applications/io.github.postroom.Postroom.desktop\n"
                    "/usr/share/doc/postroom\n/usr/share/licenses/postroom")
        shutil.rmtree(work)

    attempt("surge-xt", surge)
    for app, pin in json.loads(Path("sona.json").read_text()).items():
        attempt(app, one, app, *pin)


def sourceapps():
    import json

    # Fenrir, FastRoute, Whisper, Fauxdacious, OpenEVV, Vantage, umu, forza and OCRdesktop publish no usable
    # releases, neither does OSARA for Linux, HeadsetControl learns headsets between releases, and AntiMicroX's has bugs that our pull request fixes, so sourceapps.py pins commits and this builds them the way
    # SerrebiOS's source-app-update and fauxdacious-update did, into the
    # same /opt layouts. The image carries no compiler for them any more.
    def fetch(app, url, sha):
        work = Path(f"/tmp/sourceapps-{app}")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        git = ["git", "-C", str(work)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "remote", "add", "origin", url], check=True)
        subprocess.run([*git, "fetch", "-q", "--depth", "1", "origin", sha], check=True)
        subprocess.run([*git, "checkout", "-q", "FETCH_HEAD"], check=True)
        assert subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() == sha
        return work

    def wrapper(path, line):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\n{line} "$@"\n')
        path.chmod(0o755)

    pins = json.loads(Path("sourceapps.json").read_text())
    for one in (fenrir, fastroute, whisper, fauxdacious, openevv, vantage, umu, forza, ocrdesktop, antimicrox, osara, nvgram, portkeydrop, ttradiobot, headsetcontrol, fastsmrw, easymark, linda_keyd, prism,
                browser_games, describealaign, describarr, nextup, buskarr, audiobook_converter, claude_ha):
        attempt(one.__name__, one, fetch, wrapper, pins)
    attempt("steam", steam)
    attempt("civ5", civ5)
    attempt("sfv", sfv)
    attempt("shadow_rine", shadow_rine)
    attempt("mtg_arena", mtg_arena)
    attempt("game_access", game_access)
    attempt("media_servers", media_servers)


def fenrir(fetch, wrapper, pins):
    url, sha, version = pins["fenrir"]
    work = fetch("fenrir", url, sha)
    subprocess.run(["./build-fenrir.sh", "--", "-trimpath", "-mod=readonly"], cwd=work, check=True)
    dest = root / "opt/fenrir"
    dest.mkdir(parents=True)
    shutil.copy2(work / "fenrir", dest / "fenrir")
    (dest / "fenrir").chmod(0o755)
    shutil.copytree(work / "config", dest / "config")
    shutil.copy2(work / "LICENSE", dest / "LICENSE")
    subprocess.run([str(dest / "fenrir"), "--config", str(dest / "config/settings/settings.toml"),
                    "--check-config"], check=True)
    wrapper(root / "usr/local/bin/fenrir", "exec /opt/fenrir/fenrir")
    (dest / ".revision").write_text(sha + "\n")
    shutil.copy2(Path(__file__).parent / "fenrir-console.py", dest / "console.py")
    unit = root / "usr/lib/systemd/system/fenrir.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("""[Unit]
Description=Fenrir screen reader on text consoles
Documentation=https://git.stormux.org/storm/fenrir
After=systemd-user-sessions.service sound.target getty-pre.target
Before=getty.target
ConditionPathExists=/dev/tty0

[Service]
ExecStart=/usr/bin/python3 -B /opt/fenrir/console.py
RuntimeDirectory=fenrir
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
""")
    package("serrebios-fenrir", version, "Fenrir - Screen reader for the Linux console and terminals",
            "libevdev libvterm alsa-lib libX11 alsa-utils python3 speech-dispatcher speech-dispatcher-espeak-ng systemd",
            "/opt/fenrir\n/usr/local/bin/fenrir\n/usr/lib/systemd/system/fenrir.service", """
%posttrans
# Fedora's kmscon draws the text consoles itself, and no screen reader can read that. Only once: someone may turn this off.
if [ ! -e /var/lib/fenrir/console-is-set-up ]; then
    systemctl disable kmsconvt@.service >/dev/null 2>&1 || :
    systemctl enable getty@.service fenrir.service >/dev/null 2>&1 &&
    mkdir -p /var/lib/fenrir && touch /var/lib/fenrir/console-is-set-up || :
    [ ! -d /run/systemd/system ] || { systemctl daemon-reload; systemctl start --no-block fenrir.service; } || :
elif [ -d /run/systemd/system ]; then
    systemctl daemon-reload || :
    systemctl try-restart --no-block fenrir.service || :
fi
%preun
if [ $1 = 0 ]; then
    systemctl disable --now fenrir.service >/dev/null 2>&1 || :
    if [ -e /usr/lib/systemd/system/kmsconvt@.service ]; then
        systemctl disable getty@.service >/dev/null 2>&1 || :
        systemctl enable kmsconvt@.service >/dev/null 2>&1 || :
    fi
    rm -f /var/lib/fenrir/console-is-set-up
fi
""")
    shutil.rmtree(work)


def dated(version):
    """The environment that makes compilers write the version's date, not the time of this build, into programs."""
    date = datetime.datetime.strptime(version + "+0000", "%Y%m%d%z")
    return {**os.environ, "SOURCE_DATE_EPOCH": str(int(date.timestamp()))}


def fastroute(fetch, wrapper, pins):
    url, sha, version = pins["fastroute"]
    work = fetch("fastroute", url, sha)
    subprocess.run(["cmake", "-S", ".", "-B", "build", "-G", "Ninja",
                    "-DCMAKE_BUILD_TYPE=Release"], cwd=work, check=True)
    subprocess.run(["ninja", "-C", "build", "-j4", "FastRoute", "frplay"], cwd=work, check=True,
                   env=dated(version))
    dest = root / "opt/fastroute"
    dest.mkdir(parents=True)
    for name in ("FastRoute", "frplay"):
        shutil.copy2(work / "build" / name, dest / name)
        # The build ID is random, and would make every build look like an update.
        subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(dest / name)], check=True)
    shutil.copy2(work / "res/fastroute.png", dest / "fastroute.png")
    for doc in (work / "docs").glob("*.txt"):
        shutil.copy2(doc, dest / doc.name)
    shutil.copy2(work / "LICENSE", dest / "LICENSE")
    wrapper(root / "usr/local/bin/fastroute", "exec /opt/fastroute/FastRoute")
    wrapper(root / "usr/local/bin/frplay", "exec /opt/fastroute/frplay")
    (dest / ".revision").write_text(sha + "\n")
    package("serrebios-fastroute", version, "FastRoute - Route, process and record audio between applications and devices",
            "gtk3 pipewire-libs ffmpeg-libs libcurl libX11 pcre2-utf32 libSM libICE sdl2-compat libnotify",
            "/opt/fastroute\n/usr/local/bin/fastroute\n/usr/local/bin/frplay")
    shutil.rmtree(work)


def vantage(fetch, wrapper, pins):
    url, sha, version = pins["vantage"]
    work = fetch("vantage", url, sha)
    # Our fixes, each sent to github.com/kush4gra/Vantage as a pull request. Skip those it has merged.
    for patch in sorted((Path(__file__).parent / "vantage-patches").glob("*.patch")):
        if subprocess.run(["git", "apply", "--reverse", "--check", patch], cwd=work, stderr=subprocess.DEVNULL).returncode:
            subprocess.run(["git", "apply", patch], cwd=work, check=True)
    subprocess.run(["meson", "setup", "build", "--prefix=/usr"], cwd=work, check=True)
    subprocess.run(["meson", "install", "-C", "build"], cwd=work, check=True, env={**os.environ, "DESTDIR": str(root)})
    files = sorted("/" + str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())
    package("serrebios-vantage", version, "Lenovo Vantage - Battery, USB charging, fan and Fn key settings for Lenovo laptops",
            "python3 python3-gobject gobject-introspection gtk4 libadwaita libglvnd-gles polkit NetworkManager", "\n".join(files))
    shutil.rmtree(work)


def umu(fetch, wrapper, pins):
    url, sha, version = pins["umu"]
    work = fetch("umu", url, sha)
    site = Path(subprocess.check_output(["/usr/bin/python3", "-c", "import sysconfig; print(sysconfig.get_path('purelib', 'rpm_prefix'))"], text=True).strip())
    subprocess.run(["./configure.sh", "--prefix=/usr", "--use-system-pyzstd", "--use-system-urllib"], cwd=work, check=True)
    subprocess.run(["make", "all", "install", f"DESTDIR={root}", f"PYTHONDIR={site}"], cwd=work, check=True, env=dated(version))
    delta = next((root / str(site)[1:] / "umu").glob("umu_delta*.so"))
    # The build ID and the file times in the bytecode would make every build look like an update.
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(delta)], check=True)
    for cache in list(root.rglob("__pycache__")):
        shutil.rmtree(cache)
    subprocess.run(["/usr/bin/python3", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", "-s", str(root), "-p", "/", str(root)], check=True)
    # umu-run.sh starts games so that they speak through Linda.
    (root / "usr/libexec").mkdir(exist_ok=True)
    (root / "usr/bin/umu-run").rename(root / "usr/libexec/umu-run")
    (root / "usr/bin/umu-run").write_text((Path(__file__).parent / "umu-run.sh").read_text())
    (root / "usr/bin/umu-run").chmod(0o755)
    files = sorted("/" + str(path.relative_to(root)) for path in root.rglob("*") if not path.is_dir())
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    # Obsoletes: umu's own Fedora package has the same files, and some people have installed it by hand.
    package("serrebios-umu-launcher", version, "umu-launcher - Runs Windows games with Proton, without Steam",
            f"python(abi) = {python} python3-xlib python3-pyzstd python3-urllib3 python3-cbor2 python3-xxhash python3-truststore file findutils procps-ng\n"
            "Obsoletes: umu-launcher", "\n".join(files))
    shutil.rmtree(work)


def ocrdesktop(fetch, wrapper, pins):
    url, sha, version = pins["ocrdesktop"]
    work = fetch("ocrdesktop", url, sha)
    command = root / "usr/bin/ocrdesktop"
    command.parent.mkdir(parents=True)
    # Fedora's Python, so that one from pip or uv cannot take its place.
    command.write_text((work / "src/ocrdesktop/main.py").read_text().replace("#!/usr/bin/env python3", "#!/usr/bin/python3", 1))
    command.chmod(0o755)
    entry = root / "usr/share/applications/ocrdesktop.desktop"
    entry.parent.mkdir(parents=True)
    entry.write_text("""[Desktop Entry]
Type=Application
Name=OCRdesktop
Comment=Read the text in the picture of a window
Exec=ocrdesktop
Icon=scanner
Categories=Utility;Accessibility;
""")
    package("serrebios-ocrdesktop", version, "OCRdesktop - Reads the text in the picture of a window",
            "python3 python3-gobject python3-pyatspi python3-pillow python3-pytesseract tesseract tesseract-langpack-eng gtk3 libwnck3",
            "/usr/bin/ocrdesktop\n/usr/share/applications/ocrdesktop.desktop")
    shutil.rmtree(work)


def nvgram(fetch, wrapper, pins):
    url, sha, version = pins["nvgram"]
    work = fetch("nvgram", url, sha)
    dest = root / "opt/nvgram"
    # The newest releases of its Python parts. wxPython is Fedora's.
    subprocess.run(["/usr/bin/python3", "-m", "pip", "install", "-q", "--no-compile", "--no-cache-dir", "--target", str(dest), str(work)], check=True)
    shutil.rmtree(dest / "bin", ignore_errors=True)
    # Upstream's own builds bring these. Without them it asks people to register a program with Telegram first.
    manifest = (work / "packaging/flatpak/in.ashuchoudhury.nvgram.yml").read_text()
    api = {name: re.search(rf"--env={name}=(\w+)", manifest)[1] for name in ("NVGRAM_API_ID", "NVGRAM_API_HASH")}
    start = dest / "nvgram-start"
    start.write_text(f"""#!/usr/bin/python3
import os
import sys

for name, value in {api}.items():
    os.environ.setdefault(name, value)
from nvgram import main

sys.exit(main())
""")
    start.chmod(0o755)
    # The file times in the bytecode would make every build look like an update.
    subprocess.run(["/usr/bin/python3", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", "-s", str(root), "-p", "/", str(dest)], check=True)
    command = root / "usr/bin/nvgram"
    command.parent.mkdir(parents=True)
    command.symlink_to("/opt/nvgram/nvgram-start")
    app = "in.ashuchoudhury.nvgram"
    files = ["/opt/nvgram", "/usr/bin/nvgram"]
    for name, folder in ((f"{app}.desktop", "applications"), (f"{app}.svg", "icons/hicolor/scalable/apps")):
        target = root / "usr/share" / folder / name
        target.parent.mkdir(parents=True)
        shutil.copyfile(work / "packaging/flatpak" / name, target)
        files.append("/" + str(target.relative_to(root)))
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    package("ashu-nvgram", version, "NVGram - Accessible Telegram client by ashu-choudhury",
            f"python(abi) = {python} python3-wxpython4 python3-gobject gtk3 glib2 portaudio speexdsp gstreamer1 gstreamer1-plugins-base "
            "gstreamer1-plugins-good /usr/bin/ffmpeg xdg-utils hicolor-icon-theme", "\n".join(files))
    shutil.rmtree(work)


def cargo(work, version, program):
    """Build a Rust program with the versions that upstream has tested, and return it."""
    (work / "rust-toolchain.toml").unlink(missing_ok=True)  # It asks for rustup's Rust, and Fedora's is as new.
    subprocess.run(["cargo", "build", "-q", "--release", "--locked", "--bin", program], cwd=work, check=True, env=dated(version))
    built = work / "target/release" / program
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(built)], check=True)
    return built


def portkeydrop(fetch, wrapper, pins):
    url, sha, version = pins["portkeydrop"]
    work = fetch("portkeydrop", url, sha)
    command = root / "usr/bin/portkeydrop"
    command.parent.mkdir(parents=True)
    shutil.copy2(cargo(work, version, "portkeydrop"), command)
    icon = root / "usr/share/icons/hicolor/256x256/apps/portkeydrop.png"
    icon.parent.mkdir(parents=True)
    shutil.copyfile(work / "installer/appimage/portkeydrop.png", icon)
    menu = root / "usr/share/applications/portkeydrop.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text((work / "installer/appimage/portkeydrop.desktop").read_text().replace("Exec=PortkeyDrop", "Exec=portkeydrop"))
    package("nick-portkeydrop", version, "PortkeyDrop - Accessible SFTP, FTP and WebDAV file transfer by nick6489",
            "gtk3 glib2 glibmm2.68 alsa-lib dbus-libs openssl-libs libstdc++ libSM libjpeg-turbo libtiff libpng expat libxkbcommon libwayland-client "
            "speech-dispatcher-libs hicolor-icon-theme",
            "\n".join("/" + str(path.relative_to(root)) for path in (command, icon, menu)))
    shutil.rmtree(work)


def easymark(fetch, wrapper, pins):
    url, sha, version = pins["easymark"]
    work = fetch("easymark", url, sha)
    dest = root / "opt/easymark"
    dest.mkdir(parents=True)
    shutil.copy2(cargo(work, version, "easymark"), dest / "easymark")
    command = root / "usr/bin/easymark"
    command.parent.mkdir(parents=True)
    command.symlink_to("/opt/easymark/easymark")
    menu = root / "usr/share/applications/trypsynth-easymark.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("""[Desktop Entry]
Type=Application
Name=EasyMark
Comment=Lightweight Markdown rendering
Exec=/usr/bin/easymark
Categories=Utility;
""")
    package("trypsynth-easymark", version, "EasyMark - Lightweight Markdown rendering", "glibc libgcc zenity",
            "/opt/easymark\n/usr/bin/easymark\n/usr/share/applications/trypsynth-easymark.desktop")
    shutil.rmtree(work)


def linda_keyd(fetch, wrapper, pins):
    # From the same commit as Linda. The packages in her project's own release are from November 28.
    import json

    url, sha, version = json.loads(Path("linda.json").read_text())["linda"][:3]
    work = fetch("linda-keyd", url, sha)
    subprocess.run(["meson", "setup", "build", "--prefix=/usr", "--libdir=lib64", "--buildtype=release", "-Dprogram=false",
                    "-Dkeyd_only=true", "-Dkeyd_service=true"], cwd=work, check=True, env=dated(version))
    subprocess.run(["meson", "install", "-C", "build", "--destdir", str(root)], cwd=work, check=True, env=dated(version))
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(root / "usr/libexec/linda/linda-keyd")], check=True)
    package("getlinda-linda-keyd", f"2026.3.1.{version}", "Linda key capture helper for Wayland sessions",
            "glibc libevdev dbus-libs libstdc++ polkit systemd",
            "\n".join("/" + str(path.relative_to(root)) for path in sorted(root.rglob("*")) if path.is_file()))
    shutil.rmtree(work)


def ttradiobot(fetch, wrapper, pins):
    url, sha, version = pins["ttradiobot"]
    work = fetch("ttradiobot", url, sha)
    share = root / "usr/share/ttradiobot"
    share.mkdir(parents=True)
    program = root / "usr/libexec/ttradiobot"
    program.parent.mkdir(parents=True)
    shutil.copy2(cargo(work, version, "ttradiobot"), program)
    shutil.copyfile(work / "systemd/alsa.conf", share / "alsa.conf")
    example = (work / "config.example.toml").read_text()
    library = "/home/YOU/.local/lib/teamtalk/libTeamTalk5.so"
    assert library in example
    (share / "config.example.toml").write_text(example.replace(library, "/opt/teamtalk/client/libTeamTalk5.so"))
    command = root / "usr/bin/ttradiobot"
    command.parent.mkdir(parents=True)
    command.write_text("""#!/bin/sh
# Start the bot, or prepare its settings the first time.
config=${1:-$HOME/.config/ttradiobot/config.toml}
if [ ! -e "$config" ]; then
	mkdir -p -m 700 "$(dirname "$config")" "$HOME/.local/state/ttradiobot"
	(umask 077; sed "s#/home/YOU#$HOME#" /usr/share/ttradiobot/config.example.toml >"$config")
	echo "Write your TeamTalk server, account and channel in $config."
	echo "Then start the bot now and at every login with: systemctl --user enable --now ttradiobot"
	exit 1
fi
export ALSA_CONFIG_PATH=/usr/share/ttradiobot/alsa.conf
exec /usr/libexec/ttradiobot "$config"
""")
    command.chmod(0o755)
    unit = root / "usr/lib/systemd/user/ttradiobot.service"
    unit.parent.mkdir(parents=True)
    line = "ExecStart=%h/.local/bin/ttradiobot %h/.config/ttradiobot/config.toml"
    text = (work / "systemd/ttradiobot.service").read_text()
    assert line in text
    # Without settings it would only fail and start again.
    condition = "[Unit]\nConditionPathExists=%h/.config/ttradiobot/config.toml"
    unit.write_text(text.replace(line, "ExecStart=/usr/bin/ttradiobot").replace("[Unit]", condition, 1))
    package("nick-ttradiobot", version, "TTRadioBot - Plays internet radio in a TeamTalk channel, by nick6489",
            "glibc libgcc ca-certificates serrebi-teamtalk",
            "/usr/share/ttradiobot\n/usr/libexec/ttradiobot\n/usr/bin/ttradiobot\n/usr/lib/systemd/user/ttradiobot.service")
    shutil.rmtree(work)


def antimicrox(fetch, wrapper, pins):
    url, sha, version, *_ = pins["antimicrox"]
    work = fetch("antimicrox", url, sha)
    subprocess.run(["cmake", "-G", "Ninja", "-B", "build", "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_PREFIX=/usr"], cwd=work, check=True)
    subprocess.run(["cmake", "--build", "build"], cwd=work, check=True, env=dated(version))
    subprocess.run(["cmake", "--install", "build"], cwd=work, check=True, env={**os.environ, "DESTDIR": str(root)})
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(root / "usr/bin/antimicrox")], check=True)
    files = sorted("/" + str(path.relative_to(root)) for path in root.rglob("*") if not path.is_dir())
    qt = subprocess.check_output(["rpm", "-q", "--qf", "%{version}", "qt6-qtbase"], text=True).rsplit(".", 1)[0]  # 6.12, whose functions it uses
    # Obsoletes: Fedora's package has the same files.
    package("serrebios-antimicrox", version, "AntiMicroX - Plays keyboard games with a gamepad",
            f"qt6-qtbase-gui >= {qt} libSDL2-2.0.so.0()(64bit) libglvnd-glx libglvnd-opengl libX11 libXi libXtst hicolor-icon-theme\n"
            "Obsoletes: antimicrox", "\n".join(files))
    shutil.rmtree(work)


def headsetcontrol(fetch, wrapper, pins):
    url, sha, version = pins["headsetcontrol"]
    work = fetch("headsetcontrol", url, sha)
    subprocess.run(["cmake", "-G", "Ninja", "-B", "build", "-DCMAKE_BUILD_TYPE=Release"], cwd=work, check=True)
    subprocess.run(["cmake", "--build", "build", "--target", "headsetcontrol"], cwd=work, check=True, env=dated(version))
    command = root / "usr/bin/headsetcontrol"
    command.parent.mkdir(parents=True)
    shutil.copy2(next(path for path in (work / "build").rglob("headsetcontrol") if path.is_file()), command)
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(command)], check=True)
    # Lets the person at the computer reach the headsets without root.
    rules = root / "usr/lib/udev/rules.d/70-headsets.rules"
    rules.parent.mkdir(parents=True)
    text = subprocess.check_output([str(command), "-u"], text=True)
    assert 'TAG+="uaccess"' in text
    rules.write_text(text[text.index("ACTION"):])
    # Obsoletes: Fedora's package has the same files.
    package("serrebios-headsetcontrol", version, "HeadsetControl - Settings of gaming headsets",
            "hidapi glibc libstdc++\nObsoletes: headsetcontrol", "/usr/bin/headsetcontrol\n/usr/lib/udev/rules.d/70-headsets.rules")
    shutil.rmtree(work)


def fastsmrw(fetch, wrapper, pins):
    # Its rolling release can be older than its newest commit: after two quick merges, the first one's build won.
    url, sha, version = pins["fastsmrw"]
    work = fetch("fastsmrw", url, sha)
    subprocess.run(["bash", "linux/fetch-deps.sh"], cwd=work, check=True)
    subprocess.run(["bash", "linux/build.sh"], cwd=work, check=True, env=dated(version))
    dest = root / "opt/fastsmrw"
    shutil.copytree(work / "dist/linux", dest)
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", str(dest / "FastSMRW")], check=True)
    command = root / "usr/bin/fastsmrw"
    command.parent.mkdir(parents=True)
    command.symlink_to("/opt/fastsmrw/FastSMRW")
    menu = root / "usr/share/applications/mason-fastsmrw.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("""[Desktop Entry]
Type=Application
Name=FastSMRW
Comment=Accessible Mastodon and Bluesky client
Exec=/usr/bin/fastsmrw
Categories=Network;
""")
    package("mason-fastsmrw", version, "FastSMRW - Accessible Mastodon and Bluesky client",
            "gtk3 glibc libstdc++ libSM libcurl libXi openssl3-libs speech-dispatcher-libs",
            "/opt/fastsmrw\n/usr/bin/fastsmrw\n/usr/share/applications/mason-fastsmrw.desktop")
    shutil.rmtree(work)


def osara(fetch, wrapper, pins):
    url, sha, version, *_ = pins["osara"]
    work = fetch("osara", url, sha)
    subprocess.run(["./setup.sh", "--no-deps"], cwd=work, check=True)  # the libraries that OSARA has as submodules
    subprocess.run(["scons", f"version={version}-{sha[:8]}"], cwd=work / "osara", check=True, env=dated(version))
    share = root / "usr/share/osara"
    share.mkdir(parents=True)
    plugin = root / "usr/lib64/osara/reaper_osara.so"
    plugin.parent.mkdir(parents=True)
    subprocess.run(["strip", "-s", "-R", ".note.gnu.build-id", "-o", str(plugin), str(work / "osara/build/reaper_osara.so")], check=True)
    shutil.copyfile(work / "osara/config/linux/reaper-kb.ini", share / "reaper-kb.ini")
    shutil.copyfile(work / "osara/copying.txt", share / "copying.txt")
    shutil.copytree(work / "osara/locale", share / "locale", ignore=lambda _, names: [name for name in names if not name.endswith(".po")])
    # REAPER looks for extensions and keys only in the user's folder. systemd puts them there at every login. The keys go
    # there only as long as the user has none of their own.
    links = root / "usr/share/user-tmpfiles.d/osara.conf"
    links.parent.mkdir(parents=True)
    links.write_text("""d %h/.config 0700
d %h/.config/REAPER 0755
d %h/.config/REAPER/UserPlugins 0755
d %h/.config/REAPER/osara 0755
L %h/.config/REAPER/UserPlugins/reaper_osara.so - - - - /usr/lib64/osara/reaper_osara.so
L %h/.config/REAPER/osara/locale - - - - /usr/share/osara/locale
C %h/.config/REAPER/reaper-kb.ini 0644 - - - /usr/share/osara/reaper-kb.ini
""")
    package("serrebios-osara", version, "OSARA - Makes the audio editor REAPER speak through the screen reader",
            "at-spi2-atk atk glib2 speech-dispatcher-libs libstdc++ systemd",
            "/usr/lib64/osara\n/usr/share/osara\n/usr/share/user-tmpfiles.d/osara.conf")
    shutil.rmtree(work)


def browser_games(fetch, wrapper, pins):
    # Trimps and DodecaDragons as matalvernaz made them accessible. The other games open from his site, and Cookie
    # Clicker's mod has no license, so the command downloads it.
    share, versions = root / "usr/share/serrebios-browser-games", []
    share.mkdir(parents=True)
    for app in ("trimps", "dodecadragons"):
        url, sha, version = pins[app]
        versions.append(version)
        work = fetch(app, url, sha)
        assert (work / "index.html").is_file()
        shutil.copytree(work, share / app, ignore=shutil.ignore_patterns(".*"))
        shutil.rmtree(work)
    source = Path(__file__).parent / "browser-games.py"
    command = root / "usr/libexec/serrebios-browser-games"
    command.parent.mkdir(parents=True)
    command.write_text(source.read_text())
    command.chmod(0o755)
    files = ["/usr/libexec/serrebios-browser-games", "/usr/share/serrebios-browser-games"]
    for name, game in runpy.run_path(str(source))["GAMES"].items():
        link, entry = root / "usr/bin" / name, root / f"usr/share/applications/{name}.desktop"
        link.parent.mkdir(parents=True, exist_ok=True)
        entry.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to("../libexec/serrebios-browser-games")
        entry.write_text(f"[Desktop Entry]\nType=Application\nName={game['title']}\nComment={game['comment']}\nExec=/usr/bin/{name}\n"
                         "Icon=applications-games\nCategories=Game;\n")
        files += [f"/usr/bin/{name}", f"/usr/share/applications/{name}.desktop"]
    package("serrebios-browser-games", max(versions), "Accessible browser games - Cookie Clicker, Trimps, Festerwood and more in windows of their own",
            "python3 (google-chrome-stable or chromium or brave-browser)", "\n".join(files))


def python_app(work, name, *sources):
    """Copy an app's Python files to /usr/share/name and return that folder."""
    share = root / "usr/share" / name
    share.mkdir(parents=True)
    for source in sources:
        if (work / source).is_dir():
            shutil.copytree(work / source, share / source)
        else:
            shutil.copyfile(work / source, share / source)
    return share


def user_service(name, title):
    """A server that people turn on for themselves: systemctl --user enable --now name"""
    unit = root / f"usr/lib/systemd/user/{name}.service"
    unit.parent.mkdir(parents=True)
    unit.write_text(f"[Unit]\nDescription={title}\n\n[Service]\nExecStart=/usr/bin/{name}\nRestart=on-failure\nRestartSec=30\n\n"
                    "[Install]\nWantedBy=default.target\n")
    return f"/usr/share/{name}\n/usr/bin/{name}\n/usr/lib/systemd/user/{name}.service"


def describealaign(fetch, wrapper, pins):
    # The release for Linux carries Ubuntu's old GLib, with which its window does not open on Fedora.
    url, sha, version = pins["describealaign"]
    work = fetch("describealaign", url, sha)
    share = python_app(work, "describealaign", "describealaign.py", "version", "LICENSE")
    program = share / "describealaign.py"
    text = program.read_text()
    fetched = "static_ffmpeg.run._get_or_fetch_platform_executables_else_raise_no_lock()"
    for old, new in (("import static_ffmpeg\n", ""), (fetched + "[0]", "'/usr/bin/ffmpeg'"), (fetched + "[1]", "'/usr/bin/ffprobe'"),
                     ("def is_ffmpeg_installed():\n", "def is_ffmpeg_installed():\n  return True\n")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    program.write_text(text)
    subprocess.run(["python3", "-m", "pip", "install", "-q", "--no-compile", "--target", str(share), "ffmpeg-python", "future"], check=True)
    shutil.rmtree(share / "bin", ignore_errors=True)
    number = (work / "version").read_text().strip()
    info = share / f"describealaign-{number}.dist-info"  # describarr asks for the version
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: describealaign\nVersion: {number}\n")
    wrapper(root / "usr/bin/describealaign", "exec /usr/bin/python3 /usr/share/describealaign/describealaign.py")
    menu = root / "usr/share/applications/matalvernaz-describealaign.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("[Desktop Entry]\nType=Application\nName=describealaign\nComment=Put an audio description into a video\n"
                    "Exec=/usr/bin/describealaign\nCategories=AudioVideo;\n")
    package("matalvernaz-describealaign", f"{number}.{version}", "describealaign - Puts an audio description into a video",
            "python3 python3-wxpython4 python3-numpy python3-scipy python3-matplotlib python3-platformdirs python3-natsort "
            "python3-sortedcontainers /usr/bin/ffmpeg /usr/bin/ffprobe",
            f"/usr/share/describealaign\n/usr/bin/describealaign\n/usr/share/applications/{menu.name}")
    shutil.rmtree(work)


def describarr(fetch, wrapper, pins):
    url, sha, version = pins["describarr"]
    work = fetch("describarr", url, sha)
    python_app(work, "describarr", "describarr", ".env.example", "README.md")
    command = root / "usr/bin/describarr"
    command.parent.mkdir(parents=True)
    command.write_text("""#!/bin/sh
export PYTHONPATH=/usr/share/describarr:/usr/share/describealaign
[ $# != 0 ] || set -- serve
exec /usr/bin/python3 -m describarr "$@"
""")
    command.chmod(0o755)
    package("matalvernaz-describarr", version, "describarr - Adds audio descriptions to what Sonarr and Radarr download",
            "python3 matalvernaz-describealaign python3-requests python3-beautifulsoup4 python3-dotenv mkvtoolnix",
            user_service("describarr", "describarr, adds audio descriptions to what Sonarr and Radarr download"))
    shutil.rmtree(work)


def nextup(fetch, wrapper, pins):
    url, sha, version = pins["nextup"]
    work = fetch("nextup", url, sha)
    python_app(work, "nextup", "app", ".env.example", "README.md", "LICENSE")
    command = root / "usr/bin/nextup"
    command.parent.mkdir(parents=True)
    command.write_text("""#!/bin/sh
# Nextup's web page on port 8099. Settings from its .env.example can go into ~/.config/nextup.env.
data=${XDG_DATA_HOME:-$HOME/.local/share}/nextup config=${XDG_CONFIG_HOME:-$HOME/.config}/nextup.env
mkdir -p "$data"
export DB_PATH="$data/nextup.db" JELLYFIN_URL=http://127.0.0.1:8096
set -a
[ ! -e "$config" ] || . "$config"
cd /usr/share/nextup
exec /usr/bin/python3 -m uvicorn app.main:app --host "${NEXTUP_HOST:-127.0.0.1}" --port "${NEXTUP_PORT:-8099}"
""")
    command.chmod(0o755)
    package("matalvernaz-nextup", version, "Nextup - Ask a Jellyfin server for films, series and music",
            "python3 python3-fastapi python3-uvicorn python3-httpx python3-jinja2 python3-python-multipart",
            user_service("nextup", "Nextup, asks a Jellyfin server for films, series and music"))
    shutil.rmtree(work)


def buskarr(fetch, wrapper, pins):
    url, sha, version = pins["buskarr"]
    work = fetch("buskarr", url, sha)
    share = python_app(work, "buskarr", "buskarr", "compose.example.yaml", "README.md", "LICENSE")
    # Fedora has Node.js but not Deno, and yt-dlp takes either.
    providers = share / "buskarr/providers.py"
    text, deno = providers.read_text(), 'JS_RUNTIME = os.environ.get("YTDLP_JS_RUNTIME") or "deno:" + os.environ.get("DENO_PATH", "/usr/local/bin/deno")'
    assert text.count(deno) == 1
    providers.write_text(text.replace(deno, 'JS_RUNTIME = "node:/usr/bin/node"'))
    command = root / "usr/bin/buskarr"
    command.parent.mkdir(parents=True)
    command.write_text("""#!/bin/sh
# buskarr's web page on port 8000 and its downloads. Settings from compose.example.yaml can go into ~/.config/buskarr.env.
data=${XDG_DATA_HOME:-$HOME/.local/share}/buskarr config=${XDG_CONFIG_HOME:-$HOME/.config}/buskarr.env
mkdir -p "$data/staging"
set -a
LIBRARY_DIR=$(xdg-user-dir MUSIC) DOWNLOAD_DIRS=$(xdg-user-dir DOWNLOAD)
BUSKARR_DB=$data/buskarr.db STAGING_DIR=$data/staging NUDGE_FILE=$data/nudge YT_COOKIES=$data/cookies.txt
TIDAL_AUTH_JSON=$data/tidal_auth.json TIDAL_AUTH_BACKUP=$data/tidal_auth.backup.json TIDAL_REFRESH_LOCK=$data/tidal-refresh.lock
TIDDL_BIN=$HOME/.local/bin/tiddl ALLOWED_ORIGIN_HOSTS=127.0.0.1,localhost
[ ! -e "$config" ] || . "$config"
cd /usr/share/buskarr
/usr/bin/python3 -m buskarr.worker &
worker=$!
trap 'kill $worker 2>/dev/null' EXIT
trap 'exit 0' INT TERM
# It asks nobody to sign in, so it answers only this computer.
/usr/bin/python3 -m uvicorn buskarr.web:app --host 127.0.0.1 --port "${BUSKARR_PORT:-8000}" --no-access-log
""")
    command.chmod(0o755)
    package("matalvernaz-buskarr", version, "buskarr - Finds and downloads the songs missing from a music library",
            "python3 python3-fastapi python3-uvicorn python3-python-multipart python3-mutagen yt-dlp nodejs xdg-user-dirs /usr/bin/ffmpeg /usr/bin/ffprobe",
            user_service("buskarr", "buskarr, finds the songs missing from a music library"))
    shutil.rmtree(work)


def audiobook_converter(fetch, wrapper, pins):
    url, sha, version = pins["audiobook-converter"]
    work = fetch("audiobook-converter", url, sha)
    python_app(work, "audiobook-converter", "ab.py", "gui.py", "series.py", "README.md")
    wrapper(root / "usr/bin/audiobook-converter", "exec /usr/bin/python3 /usr/share/audiobook-converter/gui.py")
    wrapper(root / "usr/bin/audiobook-converter-cli", "exec /usr/bin/python3 /usr/share/audiobook-converter/ab.py")
    menu = root / "usr/share/applications/matalvernaz-audiobook-converter.desktop"
    menu.parent.mkdir(parents=True)
    menu.write_text("[Desktop Entry]\nType=Application\nName=Audiobook Converter\nComment=Make one audiobook with chapters from a folder of audio files\n"
                    "Exec=/usr/bin/audiobook-converter\nCategories=AudioVideo;Audio;\n")
    package("matalvernaz-audiobook-converter", version, "Audiobook Converter - Makes one audiobook with chapters from a folder of audio files",
            "python3 python3-wxpython4 /usr/bin/ffmpeg /usr/bin/ffprobe",
            f"/usr/share/audiobook-converter\n/usr/bin/audiobook-converter\n/usr/bin/audiobook-converter-cli\n/usr/share/applications/{menu.name}")
    shutil.rmtree(work)


def claude_ha(fetch, wrapper, pins):
    url, sha, version = pins["claude-ha"]
    work = fetch("claude-ha", url, sha)
    python_app(work, "claude-ha", "README.md", "settings.example.json", "LICENSE")
    command = root / "usr/bin"
    command.mkdir(parents=True)
    for name in ("claude-ha", "claude-ha-kill"):
        shutil.copyfile(work / name, command / name)
        (command / name).chmod(0o755)
    package("matalvernaz-claude-ha", version, "claude-ha - Continues a Claude Code conversation on another account at a usage limit", "bash",
            "/usr/share/claude-ha\n/usr/bin/claude-ha\n/usr/bin/claude-ha-kill")
    shutil.rmtree(work)


def steam_game(name, source, title, comment):
    """Put the command that sets up and starts a game, and its menu entry, into the package."""
    command = root / "usr/bin" / name
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text((Path(__file__).parent / source).read_text())
    command.chmod(0o755)
    entry = root / f"usr/share/applications/{name}.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(f"""[Desktop Entry]
Type=Application
Name={title}
Comment={comment}
Exec=/usr/libexec/serrebios-steam/game-window {name}
Terminal=true
Icon=applications-games
Categories=Game;
""")


STEAM = {"usr/local/bin/steam": "steam.sh", "usr/libexec/serrebios-steam/steam_game.py": "steam_game.py",
         "usr/libexec/serrebios-steam/game-window": "game-window.sh"}
# The games need exactly the Steam files they were made with. Without this, a new game can meet an older steam_game.py.
STEAM_FILES = "serrebios-steam-files(%s)" % hashlib.sha256(
    b"".join((Path(__file__).parent / source).read_bytes() for source in STEAM.values())).hexdigest()[:16]


def steam():
    # Not serrebios-steam: package() would make that provide "steam", and DNF could take it for Steam itself.
    for path, source in STEAM.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text((Path(__file__).parent / source).read_text())
        (root / path).chmod(0o755)
    package("serrebios-steam-access", "1", "Steam accessibility - Lets screen readers read Steam and its Windows games",
            f"python3 grep procps-ng serrebios-prism-bridge\nProvides: {STEAM_FILES}", "/usr/local/bin/steam\n/usr/libexec/serrebios-steam")


def prism(fetch, wrapper, pins):
    # Games and mods that speak through Prism reach Linda through its bridge to Orca. Versions before 0.18.3 do not
    # know the bridge, and prism-zdsr.c lets them use it too.
    url, sha, version = pins["prism"]
    work = fetch("prism", url, sha)
    orca, share = work / "winelibs/orca", root / "usr/libexec/serrebios-prism"
    share.mkdir(parents=True)
    # Not with Prism's CMake files: they give the library a name that Wine does not look for on Fedora.
    library, spec = share / "prism_orca_bridge.dll.so", str(orca / "exports.spec")
    sources = re.findall(r"^\s*(\S+\.cpp)$", (orca / "CMakeLists.txt").read_text(), re.M)
    dbus = subprocess.check_output(["pkg-config", "--cflags", "--libs", "dbus-1"], text=True).split()
    subprocess.run(["wineg++", "-shared", "-fPIC", "-O2", "-std=gnu++23", "-I../../source/backends/raw", spec, *sources, *dbus,
                    "-o", str(library)], cwd=orca, check=True, env=dated(version))
    subprocess.run(["strip", "--strip-unneeded", "-R", ".note.gnu.build-id", str(library)], check=True)
    subprocess.run(["winebuild", "--dll", "--fake-module", "-m64", "-E", spec, "-F", "prism_orca_bridge.dll",
                    "-o", str(share / "prism_orca_bridge.dll")], check=True, env=dated(version))
    subprocess.run(["x86_64-w64-mingw32-gcc", "-O2", "-Wall", "-shared", "-s", "-static-libgcc", "-Wl,--no-insert-timestamp",
                    "-o", str(share / "ZDSRAPI_x64.dll"), str(Path(__file__).parent / "prism-zdsr.c")], check=True)
    # For 32-bit games, and for mods that only speak through Windows' own voices.
    for name, source in (("ZDSRAPI.dll", "prism-zdsr32.c"), ("linda-sapi.dll", "linda-sapi.c")):
        subprocess.run(["i686-w64-mingw32-gcc", "-O2", "-Wall", "-shared", "-s", "-static-libgcc", "-Wl,--no-insert-timestamp,--kill-at",
                        "-o", str(share / name), str(Path(__file__).parent / source), "-lole32", "-luuid"], check=True)
    shutil.copyfile(work / "LICENSE", share / "LICENSE")
    package("serrebios-prism-bridge", version, "Prism bridge - Lets Windows games that speak through Prism speak through the screen reader",
            "dbus-libs", "/usr/libexec/serrebios-prism")
    shutil.rmtree(work)


def civ5():
    # The command downloads the mod from its newest release when run. The window stays only after an error.
    steam_game("civ5-access", "civ5-access.py", "Civilization V Access", "Install and play Civilization V from Steam with speech")
    package("serrebios-civ5-access", "1", "Civilization V Access - Installs and plays the Steam game Civilization V with speech",
            f"python3 procps-ng libnotify serrebios-steam-access {STEAM_FILES}", "/usr/bin/civ5-access\n/usr/share/applications/civ5-access.desktop")


def sfv():
    # The command downloads the mod from its newest release when run. It has no license, so the package cannot carry it.
    steam_game("sfv-access", "sfv-access.py", "Street Fighter V Access", "Install and play Street Fighter V from Steam with speech")
    script = root / "usr/libexec/serrebios-steam/sfv-linda.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text((Path(__file__).parent / "sfv-linda.py").read_text())
    package("serrebios-sfv-access", "1", "Street Fighter V Access - Installs and plays the Steam game Street Fighter V with speech",
            f"python3 procps-ng libnotify serrebios-steam-access {STEAM_FILES}",
            "/usr/bin/sfv-access\n/usr/libexec/serrebios-steam/sfv-linda.py\n/usr/share/applications/sfv-access.desktop")


def game_access():
    # The commands download the mods from their newest releases when run. Most have no license, so the package cannot carry them.
    source = Path(__file__).parent / "game-access.py"
    games = runpy.run_path(str(source))["GAMES"]
    for name, game in games.items():
        comment = f"Install and play {game['title']} from Steam with speech" if "app" in game else "Add speech to your Windows PC port and play with Proton"
        steam_game(name, source.name, game["title"], comment)
        if name != "csd1-access":
            (root / "usr/bin" / name).unlink()
            (root / "usr/bin" / name).symlink_to("csd1-access")
    steam_game("steam-melonloader", "steam-melonloader.py", "MelonLoader for Steam games", "Prepare a Unity game from Steam for its accessibility mod")
    commands = [*games, "steam-melonloader"]
    package("serrebios-game-access", "1", "Accessible games - MK9, Budokai 1 and 3 HD, Soulcalibur II and III, Final Fantasy, Cook Serve Delicious, Killer Instinct, Kakarot, Soulcalibur VI and Hogwarts Legacy with speech, and MelonLoader",
            f"python3 procps-ng libnotify serrebios-steam-access serrebios-umu-launcher serrebios-prism-bridge {STEAM_FILES}",
            "\n".join(f"/usr/bin/{name}\n/usr/share/applications/{name}.desktop" for name in commands))


def media_servers():
    script = (Path(__file__).parent / "media-server.sh").read_text()
    for name, title, comment in (("plex", "Plex Media Server", "Your films, series and music on every device"),
                                 ("emby", "Emby Server", "Your films, series, music and live TV on every device")):
        unit = f"serrebios-{name}"
        files = {
            f"usr/bin/{unit}": script,
            f"usr/lib/systemd/system/{unit}.service": f"""[Unit]
Description=Install or update {title}
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/{unit} update
""",
            f"usr/lib/systemd/system/{unit}.timer": f"""[Unit]
Description=Update {title} every day

[Timer]
OnCalendar=daily
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
""",
            f"usr/share/applications/{unit}.desktop":
                f"[Desktop Entry]\nType=Application\nName={title}\nComment={comment}\nExec=/usr/bin/{unit}\nCategories=AudioVideo;\n",
        }
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        (root / f"usr/bin/{unit}").chmod(0o755)
        # The server cannot be installed inside this installation, so the service waits until DNF is free.
        package(unit, "1", f"{title} - Installs it from its maker and keeps it updated", "curl python3 xdg-utils libnotify systemd rpm dnf5",
                "\n".join("/" + path for path in files), f"""
%post
# Only a new installation turns the timer on, so that whoever turns it off keeps it off.
[ $1 != 1 ] || [ ! -d /run/systemd/system ] || systemctl enable {unit}.timer || :
%posttrans
[ -d /run/systemd/system ] || exit 0
systemctl daemon-reload
systemctl -q is-enabled {unit}.timer || exit 0
systemctl start {unit}.timer
systemctl start --no-block {unit}.service
%preun
[ $1 != 0 ] || [ ! -d /run/systemd/system ] || systemctl disable --now {unit}.timer || :
""")


def shadow_rine():
    # The command downloads the game from its maker when run, through SerrebiOS's Audiogame Manager.
    steam_game("shadow-rine", "shadow-rine.sh", "Shadow Rine", "Install and play the audio game Shadow Rine in English")
    package("serrebios-shadow-rine", "1", "Shadow Rine - Installs and plays the audio game in English",
            f"serrebios-umu-launcher serrebios-steam-access {STEAM_FILES} procps-ng", "/usr/bin/shadow-rine\n/usr/share/applications/shadow-rine.desktop")


def mtg_arena():
    # The command downloads the game from Wizards of the Coast and the mod from its releases when run.
    steam_game("mtg-arena", "mtg-arena.sh", "Magic: The Gathering Arena", "Install and play the card game MTG Arena with speech, using Accessible Arena")
    package("serrebios-mtg-arena", "1", "Magic: The Gathering Arena - Installs and plays the card game with speech",
            f"wine curl python3 tar gzip procps-ng util-linux-core serrebios-steam-access {STEAM_FILES}", "/usr/bin/mtg-arena\n/usr/share/applications/mtg-arena.desktop")


def forza(fetch, wrapper, pins):
    url, sha, version = pins["forza"]
    work = fetch("forza", url, sha)
    share = root / "usr/share/forza-motorsport-linux"
    share.mkdir(parents=True)
    for name in (".gitignore", "LICENSE", "LICENSES", "README.md", "bin", "config", "forza_bootstrap", "manifests", "scripts"):
        (shutil.copytree if (work / name).is_dir() else shutil.copy2)(work / name, share / name)
    # It refuses every system but Arch and SteamOS. The programs it brings run on Fedora 45 with these packages.
    setup = share / "forza_bootstrap/composed_setup.py"
    code, count = re.subn(r'not in \{"arch", "steamos"\}', 'not in {"arch", "steamos", "fedora"}', setup.read_text())
    assert count == 1, "the check for Arch and SteamOS has changed"
    setup.write_text(code)
    # The published release with the very Proton that this commit's manifest names. Without one, users could not install it.
    archive = json.loads((work / "manifests/composed-v2.json").read_text())["archive"]
    request = urllib.request.Request("https://api.github.com/repos/volcmen/forza-motorsport-linux/releases?per_page=30")
    if os.environ.get("GH_TOKEN"):
        request.add_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    with urllib.request.urlopen(request, timeout=60) as answer:
        releases = json.load(answer)
    for one in releases:
        assets = {asset["name"]: (asset["digest"] or "").removeprefix("sha256:") for asset in one["assets"]}
        if assets.get(archive["filename"]) == archive["sha256"]:
            break
    else:
        raise ValueError(f"no release has the {archive['filename']} of this commit")
    bundle, = (name for name in assets if name.endswith(".tar.zst"))
    (share / "downloads").write_text(f"{archive['sha256']}  {archive['filename']}\n{assets[bundle]}  {bundle}\n")
    (share / "release-url").write_text(f"https://github.com/volcmen/forza-motorsport-linux/releases/download/{one['tag_name']}\n")
    speech = root / "usr/libexec/serrebios-forza"
    speech.mkdir(parents=True)
    for source, name, flags in (("forza-launch.c", "forza-launch.exe", ["-municode"]),
                                ("forza-speech.c", "forza-speech.dll", ["-shared", "-lruntimeobject"])):
        subprocess.run(["x86_64-w64-mingw32-gcc", "-O2", "-Wall", "-s", "-static-libgcc", "-Wl,--no-insert-timestamp",
                        "-o", str(speech / name), str(Path(__file__).parent / source), *flags], check=True)
    steam_game("forza-motorsport", "forza-motorsport.sh", "Forza Motorsport", "Install and play Forza Motorsport from Steam")
    package("serrebios-forza-motorsport", version, "Forza Motorsport setup - Plays the Steam game Forza Motorsport, app 2440510",
            f"getlinda-linda serrebios-steam-access {STEAM_FILES} udisks2 unzip zenity xdg-utils libnotify python3 git curl jq tar zstd file findutils procps-ng util-linux xdg-user-dirs systemd gtk3 gtk4 libadwaita SDL3 webkit2gtk4.1 "
            "openssl3-libs dbus-libs (gnome-keyring or kf6-kwallet)",
            "/usr/libexec/serrebios-forza\n/usr/share/forza-motorsport-linux\n/usr/bin/forza-motorsport\n/usr/share/applications/forza-motorsport.desktop")
    shutil.rmtree(work)


def whisper(fetch, wrapper, pins):
    url, sha, version = pins["whisper"]
    work = fetch("whisper", url, sha)
    subprocess.run(["cmake", "-S", ".", "-B", "build", "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
                    "-DGGML_NATIVE=OFF", "-DGGML_BACKEND_DL=ON", "-DGGML_CPU_ALL_VARIANTS=ON", "-DGGML_VULKAN=ON",
                    "-DWHISPER_BUILD_TESTS=OFF", "-DWHISPER_BUILD_SERVER=OFF",
                    "-DCMAKE_BUILD_RPATH_USE_ORIGIN=ON", "-DCMAKE_BUILD_RPATH=$ORIGIN",
                    "-DCMAKE_LIBRARY_OUTPUT_DIRECTORY=" + str(work / "build/bin")], cwd=work, check=True)
    targets = subprocess.check_output(["ninja", "-C", "build", "-t", "targets", "all"], cwd=work, text=True)
    cpus = sorted(set(re.findall(r"^(ggml-cpu-[a-z0-9_]*): phony$", targets, flags=re.M)))
    subprocess.run(["ninja", "-C", "build", "-j4", "whisper-cli", "ggml-vulkan", *cpus], cwd=work, check=True)
    dest = root / "opt/whisper"
    (dest / "lib").mkdir(parents=True)
    for path in sorted((work / "build/bin").glob("*")):
        if path.name == "whisper-cli" or ".so" in path.name and "vulkan" not in path.name:
            shutil.copy2(path, dest / "lib" / path.name)
            # CMake leaves "$ORIGIN:", and its empty end would load libraries from the folder the user is in.
            subprocess.run(["patchelf", "--set-rpath", "$ORIGIN", str(dest / "lib" / path.name)], check=True)
    # Whisper loads every backend beside it. This one is apart, so that only programs that name it in
    # GGML_BACKEND_PATH, such as Transcribe Audio, use the graphics card. Dictation is timed for the processor.
    (dest / "gpu").mkdir()
    vulkan = dest / "gpu/libggml-vulkan.so"
    shutil.copy2(work / "build/bin/libggml-vulkan.so", vulkan)
    subprocess.run(["patchelf", "--set-rpath", "$ORIGIN/../lib", str(vulkan)], check=True)
    subprocess.run(["strip", "--strip-unneeded", "-R", ".note.gnu.build-id", str(vulkan)], check=True)
    shutil.copy2(work / "LICENSE", dest / "LICENSE")
    wrapper(root / "usr/local/bin/whisper-cli", "exec /opt/whisper/lib/whisper-cli")
    (dest / ".revision").write_text(sha + "\n")
    package("serrebios-whisper", version, "Whisper - Offline speech recognition for dictation and Transcribe Audio",
            "libstdc++ libgomp vulkan-loader",
            "/opt/whisper\n/usr/local/bin/whisper-cli")
    shutil.rmtree(work)


def fauxdacious(fetch, wrapper, pins):
    # Fauxdacious: sndio, the core and every plugin, built like the old
    # fauxdacious-update script, straight into the payload root.
    parts = {}
    for app in ("fauxdacious", "fauxdacious-plugins", "sndio"):
        url, sha, part_version = pins[app]
        parts[app] = fetch(app, url, sha)
    version = pins["fauxdacious"][2]
    build = Path("/tmp/sourceapps-fauxdacious.sh")
    build.write_text("""set -euo pipefail
export ACLOCAL_PATH=/usr/share/gettext/m4${ACLOCAL_PATH:+:$ACLOCAL_PATH}
stage=/tmp/fauxdacious-stage  # fixed, because it ends up in the files
rm -rf "$stage"
mkdir "$stage"
trap 'rm -rf "$stage"' EXIT
cd "$1"
./configure --prefix=/opt/fauxdacious >/dev/null
make -s -j"$(nproc)"
make -s install DESTDIR="$stage"
cd "$2"
./autogen.sh >/dev/null
LDFLAGS="-Wl,-rpath,/opt/fauxdacious/lib" ./configure -q --prefix=/opt/fauxdacious --enable-qt --enable-dbus
make -s -j"$(nproc)"
make -s install DESTDIR="$stage"
cd "$3"
./autogen.sh >/dev/null
skip='coreaudio|mac_media_keys|mac-media-keys|gtk2|qt5|silent-rules|dependency-tracking|maintainer-mode|option-checking|nls|rpath|largefile|year2038|shared|static|fast-install|libtool-lock|valgrind'
plugins=$(./configure --help | grep -o -E -- '--(enable|disable)-[a-z0-9_-]+' | sed -E 's/--(enable|disable)-//' |
    grep -v -x -E "$skip" | sort -u)
pc=$stage/pkgconfig
mkdir -p "$pc"
for f in "$stage/opt/fauxdacious"/lib/pkgconfig/*.pc; do
    name=$(basename "$f" .pc)
    sed "s#^prefix=.*#prefix=$stage/opt/fauxdacious#" "$f" >"$pc/$name.pc"
    for var in plugin_dir data_dir; do
        real=$(PKG_CONFIG_PATH="$stage/opt/fauxdacious/lib/pkgconfig" pkg-config --variable="$var" "$name")
        [ -n "$real" ] && sed -i "s#^$var=.*#$var=${real#"$stage"}#" "$pc/$name.pc"
    done
done
PKG_CONFIG_PATH="$pc" LDFLAGS="-Wl,-rpath,/opt/fauxdacious/lib -Wl,-rpath-link,$stage/opt/fauxdacious/lib" ./configure --prefix=/opt/fauxdacious --with-ffmpeg=ffmpeg $(printf -- '--enable-%s ' $plugins)
make -s -j"$(nproc)"
make -s install DESTDIR="$stage"
mkdir -p "$4/opt"
cp -a "$stage/opt/fauxdacious" "$4/opt/fauxdacious"
find "$4/opt/fauxdacious" -type f \\( -name '*.so*' -o -path '*/bin/*' \\) -exec strip --strip-unneeded -R .note.gnu.build-id {} + 2>/dev/null || true
""")
    subprocess.run(["bash", str(build), str(parts["sndio"]), str(parts["fauxdacious"]),
                    str(parts["fauxdacious-plugins"]), str(root)], check=True, env=dated(version))
    dest = root / "opt/fauxdacious"
    link = root / "usr/local/bin/fauxdacious"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to("/opt/fauxdacious/bin/fauxdacious")
    menu = root / "usr/local/share/applications/fauxdacious.desktop"
    menu.parent.mkdir(parents=True, exist_ok=True)
    menu.symlink_to("/opt/fauxdacious/share/applications/fauxdacious.desktop")
    (dest / ".revision").write_text(pins["fauxdacious"][1] + "\n")
    package("serrebios-fauxdacious", version, "Fauxdacious - Accessible audio player",
            "gtk3 qt6-qtbase-gui qt6-qtsvg qt6-qtmultimedia ffmpeg-libs alsa-lib pipewire-libs pulseaudio-libs "
            "libcurl neon libxml2 lame-libs flac-libs libvorbis libogg opus opusfile libsamplerate libsndfile "
            # Without these the plugins for CDs, AAC, MIDI, WavPack and others do not load.
            "adplug ampache_browser libbinio libbsd libcddb libcdio libcdio-paranoia dbus-glib faad2-libs fluidsynth-libs "
            "lirc-libs libmms libsidplayfp wavpack",
            "/opt/fauxdacious\n/usr/local/bin/fauxdacious\n/usr/local/share/applications/fauxdacious.desktop")
    for work in parts.values():
        shutil.rmtree(work)


def openevv(fetch, wrapper, pins):
    url, sha, version = pins["openevv"]
    work = fetch("openevv", url, sha)
    stage = Path("/tmp/sourceapps-openevv-stage")
    shutil.rmtree(stage, ignore_errors=True)
    subprocess.run(["make", "-s", "-C", str(work), "-j4", "RULES=bytecode",
                    "LANGS=lang/enus lang/engb lang/dede lang/eses lang/esus lang/frfr lang/frca lang/itit lang/plpl lang/jajp lang/fifi lang/ptbr",
                    "DESTDIR=" + str(stage), "PREFIX=/usr",
                    "SPEECHD_MODULEDIR=/usr/lib64/speech-dispatcher-modules",
                    "SPEECHD_CONFDIR=/etc/speech-dispatcher/modules", "speechd-install"],
                   check=True)
    module = root / "usr/lib64/speech-dispatcher-modules/sd_openevv"
    module.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stage / "usr/lib64/speech-dispatcher-modules/sd_openevv", module)
    module.chmod(0o755)
    conf = root / "etc/speech-dispatcher/modules/openevv.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stage / "etc/speech-dispatcher/modules/openevv.conf", conf)
    # The SAPI installer for Wine prefixes, verified like openevv-update did.
    release_info = github_json("https://api.github.com/repos/joshknnd1982/OpenEvv-sapi5/releases/latest")
    asset = next(a for a in release_info["assets"]
                 if re.fullmatch(r"OpenEVV-SAPI5-Setup-.*\.exe", a["name"]))
    setup = root / "usr/local/share/openevv/OpenEVV-SAPI5-Setup.exe"
    setup.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(asset["browser_download_url"], setup)
    digest = asset["digest"].removeprefix("sha256:")
    assert hashlib.sha256(setup.read_bytes()).hexdigest() == digest
    (root / "usr/local/share/openevv/.revision").write_text(sha + "\n")
    package("serrebios-openevv", version, "OpenEVV - Eloquence voices for Speech Dispatcher and Wine",
            "speech-dispatcher wine",
            "/usr/lib64/speech-dispatcher-modules/sd_openevv\n/etc/speech-dispatcher/modules/openevv.conf\n"
            "/usr/local/share/openevv")
    shutil.rmtree(work)
    shutil.rmtree(stage)


for step in (apps, github, sona, sourceapps):  # these attempt each app on its own
    if step.__name__ in sys.argv:
        step()
def linda():
    # linda.py made these files. /nix has to be filled by Nix itself, so the package brings the parts and the installer.
    built = Path("/github/linda")
    share = root / "usr/share/serrebios-linda"
    share.mkdir(parents=True)
    for name in ("path", "needs", "linda.closure.zst"):
        shutil.copyfile(built / name, share / name)
    installer = root / "usr/libexec/serrebios-linda-install"
    installer.parent.mkdir(parents=True)
    installer.write_text("""#!/bin/bash
# Put the Linda of the getlinda-linda package into /nix, then switch to her. Until everything is there and
# starts, the Linda you have stays. The new one runs from the next login.
set -euo pipefail
share=/usr/share/serrebios-linda root=/nix/var/nix/gcroots/linda
exec 9>/run/serrebios-linda.lock
flock 9
path=$(<$share/path)
[ "$(readlink $root)" != "$path" ] || exit 0
xargs nix-store --realise <$share/needs >/dev/null
zstd -dc $share/linda.closure.zst | nix-store --import >/dev/null
home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
HOME=$home timeout 120 "$path/bin/linda" --help >/dev/null
ln -sfn "$path" $root.new
mv -T $root.new $root
echo "Linda is now $path"
# What nothing uses any more, such as the Linda before the one that is running.
nix-store --gc >/dev/null || echo "Old parts were not cleaned up"
""")
    installer.chmod(0o755)
    unit = root / "usr/lib/systemd/system/serrebios-linda-install.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("""[Unit]
Description=Switch to the Linda screen reader of the getlinda-linda package
Wants=network-online.target
After=network-online.target nix-daemon.socket
ConditionKernelCommandLine=!rd.live.image

[Service]
Type=oneshot
Restart=on-failure
RestartSec=2min
RestartSteps=5
RestartMaxDelaySec=4h
ExecStart=/usr/libexec/serrebios-linda-install
""")
    command = root / "usr/bin/linda"
    command.parent.mkdir()
    command.symlink_to("/nix/var/nix/gcroots/linda/bin/linda")
    shutil.copyfile(built / "key", output / "getlinda-linda-key")
    date = json.loads(Path("linda.json").read_text())["linda"][2]
    version = (built / "path").read_text().strip().rsplit("-", 1)[1]
    package("getlinda-linda", f"{version}.{date}", "Linda screen reader, from its newest source",
            "nix nix-daemon nix-legacy zstd at-spi2-core util-linux-core findutils",
            "/usr/bin/linda\n/usr/libexec/serrebios-linda-install\n/usr/lib/systemd/system/serrebios-linda-install.service\n"
            "/usr/share/serrebios-linda", """
%posttrans
# Someone who chose another time for Linda in the update settings, or never, gets her from linda-update.timer instead.
if [ -d /run/systemd/system ] && [ ! -e /etc/systemd/system/linda-update.timer.d/zz-schedule.conf ] &&
   { [ ! -e /etc/systemd/system/linda-update.timer ] || systemctl -q is-enabled linda-update.timer; }; then
    systemctl daemon-reload >/dev/null 2>&1 || :
    systemctl start --no-block serrebios-linda-install.service >/dev/null 2>&1 || :
fi
exit 0
""")


def backgrounds():
    # mate-desktop requires f40-backgrounds-mate and lightdm-gtk requires
    # desktop-backgrounds-compat, and removing those packages removes the desktop
    # and the greeter with them. Nothing in them is used but one file: the
    # greeter's conf names /usr/share/backgrounds/default.jxl. This package
    # stands in for all four, with that one small image and no wallpapers.
    dest = root / "usr/share/backgrounds"
    dest.mkdir(parents=True)
    shutil.copy2(Path(__file__).parent / "default.jxl", dest / "default.jxl")
    package("serrebios-backgrounds", "1", "SerrebiOS background, standing in for Fedora's wallpaper packages",
            "", "/usr/share/backgrounds/default.jxl", extra="""Provides: f40-backgrounds-mate = 40.2.0-6.fc45
Provides: f40-backgrounds-base = 40.2.0-6.fc45
Provides: f45-backgrounds-base = 45.0.4-1.fc45
Provides: desktop-backgrounds-compat = 45.0.0-3.fc45
Provides: system-backgrounds-compat = 45.0.0-3.fc45
Conflicts: f40-backgrounds-mate
Conflicts: f40-backgrounds-base
Conflicts: f45-backgrounds-base
Conflicts: desktop-backgrounds-compat
Obsoletes: f40-backgrounds-mate
Obsoletes: f40-backgrounds-base
Obsoletes: f45-backgrounds-base
Obsoletes: desktop-backgrounds-compat
""")


for step in (desktop, webapps, mewpark, teamtalk, helpers, backgrounds, linda):
    if step.__name__ in sys.argv:
        attempt(step.__name__, step)
if failed:
    # changed.py then keeps the published copies of whatever is missing.
    with (output / "failed").open("a") as file:  # the workflow runs several groups at once
        file.write("\n".join(failed) + "\n")
    raise SystemExit("\n".join(failed))
