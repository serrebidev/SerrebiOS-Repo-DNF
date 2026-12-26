#!/usr/bin/python3
"""Give a Unity game from Steam MelonLoader, which many accessibility mods need to load.

Without arguments it asks which game. Steam then starts the game with: steam-melonloader run %command%. That puts the
newest MelonLoader into the game when it has none. One that is there stays, because some mods need a certain version.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, "/usr/libexec/serrebios-steam")
import steam_game  # noqa: E402
from steam_game import Stop, fetch, get, put, section  # noqa: E402

RELEASE = "https://api.github.com/repos/LavaGang/MelonLoader/releases/latest"
DOTNET = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/6.0/releases.json"
COMMAND = "steam-melonloader run"
LOADERS = ("winhttp.dll", "version.dll")  # what makes the game load MelonLoader: since version 0.7.5, and before


def download(address):
    with urllib.request.urlopen(address, timeout=15) as answer:
        return json.load(answer)


def unity(folder):
    """The folder of the Unity game in this folder, or None. Next to its program, Unity keeps a folder NAME_Data."""
    for pattern in ("*_Data", "*/*_Data", "*/*/*_Data"):
        for data in sorted(folder.glob(pattern)):
            if any((data / one).exists() for one in ("globalgamemanagers", "data.unity3d", "mainData")):
                return data.parent
    return None


def program(folder):
    """The game's Windows program, or None in a version for Linux."""
    return next((one for data in sorted(folder.glob("*_Data"))
                 if (one := data.with_name(data.name.removesuffix("_Data") + ".exe")).is_file()), None)


def bits(exe):
    """x64 or x86, from the header of a Windows program."""
    with open(exe, "rb") as file:
        file.seek(0x3C)
        file.seek(struct.unpack("<I", file.read(4))[0])
        kind = file.read(6)
    if kind not in (b"PE\0\0\x64\x86", b"PE\0\0\x4c\x01"):
        raise Stop(f"{exe.name} is not a Windows program that MelonLoader knows.")
    return "x64" if kind.endswith(b"\x64\x86") else "x86"


def runtime(kind):
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share", "serrebios", f"dotnet-6-{kind}")


def install(folder, exe):
    """Put MelonLoader into the game, if it has none."""
    there = [name for name in LOADERS if (folder / name).exists()]
    if there and (folder / "MelonLoader").is_dir():
        return
    if there:
        raise Stop(f"The game already has a {there[0]} that is not MelonLoader's. Remove that mod, then try again.")
    release, name = download(RELEASE), f"MelonLoader.{bits(exe)}.zip"
    one = next((one for one in release["assets"] if one["name"] == name), None)
    if not one or not (one.get("digest") or "").startswith("sha256:"):
        raise Stop("MelonLoader is published differently from the versions this setup knows. Update your system, then try again.")
    print(f"Downloading MelonLoader {release['tag_name']}, about {one['size'] // 1000000} MB.", flush=True)
    with tempfile.TemporaryDirectory(prefix="serrebios-mod-", dir=folder) as work:
        fetch(one["browser_download_url"], work + "/zip", one["digest"].removeprefix("sha256:"))
        with zipfile.ZipFile(work + "/zip") as file:
            file.extractall(work + "/new")
        new = Path(work, "new")
        if not any((new / name).is_file() for name in LOADERS) or not (new / "MelonLoader").is_dir():
            raise Stop("MelonLoader is built differently from the versions this setup knows. Update your system, then try again.")
        shutil.copytree(new / "MelonLoader", folder / "MelonLoader", dirs_exist_ok=True)
        for library in sorted(new.glob("*.dll"), key=lambda one: one.name in LOADERS):  # these last
            library.replace(folder / library.name)
    (folder / "Mods").mkdir(exist_ok=True)


def dotnet(kind):
    """Microsoft's .NET 6, which MelonLoader needs in newer Unity games. Only the player can agree to Microsoft's terms."""
    target = runtime(kind)
    if (target / "host/fxr").is_dir():
        return
    data = download(DOTNET)
    release = next(one for one in data["releases"] if one["release-version"] == data["latest-release"])
    one = next(one for one in release["runtime"]["files"] if one["rid"] == f"win-{kind}" and one["name"].endswith(".zip"))
    print("For this game, MelonLoader needs .NET 6 from Microsoft, about 30 MB. It is free, and comes from Microsoft's own server. "
          "Microsoft no longer updates .NET 6, but MelonLoader needs this version. "
          "Its terms are at https://dotnet.microsoft.com/dotnet_library_license.htm", flush=True)
    if input("Type y and press Enter to agree and download it: ").strip().lower() not in ("y", "yes"):
        raise Stop("Without .NET, mods do not load in this game. Open this again if you change your mind.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dotnet-", dir=target.parent) as work:
        fetch(one["url"], work + "/zip")
        with open(work + "/zip", "rb") as file:
            if hashlib.file_digest(file, "sha512").hexdigest() != one["hash"].lower():
                raise Stop("A download is damaged. Open this again to repeat it.")
        with zipfile.ZipFile(work + "/zip") as file:
            file.extractall(work + "/new")
        shutil.rmtree(target, ignore_errors=True)
        Path(work, "new").replace(target)


