#!/usr/bin/python3
"""Play Steam games and standalone PC ports with their accessibility mods: each game in GAMES has a command of its own, a link to this file.

Without arguments it does everything that is still missing, and starts the game: Steam's settings for the game, its
download and the mod. Steam starts the game with: COMMAND run %command%. That also updates the mod.
The mods speak through Prism, and serrebios-prism-bridge connects that to the screen reader.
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
from steam_game import Stop, fetch  # noqa: E402

# app, folder and gigabytes are Steam's. mod is a GitHub repository, whose newest release counts, also a test version,
# or the address of Access Delicious's own update file. has is a file that only the installed mod has. dll is the library that
# loads the mod, which Wine would replace with its own. installer is for a mod with a setup program: its options.
# put says which part of the zip goes to which folder of the game, instead of everything to the game's own folder.
# start is the program that Steam starts instead of exe, a launcher that nobody can use without sight.
# cpp is for a mod that crashes with the Visual C++ library that the game brings.
DELICIOUS = {"gigabytes": 4, "zip": r"\.zip$", "has": "data.win.orig", "installer": ("--cli", "--install", "--no-update-check")}
GAMES = {
    "csd1-access": {"title": "Cook, Serve, Delicious!", "app": "247020", "folder": "CookServeDelicious", "exe": "CSDSteamBuild.exe",
                    "mod": "https://rubbermagpie.com/m/7c3bce97619a39dc", **DELICIOUS},
    "csd2-access": {"title": "Cook, Serve, Delicious! 2!!", "app": "386620", "folder": "CookServeDelicious2", "exe": "CSD2.exe",
                    "mod": "https://rubbermagpie.com/m/211847bf379a12aa", **DELICIOUS},
    "csd3-access": {"title": "Cook, Serve, Delicious! 3?!", "app": "1000030", "folder": "CookServeDelicious3", "exe": "CSD3.exe",
                    "mod": "https://rubbermagpie.com/m/d07c2690336bcb96", **DELICIOUS},
    "ki-access": {"title": "Killer Instinct", "app": "577940", "folder": "Killer Instinct", "gigabytes": 60,
                  "mod": "skluttrell/killer-instinct-accessibility-mod", "zip": r"\.zip$", "has": "dinput8.dll",
                  "keep": ("kiaccess/kiaccess.ini",), "dll": "dinput8"},
    "kakarot-access": {"title": "Dragon Ball Z: Kakarot", "app": "851850", "folder": "DRAGON BALL Z KAKAROT", "gigabytes": 75, "exe": "AT.exe",
                       "mod": "Ali-Bueno/dbz-kakarot-access", "zip": r"^KakarotAccess\.zip$", "has": "KakarotAccess/KakarotAccess-Launcher.exe", "cpp": True},
    "sc6-access": {"title": "Soulcalibur VI", "app": "544750", "folder": "SoulcaliburVI", "gigabytes": 30,
                   "mod": "buu420/soul-guide", "zip": r"-Windows\.zip$", "has": "SoulcaliburVI/Binaries/Win64/dinput8.dll", "dll": "dinput8",
                   "dotnet": "SoulcaliburAccess/Reloaded-II/Runtime/dotnet"},
    "hogwarts-access": {"title": "Hogwarts Legacy", "app": "990080", "folder": "Hogwarts Legacy", "gigabytes": 90, "exe": "HogwartsLegacy.exe",
                        "mod": "matalvernaz/wandsong", "zip": r"^Wandsong-.*\.zip$", "has": "Phoenix/Binaries/Win64/dwmapi.dll", "dll": "dwmapi", "cpp": True,
                        "installer": ("--install", "--offline")},
    "ff10-access": {"title": "Final Fantasy X", "app": "359870", "folder": "FINAL FANTASY FFX&FFX-2 HD Remaster", "gigabytes": 45,
                    "exe": "FFX&X-2_LAUNCHER.exe", "start": "FFX.exe", "mod": "bladestorm360/FFX-X2-Screen-Reader", "zip": r"-payload\.zip$",
                    "put": {"install/": "", "PrismRuntime/": "PrismRuntime/"}, "has": "dinput8.dll", "dll": "dinput8"},
    "ff12-access": {"title": "Final Fantasy XII The Zodiac Age", "app": "595520", "folder": "FINAL FANTASY XII THE ZODIAC AGE", "gigabytes": 40,
                    "mod": "bladestorm360/FFXII-Screen-Reader", "zip": r"\.zip$", "put": {"": "x64/"}, "has": "x64/dinput8.dll", "dll": "dinput8",
                    "cpp": True},
    "ff-resonance-access": {"title": "Final Fantasy Resonance", "app": "3259780", "folder": "FINAL FANTASY RESONANCE", "gigabytes": 18,
                            "mod": "derbruedi/ffrs-accessibility", "zip": r"^FFRSAccess\.zip$",
                            "put": {"FFRSAccess/dateien/Win64/": "FFRS/Binaries/Win64/"}, "has": "FFRS/Binaries/Win64/dwmapi.dll", "dll": "dwmapi", "cpp": True,
                            "keep": ("FFRS/Binaries/Win64/ue4ss/UE4SS-settings.ini", "FFRS/Binaries/Win64/ue4ss/Mods/mods.txt"),
                            "write": {"FFRS/Binaries/Win64/ue4ss/Mods/FFRSAccess/enabled.txt": ""}},
    "ff7-access": {"title": "Final Fantasy VII", "app": "3837340", "folder": "FINAL FANTASY VII Steam Edition", "gigabytes": 6,
                   "exe": "FFVII_LAUNCHER.exe", "start": "ff7/workingdir/ff7_en.exe",
                   "mod": "skluttrell/Final_Fantasy_VII_Accessibility", "zip": r"\.zip$", "put": {"*/": "ff7/workingdir/"},
                   "has": "ff7/workingdir/version.dll", "dll": "version", "keep": ("ff7/workingdir/ffvii_accessibility.cfg",),
                   "copy": {"ff7/workingdir/ff7_en.exe": "ff7/resources/ff7_1.02/ff7_en",
                            "ff7/workingdir/data/kernel/windows.bin": "ff7/workingdir/data/lang-ja/kernel/window.bin"},
                   "write": {"ff7/workingdir/steam_appid.txt": "3837340"},
                   # The game's new graphics driver, which the mod works with.
                   "needs": {"title": "Final Fantasy VII's graphics", "mod": "julianxhokaxhiu/FFNx", "zip": r"^FFNx-Steam-.*\.zip$",
                             "put": {"": "ff7/workingdir/"}, "has": "ff7/workingdir/FFNx_steam_api.dll", "keep": ("ff7/workingdir/FFNx.toml",),
                             "record": "serrebios-ffnx.json"}},
    # The edition of 2013. Its mod speaks only through Windows' own voice.
    "ff8-access": {"title": "Final Fantasy VIII", "app": "39150", "folder": "FINAL FANTASY VIII", "gigabytes": 6,
                   "exe": "FF8_Launcher.exe", "start": "FF8_EN.exe",
                   "mod": "ampage87/FFVIII-Accessibility-Mod", "zip": r"^dinput8\.dll$", "has": "dinput8.dll", "dll": "dinput8", "cpp": True,
                   # A folder where the mod wants to write its NVDA library. With it, Linda would say half of the texts twice.
                   "voice": "ff8a11y/nvdaControllerClient.dll",
                   "needs": {"title": "Final Fantasy VIII's graphics", "mod": "julianxhokaxhiu/FFNx", "zip": r"^FFNx-Steam-.*\.zip$",
                             "has": "FFNx_steam_api.dll", "keep": ("FFNx.toml",), "record": "serrebios-ffnx.json"}},
}
# One mod for all six.
for number, (roman, app) in enumerate((("", "1173770"), (" II", "1173780"), (" III", "1173790"), (" IV", "1173800"), (" V", "1173810"), (" VI", "1173820")), 1):
    GAMES[f"ff{number}-access"] = {"title": f"Final Fantasy{roman or ' I'} Pixel Remaster", "app": app, "folder": f"FINAL FANTASY{roman} PR", "gigabytes": 2,
                                   "mod": "bladestorm360/FFPRCore-Screen-Reader", "zip": r"Core\.Screen\.Reader.*\.zip$", "put": {"*/": ""},
                                   "has": "hid.dll", "dll": "hid"}
# Only the mod archives. The players supply the Windows ports and their own game data.
PORTS = {
    "mk9-access": {"title": "Mortal Kombat 9 (Lauta)", "exe": "mk9.exe", "mod": "BlindChallengerX/MK9Access",
                   "zip": r"^MK9Access-[\d.]+\.zip$", "has": "plugins/mk9access.dll"},
    "sc2-access": {"title": "Soulcalibur II Recomp", "exe": "soulcalibur2.exe", "mod": "BlindChallengerX/SoulcaliburIIAccess",
                   "zip": r"^SoulcaliburIIAccess\.zip$", "has": "Play Soulcalibur Access.exe"},
    "sc3-access": {"title": "Soulcalibur III Recomp", "exe": "SC3 Launcher.exe", "mod": "Bartholomue/Soul-Calibur-3-Access",
                   "zip": r"^SoulCalibur3Access-[\d.]+\.zip$", "has": "Play SC3 Access.exe", "put": {"SoulCalibur3Access/": ""}},
}
for number in (1, 3):
    PORTS[f"budokai{number}-access"] = {
        "title": f"Dragon Ball Z Budokai {number} HD", "exe": f"dbz{number}.exe", "mod": "BlindChallengerX/BudokaiAccess",
        "zip": rf"^Budokai{number}Access\.zip$", "has": f"Play Budokai {number} Access.exe",
    }
for name, game in PORTS.items():
    game["record"] = f"serrebios-{name}.json"
GAMES.update(PORTS)

DOTNET = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/9.0/releases.json"
RECORD = "serrebios-mod.json"  # in the game's folder: the mod's version and files
ORIGINAL = ".serrebios-original"  # the game's own file that a mod replaces
# Windows' class for a voice. serrebios-prism-bridge has one that speaks through Linda, and serrebios-steam puts it into the search path.
VOICE = r"HKLM\Software\Classes\CLSID\{96749377-3391-11D2-9EE3-00C04F797396}\InprocServer32"


def download(address):
    with urllib.request.urlopen(address, timeout=15) as answer:
        return json.load(answer)


def newest(game):
    """The version, address, checksum and size of the newest mod."""
    if "://" in game["mod"]:
        one = download(game["mod"])
        return str(one["version"]), one["url"], one["sha256"], one["size"]
    releases = download(f"https://api.github.com/repos/{game['mod']}/releases?per_page=10")
    release, one = next(((release, one) for release in releases for one in release["assets"] if re.search(game["zip"], one["name"])), (None, None))
    if not one or not (one.get("digest") or "").startswith("sha256:"):
        raise Stop(f"The mod for {game['title']} is published differently from the versions this setup knows. Update your system, then open this again.")
    return str(release["tag_name"]), one["browser_download_url"], one["digest"].removeprefix("sha256:"), one["size"]


def record(folder, name=RECORD):
    try:
        return json.loads((folder / name).read_text())
    except (OSError, ValueError):
        return {}


def unpack(game, folder, work):
    """Download the newest mod to work. Returns its version, or None if the game has it."""
    version, address, digest, size = newest(game)
    if record(folder, game.get("record", RECORD)).get("version") == version and (folder / game["has"]).exists():
        return None
    print(f"Downloading the mod for {game['title']}, version {version}, about {max(size // 1000000, 1)} MB.", flush=True)
    fetch(address, work + "/zip", digest.lower())
    if address.lower().endswith(".dll"):
        Path(work, "new").mkdir()
        Path(work, "zip").rename(Path(work, "new", game["has"]))
        return version
    with zipfile.ZipFile(work + "/zip") as file:
        for one in file.infolist():
            one.filename = one.filename.replace("\\", "/")  # Killer Instinct's has Windows paths
            file.extract(one, work + "/new")
    return version


def places(game, names):
    """Where the zip's files go in the game's folder. In put, */ is a folder with any name; what put does not name stays out."""
    found = {}
    for name in names:
        for start, target in game.get("put", {"": ""}).items():
            start = name.split("/")[0] + "/" if start == "*/" and "/" in name else start
            if name.startswith(start):
                found[target + name.removeprefix(start)] = name
                break
    return found


def install(game, folder):
    """Copy the newest mod into the game's folder. The files of the mod before it go, the player's settings stay."""
    if "needs" in game:
        install(game["needs"], folder)
    install_one(game, folder)
    for target, source in game.get("copy", {}).items():
        if not (folder / source).is_file():
            raise Stop(f"{game['title']} is built differently from the version this setup knows. Update your system, then open this again.")
        if not (folder / target).is_file() or (folder / target).read_bytes() != (folder / source).read_bytes():
            (folder / target).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / source, folder / target)
    for target, text in game.get("write", {}).items():
        (folder / target).write_text(text)


def install_one(game, folder):
    with tempfile.TemporaryDirectory(prefix="serrebios-mod-", dir=folder) as work:
        version = unpack(game, folder, work)
        if not version:
            return
        new, note = Path(work, "new"), folder / game.get("record", RECORD)
        old = record(folder, note.name).get("files", [])
        source = places(game, [path.relative_to(new).as_posix() for path in new.rglob("*") if path.is_file()])
        files = list(source)
        if game["has"] not in files:
            raise Stop(f"The mod for {game['title']} is built differently from the versions this setup knows. Update your system, then open this again.")
        if (folder / game["has"]).exists() and game["has"] not in old:
            raise Stop(f"{game['title']} already has a mod that this setup did not install: {game['has']}. Remove that mod, then open this again.")
        files = [name for name in files if name not in game.get("keep", ()) or not (folder / name).exists()]
        # Without a version, so that a copy that stops halfway is repeated, and its files are known.
        note.write_text(json.dumps({"files": sorted({*old, *files})}))
        for name in set(old) - set(files) - set(game.get("keep", ())):
            (folder / name).unlink(missing_ok=True)
        for name in files:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            if name not in old and (folder / name).is_file() and not (folder / (name + ORIGINAL)).exists():
                (folder / name).rename(folder / (name + ORIGINAL))
            (new / source[name]).replace(folder / name)
        note.write_text(json.dumps({"version": version, "files": files}))
    print(f"The mod for {game['title']} is installed.", flush=True)


def patched(game, folder):
    """What the installer changed in the game itself, to notice that an update of the game undid it."""
    if game["has"] != "data.win.orig":
        return None
    data = (folder / "data.win").stat()
    return [data.st_size, data.st_mtime_ns]


def patch(game, folder, command, at):
    """Run the mod's setup program in the game's own Proton. Access Delicious's changes the game's data.win, so an update of the game undoes it."""
    with tempfile.TemporaryDirectory(prefix="serrebios-mod-", dir=folder) as work:
        if record(folder).get("data") != patched(game, folder):
            (folder / RECORD).unlink(missing_ok=True)
        version = unpack(game, folder, work)
        if not version:
            return
        installer = next((one for one in Path(work, "new").rglob("*.exe") if re.search("(Installer|Setup)[.]exe$", one.name)), None)
        if not installer:
            raise Stop(f"The mod for {game['title']} is built differently from the versions this setup knows. Update your system.")
        # Without cmd.exe it never ends. Its folder is the working directory, because cmd.exe misreads a command that starts with a quote.
        done = subprocess.run([*command[:at], "cmd.exe", "/c", installer.name, *game["installer"], "--game", windows(folder)],
                              env={**os.environ, "WANDSONG_SETUP_QUIET": "1"}, cwd=installer.parent, stdin=subprocess.DEVNULL, timeout=600, check=False)
        if done.returncode or not (folder / game["has"]).exists():
            raise Stop("The mod's setup program could not change the game. In Steam, open the game's properties, Installed Files, and verify them. Then start the game again.")
        (folder / RECORD).write_text(json.dumps({"version": version, "data": patched(game, folder)}))


def windows(path):
    return "Z:" + str(path).replace("/", "\\")


def dotnet(folder, target):
    """Microsoft's .NET, which Soul Guide needs. Only the player can agree to Microsoft's terms, so this asks."""
    target = folder / target
    if (target / "host/fxr").is_dir():
        return
    data = download(DOTNET)
    release = next(one for one in data["releases"] if one["release-version"] == data["latest-release"])
    print("The mod needs .NET 9 from Microsoft, about 80 MB. It is free, and comes from Microsoft's own server. "
          "Its terms are at https://dotnet.microsoft.com/dotnet_library_license.htm", flush=True)
    if input("Type y and press Enter to agree and download it: ").strip().lower() not in ("y", "yes"):
        raise Stop("Without .NET the mod does not start. Open this again if you change your mind.")
    with tempfile.TemporaryDirectory(prefix="serrebios-dotnet-", dir=folder) as work:
        for part in ("runtime", "windowsdesktop"):
            one = next(one for one in release[part]["files"] if one["rid"] == "win-x64" and one["name"].endswith(".zip"))
            fetch(one["url"], work + "/zip")
            with open(work + "/zip", "rb") as file:
                if hashlib.file_digest(file, "sha512").hexdigest() != one["hash"].lower():
                    raise Stop("A download is damaged. Open this again to repeat it.")
            with zipfile.ZipFile(work + "/zip") as file:
                file.extractall(work + "/new")
        target.parent.mkdir(parents=True, exist_ok=True)
        Path(work, "new").replace(target)


def voice(game, command, at):
    """Have Linda speak what the game says with Windows' own voice. A new Proton puts Wine's voice back, so this repeats it then."""
    prefix, proton = Path(os.environ["STEAM_COMPAT_DATA_PATH"]), Path(command[at - 2]).with_name("version")
    done = prefix / "serrebios-voice"
    now = proton.read_text()
    if done.exists() and done.read_text() == now:
        return
    if subprocess.run([*command[:at], "cmd.exe", "/c", "reg", "add", VOICE, "/ve", "/d", "linda-sapi.dll", "/f", "/reg:32"],
                      stdin=subprocess.DEVNULL, timeout=300, check=False).returncode:
        raise Stop("Linda could not be connected to the game's voice. Start the game again.")
    (prefix / "pfx/drive_c/users/steamuser/AppData/Local/Temp" / game["voice"]).mkdir(parents=True, exist_ok=True)
    done.write_text(now)


def place(game, command):
    """Where the command has the game's program, or None."""
    return next((at for at, one in enumerate(command) if one.lower().endswith("/" + game["exe"].lower())), None) if "exe" in game else None


