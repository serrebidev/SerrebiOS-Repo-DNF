#!/usr/bin/python3
"""civ5-access: play Civilization V from Steam with the Civ V Access mod, github.com/rashadnaqeeb/Civ-V-Access.

Without arguments it does everything that is still missing, and starts the game: Steam's settings for the game, its
download and the mod. Steam starts the game with: civ5-access run %command%. That also updates or repairs the mod.
The mod's own installer runs only on Windows and Mac. This does the same for its default choices, a blind player and
Brave New World without other mods.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, "/usr/libexec/serrebios-steam")
import steam_game  # noqa: E402
from steam_game import Stop  # noqa: E402

APP = "8930"
RELEASE = "https://github.com/rashadnaqeeb/Civ-V-Access/releases/latest/download/"
DLC = "Assets/DLC"
EXPANSION = DLC + "/Expansion2"
MOD = DLC + "/DLC_CivVAccess"
BACKUP = DLC + "/DLC_CivVAccess.backup"
# Where each part of the mod goes.
PARTS = {"core-blind": MOD, "runtime": "", "cinematics": EXPANSION, "engine": EXPANSION}
ENGINE = EXPANSION + "/CvGameCore_Expansion2.dll"
# The game's files that the mod replaces, where their originals go, and text that only the mod's file contains.
# The films have no such text. So their originals are kept only at the first installation, before the engine's.
ORIGINALS = {
    f"{EXPANSION}/{name}": (f"{BACKUP}/cinematics/{name}", None)
    for name in ["Civ5XP2_Opening_Movie_en_US.wmv"]
    + [f"Civ5XP2_Opening_Movie_{one}.wma" for one in ("de_DE", "es_ES", "fr_FR", "it_IT", "pl_PL", "ru_RU")]
} | {
    "lua51_Win32.dll": ("lua51_original.dll", b"lua51_original.dll"),
    ENGINE: (BACKUP + "/CvGameCore_Expansion2.vanilla.dll", b"CivVAccess"),
}
OTHER_MODS = ["VPUI", "ZCivVAccessVP", "ZCivVAccessCP", "LEKMOD"]


def real(folder, name):
    """The path of name in folder. Windows ignores case in names, so a file there may be written differently."""
    path = Path(folder)
    for part in Path(name).parts:
        if not (path / part).exists() and path.is_dir():
            part = next((one.name for one in path.iterdir() if one.name.lower() == part.lower()), part)
        path /= part
    return path


def folders(apps):
    """The game's folder and its Windows documents folder, which exists after the first start."""
    game = apps / "common" / steam_game.get(steam_game.manifest(APP)[1], "installdir")
    return game, apps / f"compatdata/{APP}/pfx/drive_c/users/steamuser/Documents/My Games/Sid Meier's Civilization 5"


def check(game):
    if not real(game, "lua51_Win32.dll").exists():
        raise Stop("Steam has not installed the Windows version of Civilization V yet. Let Steam finish its updates, then open this again.")
    if not real(game, ENGINE).exists():
        raise Stop("The mod needs the expansion Brave New World. Buy it in Steam, let Steam install it, then open this again.")


def running():
    """Whether the game runs. Wine programs name their file in the command line."""
    for process in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if re.search(rb"CivilizationV\w*\.exe", process.read_bytes()):
                return True
        except OSError:
            pass
    return False


def ours(path, mark):
    return mark is not None and path.exists() and mark in path.read_bytes()