def run(command):
    """Steam starts the game with this. A problem with MelonLoader must not keep the game from starting."""
    os.environ["WINEDLLOVERRIDES"] = ";".join(filter(None, (os.environ.get("WINEDLLOVERRIDES"), "winhttp,version=n,b")))
    try:
        found = steam_game.manifest(os.environ.get("SteamAppId", ""))
        folder = found and unity(found[0] / "common" / get(found[1], "installdir"))
        exe = folder and program(folder)
        if not exe:
            raise Stop("Steam has the Linux version of the game. In its properties in Steam, choose Proton under Compatibility.")
        install(folder, exe)
        if runtime(bits(exe)).is_dir():
            os.environ["DOTNET_ROOT"] = "Z:" + str(runtime(bits(exe))).replace("/", "\\")
    except (Stop, OSError, ValueError, LookupError, zipfile.BadZipFile) as problem:
        steam_game.notify("MelonLoader", "MelonLoader is not ready", problem)
    # Its console window would take the keyboard from the game.
    os.execvp(command[0], [*command, "--melonloader.hideconsole"])


def games():
    """The installed Unity games: Steam's number, name and folder."""
    found = {}
    for apps in steam_game.libraries():
        for path in apps.glob("appmanifest_*.acf"):
            app = path.stem.removeprefix("appmanifest_")
            one = steam_game.manifest(app)
            if one and (folder := unity(one[0] / "common" / get(one[1], "installdir"))):
                found[app] = (get(one[1], "name") or app, folder)
    return sorted(((app, *rest) for app, rest in found.items()), key=lambda one: one[1].lower())


def choose(wanted):
    everything = games()
    if not everything:
        raise Stop("Steam has no installed Unity game. MelonLoader works only with those. Install the game in Steam first.")
    fitting = [one for one in everything if wanted == one[0] or wanted.lower() in one[1].lower()]
    if wanted and len(fitting) == 1:
        return fitting[0]
    if not fitting:
        raise Stop(f"No installed Unity game is called {wanted}.")
    print("Your Unity games:")
    for number, one in enumerate(fitting, 1):
        print(f"{number}. {one[1]}")
    answer = input("Type the number of the game and press Enter: ").strip()
    if not re.fullmatch("[0-9]+", answer) or not 1 <= int(answer) <= len(fitting):
        raise Stop("No game was chosen. Nothing was changed.")
    return fitting[int(answer) - 1]


def setup(wanted):
    app, name, folder = choose(wanted)
    exe = program(folder)
    if (folder / "GameAssembly.dll").exists() or (folder / "GameAssembly.so").exists():
        dotnet(bits(exe) if exe else "x64")
    steam_game.configure(app, "proton_experimental", COMMAND)
    if exe:
        install(folder, exe)
        print(f"{name} has MelonLoader now.")
    else:
        print(f"{name} was the Linux version. Steam downloads the Windows version before the next start, and MelonLoader comes with that start.")
    (folder / "Mods").mkdir(exist_ok=True)
    print("Most mods go into the folder Mods of the game. Files such as Tolk.dll go beside the game's program. The guide of your mod says what goes where. "
          "The game's folder opens now. The first start with MelonLoader can take a few minutes.", flush=True)
    subprocess.Popen(["xdg-open", str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def without(options):
    """Launch options that start the game without this command, and keep what the player has there."""
    left = re.sub(rf"(?<!\S){COMMAND}\s+", "", options).strip()
    return "" if left == "%command%" else left


def remove(wanted):
    app, name, folder = choose(wanted)

    def edit(pairs):
        game = section(pairs, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", app)
        put(game, "LaunchOptions", without(get(game, "LaunchOptions")))

    steam_game.stop()
    if steam_game.account():
        steam_game.change(steam_game.account(), edit)
    if (folder / "MelonLoader").is_dir():
        for library in (*LOADERS, "dobby.dll"):
            (folder / library).unlink(missing_ok=True)
        shutil.rmtree(folder / "MelonLoader")
    print(f"MelonLoader is removed from {name}. Your mods stay in the folder Mods, and do nothing without it.")


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["run"] and len(arguments) > 1:
        run(arguments[1:])
    if os.getuid() == 0:
        raise Stop("Run this as yourself, not as root.")
    if arguments[:1] == ["remove"]:
        return remove(" ".join(arguments[1:]))
    if arguments[:1] and arguments[0].startswith("-"):
        raise Stop("Usage: steam-melonloader [name of the game], or steam-melonloader remove [name of the game]")
    if "rd.live.image" in Path("/proc/cmdline").read_text():
        raise Stop("This needs an installed system, not the live session.")
    steam_game.sign_in()
    return setup(" ".join(arguments))


if __name__ == "__main__":
    try:
        main()
    except Stop as problem:
        sys.exit(str(problem))
    except (OSError, ValueError, LookupError, EOFError, zipfile.BadZipFile) as problem:
        sys.exit(f"The setup stopped: {problem}\nOpen this again to repeat it.")
