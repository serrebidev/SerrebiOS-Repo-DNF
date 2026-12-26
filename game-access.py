#!/usr/bin/python3
"""Play games from Steam with their accessibility mods: each game in GAMES has a command of its own, a link to this file.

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
                       "mod": "Ali-Bueno/dbz-kakarot-access", "zip": r"^KakarotAccess\.zip$", "has": "KakarotAccess/KakarotAccess-Launcher.exe"},
    "sc6-access": {"title": "Soulcalibur VI", "app": "544750", "folder": "SoulcaliburVI", "gigabytes": 30,
                   "mod": "buu420/soul-guide", "zip": r"-Windows\.zip$", "has": "SoulcaliburVI/Binaries/Win64/dinput8.dll", "dll": "dinput8",
                   "dotnet": "SoulcaliburAccess/Reloaded-II/Runtime/dotnet"},
    "hogwarts-access": {"title": "Hogwarts Legacy", "app": "990080", "folder": "Hogwarts Legacy", "gigabytes": 90, "exe": "HogwartsLegacy.exe",
                        "mod": "matalvernaz/wandsong", "zip": r"^Wandsong-.*\.zip$", "has": "Phoenix/Binaries/Win64/dwmapi.dll", "dll": "dwmapi",
                        "installer": ("--install", "--offline")},
}
DOTNET = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/9.0/releases.json"
RECORD = "serrebios-mod.json"  # in the game's folder: the mod's version and files


def download(address):
    with urllib.request.urlopen(address, timeout=15) as answer:
        return json.load(answer)


def newest(game):
    """The version, address, checksum and size of the newest mod."""
    if "://" in game["mod"]:
        one = download(game["mod"])
        return str(one["version"]), one["url"], one["sha256"], one["size"]
    release = download(f"https://api.github.com/repos/{game['mod']}/releases?per_page=1")[0]
    one = next((one for one in release["assets"] if re.search(game["zip"], one["name"])), None)
    if not one or not (one.get("digest") or "").startswith("sha256:"):
        raise Stop(f"The mod for {game['title']} is published differently from the versions this setup knows. Update your system, then open this again.")
    return str(release["tag_name"]), one["browser_download_url"], one["digest"].removeprefix("sha256:"), one["size"]


def record(folder):
    try:
        return json.loads((folder / RECORD).read_text())
    except (OSError, ValueError):
        return {}


def unpack(game, folder, work):
    """Download the newest mod to work. Returns its version, or None if the game has it."""
    version, address, digest, size = newest(game)
    if record(folder).get("version") == version and (folder / game["has"]).exists():
        return None
    print(f"Downloading the mod for {game['title']}, version {version}, about {max(size // 1000000, 1)} MB.", flush=True)
    fetch(address, work + "/zip", digest.lower())
    with zipfile.ZipFile(work + "/zip") as file:
        for one in file.infolist():
            one.filename = one.filename.replace("\\", "/")  # Killer Instinct's has Windows paths
            file.extract(one, work + "/new")
    return version


def install(game, folder):
    """Copy the newest mod into the game's folder. The files of the mod before it go, the player's settings stay."""
    with tempfile.TemporaryDirectory(prefix="serrebios-mod-", dir=folder) as work:
        version = unpack(game, folder, work)
        if not version:
            return
        new, old = Path(work, "new"), record(folder).get("files", [])
        files = [path.relative_to(new).as_posix() for path in new.rglob("*") if path.is_file()]
        if game["has"] not in files:
            raise Stop(f"The mod for {game['title']} is built differently from the versions this setup knows. Update your system, then open this again.")
        if (folder / game["has"]).exists() and game["has"] not in old:
            raise Stop(f"{game['title']} already has a mod that this setup did not install: {game['has']}. Remove that mod, then open this again.")
        files = [name for name in files if name not in game.get("keep", ()) or not (folder / name).exists()]
        # Without a version, so that a copy that stops halfway is repeated, and its files are known.
        (folder / RECORD).write_text(json.dumps({"files": sorted({*old, *files})}))
        for name in set(old) - set(files) - set(game.get("keep", ())):
            (folder / name).unlink(missing_ok=True)
        for name in files:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (new / name).replace(folder / name)
        (folder / RECORD).write_text(json.dumps({"version": version, "files": files}))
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


def place(game, command):
    """Where the command has the game's program, or None."""
    return next((at for at, one in enumerate(command) if one.lower().endswith("/" + game["exe"].lower())), None) if "exe" in game else None


def update(game, folder, command):
    at = place(game, command)
    if "installer" not in game:
        install(game, folder)
    elif at is not None:
        patch(game, folder, command, at)


def with_mod(game, folder, command):
    """The command that starts the game with its mod. Kakarot's has a program that starts the game, and refuses the game's launch options."""
    at = place(game, command)
    if at is None or not game["has"].endswith(".exe") or not (folder / game["has"]).exists():
        return command
    return [*command[:at], str(folder / game["has"]), "--no-update-check", "--steam", windows(command[at])]


def run(name, command):
    """Steam starts the game with this. A problem with the mod must not keep the game from starting."""
    game = GAMES[name]
    if "dll" in game:  # the mod's, not Wine's own
        os.environ["WINEDLLOVERRIDES"] = ";".join(filter(None, (os.environ.get("WINEDLLOVERRIDES"), f"{game['dll']}=n,b")))
    if found := steam_game.manifest(game["app"]):
        folder = found[0] / "common" / game["folder"]
        try:
            update(game, folder, command)
        except (Stop, OSError, ValueError, LookupError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as problem:
            subprocess.run(["notify-send", "-a", game["title"], "The mod was not updated", str(problem)], check=False)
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
        for one in record(folder).get("files", []):
            (folder / one).unlink(missing_ok=True)
        if game["has"] != "data.win.orig" and "installer" in game:
            (folder / game["has"]).unlink(missing_ok=True)  # without it the game does not load the rest
        elif "installer" in game and record(folder).get("data") == patched(game, folder):
            (folder / game["has"]).replace(folder / "data.win")
        (folder / RECORD).unlink(missing_ok=True)
    print(f"The mod is removed. The game stays. To play it without this setup, clear the launch options of {game['title']} in its properties in Steam.")


def main():
    name, arguments = Path(sys.argv[0]).name, sys.argv[1:]
    if name not in GAMES:
        raise Stop("Start this as one of: " + ", ".join(GAMES))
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
