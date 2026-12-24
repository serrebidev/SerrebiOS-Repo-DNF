#!/usr/bin/python3
"""sfv-access: play Street Fighter V from Steam with Street Fighter V Access, github.com/Kongster90/Street-Fighter-V-Access.

Without arguments it does everything that is still missing, and starts the game: Steam's settings for the game, its
download and the mod. Steam starts the game with: sfv-access run %command%. That also updates the mod.
The mod reads the game's memory from outside and changes none of its files, so it has a folder of its own.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path("/usr/libexec/serrebios-steam")
sys.path.insert(0, str(HERE))
import steam_game  # noqa: E402
from steam_game import Stop, fetch  # noqa: E402

APP = "310950"
RELEASE = "https://api.github.com/repos/Kongster90/Street-Fighter-V-Access/releases/latest"
MOD = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share", "sfv-access")
# The player's settings, and the game's text, which the mod makes at the first start.
KEEP = ("settings.json", "strings.json", "pak_key.txt", "snapshots")


def install():
    have = MOD / "serrebios-version"
    with urllib.request.urlopen(RELEASE, timeout=15) as answer:
        release = json.load(answer)
    version = str(release["tag_name"])
    if have.exists() and have.read_text().strip() == version:
        return
    archive = next((one for one in release["assets"] if one["name"].endswith(".zip")), None)
    if not archive or not (archive.get("digest") or "").startswith("sha256:"):
        raise Stop(f"Street Fighter V Access {version} is published differently from the versions this setup knows. Update your system, then open this again.")
    print(f"Downloading Street Fighter V Access {version}, about {archive['size'] / 1e6:.0f} MB.", flush=True)
    MOD.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sfv-access-", dir=MOD.parent) as work:
        fetch(archive["browser_download_url"], work + "/zip", archive["digest"].removeprefix("sha256:"))
        with zipfile.ZipFile(work + "/zip") as file:
            file.extractall(work + "/new")
        new = next((one.parent for one in Path(work, "new").rglob("run.py") if (one.parent / "python/pythonw.exe").exists()), None)
        if not new:
            raise Stop(f"Street Fighter V Access {version} is built differently from the versions this setup knows. Update your system, then open this again.")
        (new / have.name).write_text(version + "\n")
        for name in KEEP:
            if (MOD / name).exists():
                (shutil.copytree if (MOD / name).is_dir() else shutil.copy2)(MOD / name, new / name)
        if MOD.exists():
            MOD.rename(work + "/old")
        new.rename(MOD)
    print(f"Street Fighter V Access {version} is installed.", flush=True)


def with_mod(command):
    """The command with the mod's start script before the game, or unchanged if something is missing."""
    game = next((at for at, one in enumerate(command) if one.lower().endswith("/streetfighterv.exe")), None)
    if game is None or not (MOD / "serrebios-version").exists():
        return command
    # The game's container does not see /usr, so the script and Linda's library go to the mod.
    shutil.copyfile(HERE / "sfv-linda.py", MOD / "sfv-linda.py")
    linda = shutil.which("linda")
    library = Path(linda).resolve().parents[1] / "lib/linda/wine/bin/nvdaControllerClient64.dll" if linda else None
    if library and library.exists():
        shutil.copyfile(library, MOD / library.name)
    return [*command[:game], str(MOD / "python/pythonw.exe"), "-E", "-s", "Z:" + str(MOD / "sfv-linda.py").replace("/", "\\"), *command[game:]]


def run(command):
    """Steam starts the game with this. A problem with the mod must not keep the game from starting."""
    try:
        install()
    except (Stop, OSError, ValueError, KeyError, zipfile.BadZipFile) as problem:
        subprocess.run(["notify-send", "-a", "Street Fighter V Access", "The mod was not updated", str(problem)], check=False)
    try:
        command = with_mod(command)
    except OSError as problem:
        subprocess.run(["notify-send", "-a", "Street Fighter V Access", "The mod does not start", str(problem)], check=False)
    os.execvp(command[0], command)


def setup():
    if "rd.live.image" in Path("/proc/cmdline").read_text():
        raise Stop("This needs an installed system, not the live session.")
    steam_game.sign_in()
    steam_game.configure(APP, "proton_experimental", "sfv-access run")
    steam_game.request(APP, "StreetFighterV", 75)
    steam_game.wait(APP, "Steam has not begun the download yet. If this stays so, check in Steam that your account owns Street Fighter V.")
    steam_game.finish_install(APP)
    install()
    print("Street Fighter V starts. Alt+K lists the keys in the game.", flush=True)
    steam_game.start("-applaunch", APP)


def remove():
    if steam_game.active(APP):
        raise Stop("Street Fighter V is running. Close it, then try again.")
    if (MOD / "serrebios-version").exists():
        shutil.rmtree(MOD)
    print("Street Fighter V Access is removed. The game stays. To play it without the mod, clear the launch options in its properties in Steam.")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "setup"
    if command == "run" and len(sys.argv) > 2:
        run(sys.argv[2:])
    if command not in ("setup", "remove"):
        raise Stop("Usage: sfv-access [setup | remove]")
    if os.getuid() == 0:
        raise Stop("Run this as yourself, not as root.")
    setup() if command == "setup" else remove()


if __name__ == "__main__":
    try:
        main()
    except Stop as problem:
        sys.exit(str(problem))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as problem:
        sys.exit(f"The setup stopped: {problem}\nOpen this again to repeat it.")