def update(game, folder, command):
    at = place(game, command)
    if "installer" not in game:
        if "voice" in game and at is not None:
            voice(game, command, at)  # first, because it works without internet
        install(game, folder)
    elif at is not None:
        patch(game, folder, command, at)


def with_mod(game, folder, command):
    """The command that starts the game with its mod. Kakarot's has a program that starts the game, and refuses the game's launch options."""
    at = place(game, command)
    if at is not None and "start" in game and (folder / game["start"]).is_file():
        os.chdir((folder / game["start"]).parent)
        return [*command[:at], str(folder / game["start"])]
    if at is None or not game["has"].endswith(".exe") or not (folder / game["has"]).exists():
        return command
    return [*command[:at], str(folder / game["has"]), "--no-update-check", "--steam", windows(command[at])]


def run(name, command):
    """Steam starts the game with this. A problem with the mod must not keep the game from starting."""
    game = GAMES[name]
    # The mod's library, not Wine's own. For Visual C++ it is Wine's own: Microsoft's from before 2024, which games install,
    # crashes when a newer program locks a mutex.
    libraries = (os.environ.get("WINEDLLOVERRIDES"), "dll" in game and f"{game['dll']}=n,b", "cpp" in game and "msvcp140,msvcp140_1,msvcp140_2=b")
    if any(libraries):
        os.environ["WINEDLLOVERRIDES"] = ";".join(filter(None, libraries))
    if found := steam_game.manifest(game["app"]):
        folder = found[0] / "common" / game["folder"]
        try:
            update(game, folder, command)
        except (Stop, OSError, ValueError, LookupError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as problem:
            steam_game.notify(game["title"], "The mod was not updated", problem)
        command = with_mod(game, folder, command)
    os.execvp(command[0], command)


def setup(name):
    game = GAMES[name]
    if "rd.live.image" in Path("/proc/cmdline").read_text():
        raise Stop("This needs an installed system, not the live session.")
    steam_game.sign_in()
    steam_game.configure(game["app"], "proton_experimental", f"{name} run")
    steam_game.request(game["app"], game["folder"], game["gigabytes"])
    apps = steam_game.wait(game["app"], f"Steam has not begun the download yet. If this stays so, check in Steam that your account owns {game['title']}.")
    steam_game.finish_install(game["app"])
    folder = apps / "common" / game["folder"]
    if "installer" in game:
        print("The mod is installed now, when the game starts. The first time, this takes a minute or two.", flush=True)
    else:
        install(game, folder)
    if "dotnet" in game:
        dotnet(folder, game["dotnet"])
    print(f"{game['title']} starts.", flush=True)
    steam_game.start("-applaunch", game["app"])


def remove(name):
    game = GAMES[name]
    if steam_game.active(game["app"]):
        raise Stop(f"{game['title']} is running. Close it, then try again.")
    if found := steam_game.manifest(game["app"]):
        folder = found[0] / "common" / game["folder"]
        for name in (RECORD, game.get("needs", {}).get("record", RECORD)):
            for one in record(folder, name).get("files", []):
                (folder / one).unlink(missing_ok=True)
                if (folder / (one + ORIGINAL)).exists():
                    (folder / (one + ORIGINAL)).rename(folder / one)
        for one in (*game.get("copy", ()), *game.get("write", ())):
            (folder / one).unlink(missing_ok=True)
        if "needs" in game:
            (folder / game["needs"]["record"]).unlink(missing_ok=True)
        if game["has"] != "data.win.orig" and "installer" in game:
            (folder / game["has"]).unlink(missing_ok=True)  # without it the game does not load the rest
        elif "installer" in game and record(folder).get("data") == patched(game, folder):
            (folder / game["has"]).replace(folder / "data.win")
        (folder / RECORD).unlink(missing_ok=True)
    print(f"The mod is removed. The game stays. To play it without this setup, clear the launch options of {game['title']} in its properties in Steam.")


def sc2_recovery(folder):
    player = folder / "user/Soulcalibur II"
    saves, log = player / "saves", player / "logs/game.log"
    if not saves.is_dir() or not log.is_file() or saves.resolve() != saves:
        return
    with log.open("rb") as stream:
        stream.seek(max(0, log.stat().st_size - 4096))
        if b"save:journal-unreadable" not in stream.read():
            return
    print("Soulcalibur II could not open its saves. Close all copies of the game before continuing.")
    backup = player / "saves.before-recovery"
    if backup.exists() or backup.is_symlink():
        print(f"Your previous saves are in {backup}. Leaving both folders alone.")
        return
    if input("Type YES to rename saves to saves.before-recovery and start with no progress, or press Enter to retry unchanged: ") == "YES":
        saves.rename(backup)
        print(f"Saved the complete folder in {backup}.", flush=True)


def port(name, arguments):
    game = PORTS[name]
    saved = Path.home() / ".config/serrebios" / name
    folder = Path(saved.read_text()) if saved.is_file() else Path.home() / "Games" / name
    if arguments or not (folder / game["exe"]).is_file():
        path = arguments[0] if arguments else input(f"Enter the folder of {game['title']} containing {game['exe']}: ")
        if not path.strip():
            raise Stop("No game folder selected.")
        folder = Path(path.strip().strip('"')).expanduser().resolve()
        if folder.is_file() and folder.name == game["exe"]:
            folder = folder.parent
    if not (folder / game["exe"]).is_file():
        raise Stop(f"Could not find {game['exe']} in {folder}. Supply the Windows PC port first.")
    if name == "sc2-access" and not (folder / "soulcalibur2-launcher.exe").is_file():
        raise Stop("The Windows port is incomplete. Extract the full Soulcalibur2Recomp folder including soulcalibur2-launcher.exe.")
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(str(folder))
    if name == "sc2-access":
        sc2_recovery(folder)
    # Keep an existing manual installation under its own updater's control.
    manual = (name == "sc2-access" and not (folder / game["record"]).exists()
              and (folder / game["has"]).is_file() and (folder / "SC2Access/SC2Access.dll").is_file())
    if not manual:
        try:
            install(game, folder)
        except (Stop, OSError, ValueError, LookupError, zipfile.BadZipFile) as problem:
            if not record(folder, game["record"]).get("version") or not (folder / game["has"]).is_file():
                raise
            print(f"Using the installed mod. Update failed: {problem}", flush=True)

    os.chdir(folder)
    os.environ["GAMEID"] = "umu-" + name
    launcher, options = game["has"], []
    if name == "mk9-access":
        # The upstream .cmd needs PowerShell. Pass its plugin and save options directly to Lauta.
        launcher = game["exe"]
        os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
        options = ["--mk9_plugins=true", "--user_data_root=" + windows(folder / "saves")]
        if not (folder / "mk9.toml").exists():
            (folder / "mk9.toml").write_text('user_language = "1"\nmk9_online_language = "en"\nmk9_first_run_done = true\n')
        if not any((folder / sub / "default.xex").is_file() or (folder / sub).with_suffix(".nxpack").is_file()
                   for sub in ("game_root", "assets/game_root")) and "game_data_root" not in (folder / "mk9.toml").read_text():
            path = input("Enter your Xbox 360 disc image or extracted game folder, or press Enter for the port's setup: ").strip().strip('"')
            if path:
                data = Path(path).expanduser().resolve()
                if not data.exists():
                    raise Stop(f"Cannot find {data}.")
                os.environ["MK9_TEST_INSTALL"] = windows(data)
    elif name in ("sc2-access", "sc3-access"):
        options = [] if manual else ["--no-update"]
        if name == "sc2-access":
            # Ask Access for its Direct3D 11 fallback on first setup, avoiding the SDL GPU probe under Proton.
            os.environ.setdefault("SC2ACCESS_FAKE_NO_GPU", "1")
    os.execvp("umu-run", ["umu-run", str(folder / launcher), *options])


def main():
    name, arguments = Path(sys.argv[0]).name, sys.argv[1:]
    if name not in GAMES:
        raise Stop("Start this as one of: " + ", ".join(GAMES))
    if name in PORTS:
        if len(arguments) > 1 or os.getuid() == 0:
            raise Stop(f"Run as yourself: {name} [game folder]")
        return port(name, arguments)
    if arguments[:1] == ["run"] and len(arguments) > 1:
        run(name, arguments[1:])
    if arguments not in ([], ["setup"], ["remove"]):
        raise Stop(f"Usage: {name} [setup | remove]")
    if os.getuid() == 0:
        raise Stop("Run this as yourself, not as root.")
    remove(name) if arguments == ["remove"] else setup(name)


if __name__ == "__main__":
    try:
        main()
    except Stop as problem:
        sys.exit(str(problem))
    except (OSError, ValueError, LookupError, EOFError, zipfile.BadZipFile) as problem:
        sys.exit(f"The setup stopped: {problem}\nOpen this again to repeat it.")