def fetch(url, path, digest=None):
    with urllib.request.urlopen(url, timeout=15) as answer, open(path, "wb") as file:
        shutil.copyfileobj(answer, file)
    if digest:
        with open(path, "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise Stop("A download is damaged. Open this again to repeat it.")


def keep_originals(game):
    first = not real(game, ORIGINALS[ENGINE][0]).exists()
    for name, (backup, mark) in ORIGINALS.items():
        path, backup = real(game, name), real(game, backup)
        if ours(backup, mark) or (ours(path, mark) and not backup.exists()):
            raise Stop(f"{path.name} belongs to an earlier installation of the mod, and its original is missing. "
                       "In Steam, open the properties of the game, then Installed Files, and verify the game files. Then open this again.")
    for name, (backup, mark) in ORIGINALS.items():
        path, backup = real(game, name), real(game, backup)
        # A game update can bring a newer original.
        if path.exists() and (first if mark is None else not ours(path, mark)):
            backup.parent.mkdir(parents=True, exist_ok=True)
            part = backup.with_name(backup.name + ".part")
            shutil.copy2(path, part)
            part.replace(backup)


def unpack(archive, folder):
    with zipfile.ZipFile(archive) as file:
        for one in file.infolist():
            # The mod is packed on Windows, with backslashes.
            name = one.filename.replace("\\", "/")
            if name.endswith("/"):
                continue
            if name.startswith("/") or ".." in Path(name).parts:
                raise Stop(f"The download contains a file with a wrong name: {name}")
            path = real(folder, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            with file.open(one) as source, open(part, "wb") as target:
                shutil.copyfileobj(source, target)
            part.replace(path)


def clear_cache(documents):
    """The game keeps the list of its expansions and mods there, and does not notice changes."""
    cache = real(documents, "cache")
    for path in cache.glob("*") if cache.is_dir() else ():
        if path.is_file():
            path.unlink()


def install(game, documents, starting=False):
    others = [name for name in OTHER_MODS if real(game, f"{DLC}/{name}").exists()]
    if others:
        raise Stop(f"The game has other mods that this setup does not support: {', '.join(others)}. "
                   f"Remove these folders from {real(game, DLC)}, then open this again.")
    with tempfile.TemporaryDirectory(prefix="civ5-access-") as work:
        fetch(RELEASE + "loadstone-release.json", work + "/release")
        release = json.loads(Path(work, "release").read_text())
        version = str(release["version"])
        parts = {one["id"]: one for one in release["artifacts"] if one.get("id") in PARTS}
        if set(parts) != set(PARTS) or release["manifestVersion"] != 2:
            raise Stop(f"Civ V Access {version} is built differently from the versions this setup knows. Update your system, then open this again.")
        have = Path(real(game, MOD), "serrebios-version")
        if (have.exists() and have.read_text().strip() == version
                and all(ours(real(game, name), mark) for name, (_, mark) in ORIGINALS.items() if mark)):
            return
        print(f"Downloading Civ V Access {version}, about 110 MB.")
        for name, one in parts.items():
            fetch(f"{RELEASE.replace('latest/download', 'download/v' + version)}{one['file']}", f"{work}/{name}", one["sha256"])
        if not starting and running():
            raise Stop("Civilization V is running. Close it, then open this again.")
        print("Installing.")
        keep_originals(game)
        shutil.rmtree(real(game, MOD), ignore_errors=True)
        for name, folder in PARTS.items():
            unpack(f"{work}/{name}", real(game, folder))
        clear_cache(documents)
        # Last, so that an interrupted installation is repeated.
        Path(real(game, MOD), "serrebios-version").write_text(version + "\n")
    print(f"Civ V Access {version} is installed.")


def remove(game, documents):
    if running():
        raise Stop("Civilization V is running. Close it, then try again.")
    for name, (backup, mark) in ORIGINALS.items():
        path, backup = real(game, name), real(game, backup)
        if backup.exists() and not ours(backup, mark):
            backup.replace(path)
        elif mark is None and real(game, MOD + "/serrebios-version").exists():
            path.unlink(missing_ok=True)  # the game did not have this film
    for name in ("Tolk.dll", "SAAPI32.dll", "dolapi32.dll", "nvdaControllerClient32.dll", "BoyCtrl.dll", "boyctrl.ini",
                 "ZDSRAPI.dll", "ZDSRAPI.ini", "proxy_debug.log"):
        real(game, name).unlink(missing_ok=True)
    for name in (MOD, BACKUP):
        shutil.rmtree(real(game, name), ignore_errors=True)
    clear_cache(documents)
    print("Civ V Access is removed. The game stays. To play it without the mod, clear the launch options in its properties in Steam.")


def run(command):
    """Steam starts the game with this. A problem with the update must not keep an installed mod from starting."""
    try:
        game, documents = folders(steam_game.manifest(APP)[0])
        check(game)
        install(game, documents, starting=True)
    except (Stop, OSError, ValueError, TypeError) as problem:
        subprocess.run(["notify-send", "-a", "Civilization V Access", "The mod was not updated", str(problem)], check=False)
    os.execvp(command[0], command)


def setup():
    if "rd.live.image" in Path("/proc/cmdline").read_text():
        raise Stop("This needs an installed system, not the live session.")
    steam_game.sign_in()
    steam_game.configure(APP, "proton_experimental", "civ5-access run")
    steam_game.request(APP, "Sid Meier's Civilization V", 20)
    apps = steam_game.wait(APP, "Steam has not begun the download yet. If this stays so, check in Steam that your account owns Civilization V.")
    game, documents = folders(apps)
    check(game)
    steam_game.finish_install(APP)
    install(game, documents)
    print("Civilization V starts. Shift+Slash lists the keys in the game.")
    steam_game.start("-applaunch", APP)


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "setup"
    if command == "run" and len(sys.argv) > 2:
        run(sys.argv[2:])
    if command not in ("setup", "remove"):
        raise Stop("Usage: civ5-access [setup | remove]")
    if os.getuid() == 0:
        raise Stop("Run this as yourself, not as root.")
    if command == "setup":
        return setup()
    if not steam_game.manifest(APP):
        raise Stop("Civilization V is not installed in Steam.")
    remove(*folders(steam_game.manifest(APP)[0]))


if __name__ == "__main__":
    try:
        main()
    except Stop as problem:
        sys.exit(str(problem))
    except OSError as problem:
        sys.exit(f"The setup stopped: {problem}\nOpen this again to repeat it.")
