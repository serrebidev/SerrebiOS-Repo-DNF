"""Set up Steam and its games without Steam's windows: the overlay, the Proton version, the launch options, the download."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

STEAM = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share", "Steam")
TOKEN = re.compile(r'\s*(?:"((?:\\.|[^"\\])*)"|([{}]))', re.S)


class Stop(Exception):
    """A problem the user can solve."""


def notify(title, summary, problem):
    # Notifications read < as the start of a tag, and Python's own message without internet has one.
    subprocess.run(["notify-send", "-a", title, summary, str(problem).replace("&", "&amp;").replace("<", "&lt;")], check=False)


def fetch(url, path, digest=None):
    with urllib.request.urlopen(url, timeout=15) as answer, open(path, "wb") as file:
        shutil.copyfileobj(answer, file)
    if digest:
        with open(path, "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise Stop("A download is damaged. Open this again to repeat it.")


def parse(text):
    """Steam's settings format as nested lists of [name, value]. Names can repeat, and escapes stay as they are."""
    top, stack, name, at = [], [], None, 0
    current = top
    while text[at:].strip():
        match = TOKEN.match(text, at)
        if not match:
            raise ValueError(f"cannot read Steam's settings at character {at}")
        at = match.end()
        if match[2] == "{" and name is not None:
            inner = []
            current.append([name, inner])
            stack.append(current)
            current, name = inner, None
        elif match[2] == "}" and stack and name is None:
            current = stack.pop()
        elif match[2]:
            raise ValueError("Steam's settings have a wrong bracket")
        elif name is None:
            name = match[1]
        else:
            current.append([name, match[1]])
            name = None
    if stack or name is not None:
        raise ValueError("Steam's settings end too early")
    return top


def dump(pairs, depth=0):
    tabs = "\t" * depth
    return "".join(f'{tabs}"{name}"\n{tabs}{{\n{dump(value, depth + 1)}{tabs}}}\n' if isinstance(value, list)
                   else f'{tabs}"{name}"\t\t"{value}"\n' for name, value in pairs)


def section(pairs, *names):
    """The section with this path, made if it is missing. Steam ignores case in names."""
    for name in names:
        found = next((value for one, value in pairs if one.lower() == name.lower() and isinstance(value, list)), None)
        if found is None:
            found = []
            pairs.append([name, found])
        pairs = found
    return pairs


def get(pairs, name):
    return next((value for one, value in pairs if one.lower() == name.lower() and isinstance(value, str)), "")


def put(pairs, name, value):
    for one in pairs:
        if one[0].lower() == name.lower():
            one[1] = value
            return
    pairs.append([name, value])


def change(path, edit):
    """Apply edit to a settings file. Returns whether that changed anything; the old file stays as .serrebios-backup."""
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    pairs = parse(text)
    before = dump(pairs)
    edit(pairs)
    after = dump(pairs)
    if after == before:
        return False
    if not running():
        shutil.copy2(path, path.with_name(path.name + ".serrebios-backup"))
        part = path.with_name(path.name + ".part")
        part.write_text(after, encoding="utf-8", errors="surrogateescape")
        part.replace(path)
    return True


PROCESS = "^[^ ]*/(steamrt64|ubuntu12_32)/steam( |$)"


def running():
    """Whether Steam runs. Not by its name alone, because serrebios-steam's own starter has the same name."""
    return subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", PROCESS],
                          stdout=subprocess.DEVNULL).returncode == 0


def without_linda():
    """Whether Linda runs, but Steam was started without her. Its Windows games would be silent then."""
    try:
        bridge = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "linda/wine-bridge.json")
        os.kill(json.loads(bridge.read_text())["pid"], 0)
        steam = subprocess.run(["pgrep", "-o", "-u", str(os.getuid()), "-f", PROCESS], capture_output=True, text=True).stdout.split()
        return bool(steam) and b"PROTON_REMOTE_DEBUG_CMD=" not in Path(f"/proc/{steam[0]}/environ").read_bytes()
    except (OSError, ValueError, KeyError):
        return False


def account():
    """The settings of the account that used Steam last."""
    files = [path for path in STEAM.glob("userdata/*/config/localconfig.vdf") if path.parts[-3] != "0"]
    return max(files, key=lambda path: path.stat().st_mtime, default=None)


def start(*arguments):
    big = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share", "serrebios/steam-big-picture")
    if arguments in ((), ("-silent",)) and big.exists():  # steam.sh writes it
        arguments = ("steam://open/bigpicture",)
    subprocess.Popen(["steam", *arguments], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def stop():
    """Close Steam, because it writes its settings when it closes and would undo a change."""
    if not running():
        return
    if subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", "SteamLaunch AppId="], stdout=subprocess.DEVNULL).returncode == 0:
        raise Stop("A game from Steam is running. Close it, then open this again.")
    print("Closing Steam for a moment.", flush=True)
    start("-shutdown")
    for _ in range(60):
        time.sleep(1)
        if not running():
            return
    raise Stop("Steam does not close. Close it yourself, then open this again.")


def sign_in():
    if not os.access("/usr/bin/steam", os.X_OK):
        print("Steam is not installed yet. To install it, your computer asks for your password.", flush=True)
        if subprocess.run(["sudo", "dnf5", "--refresh", "install", "-y", "steam"]).returncode:
            raise Stop("Steam was not installed. Open this again to repeat it.")
    if without_linda():
        stop()
    if account():
        return
    print("Steam opens. The first start takes a few minutes. Sign in there with the account that owns the game, then wait.", flush=True)
    if not running():
        start()
    for _ in range(900):
        time.sleep(2)
        if account():
            time.sleep(10)  # Steam still writes the new account's settings
            return
    raise Stop("Nobody has signed in to Steam. Open this again when you want to do that.")


# Games whose Linux version is silent, while their Windows version speaks through the screen reader.
WINDOWS_SPEAKS = ("245170",)  # Skullgirls 2nd Encore, with Tolk


def defaults():
    """Turn off the overlay in all games, once for each account. It takes Shift+Tab, and screen readers cannot read it.

    Choose the Windows version of the games in WINDOWS_SPEAKS, also once, and take out a launch option that stops games.
    """
    def edit(pairs):
        put(section(pairs, "UserLocalConfigStore", "system"), "EnableGameOverlay", "0")

    def edit_options(pairs):
        for _, game in section(pairs, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps"):
            old = get(game, "LaunchOptions") if isinstance(game, list) else ""
            # People recommend it, but inside Steam it always fails, and serrebios-steam has connected Linda already.
            new = re.sub(r"(?<!\S)(\S*/)?linda --wine-exec\s+", "", old).strip()
            if new != old.strip():
                put(game, "LaunchOptions", "" if new == "%command%" else new)

    def edit_tools(pairs):
        tools = section(pairs, "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping")
        for app in WINDOWS_SPEAKS:
            if not get(section(tools, app), "name"):
                tools[:] = [one for one in tools if one[0] != app]
                tools.append([app, [["name", "proton_experimental"], ["config", ""], ["priority", "250"]]])

    # Steam's own setting to start with the computer uses Fedora's command, without the screen reader.
    login = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config", "autostart/steam.desktop")
    if login.is_file() and "Exec=/usr/bin/steam" in login.read_text():
        login.write_text(login.read_text().replace("Exec=/usr/bin/steam", "Exec=/usr/local/bin/steam"))
    config = STEAM / "config/config.vdf"
    done = config.with_name("serrebios-windows-speaks")
    try:
        if config.exists() and (not done.exists() or done.read_text().split() != list(WINDOWS_SPEAKS)):
            change(config, edit_tools)
            done.write_text(" ".join(WINDOWS_SPEAKS))
    except ValueError:
        pass
    for path in STEAM.glob("userdata/*/config/localconfig.vdf"):
        try:
            change(path, edit_options)
        except ValueError:
            continue
        done = path.with_name("serrebios-defaults")
        if not done.exists():
            try:
                change(path, edit)
            except ValueError:
                continue
            done.touch()


def options_with(command, old):
    """Launch options that start the game through command, and keep what the user has there."""
    if command in old:
        return old
    if "%command%" in old:
        return old.replace("%command%", f"{command} %command%")
    return f"{command} %command% {old}".strip()


def configure(app, tool, command, keep=r"proton|ge-proton"):
    """Set the Proton version, the launch options and no overlay for the game. A Proton the user chose stays."""
    def edit_tool(pairs):
        mapping = section(pairs, "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping", app)
        if not re.match(keep, get(mapping, "name"), re.I):
            put(mapping, "name", tool)
            put(mapping, "config", "")
            put(mapping, "priority", "250")

    def edit_options(pairs):
        game = section(pairs, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", app)
        put(game, "LaunchOptions", options_with(command, get(game, "LaunchOptions")))
        put(game, "OverlayAppEnable", "0")
        # Controllers work in Forza Motorsport only without Steam Input, says forza-motorsport-linux. A choice of the user stays.
        own = section(pairs, "UserLocalConfigStore", "apps", app) if app == "2440510" else None
        if own is not None and not get(own, "UseSteamControllerConfig"):
            put(own, "UseSteamControllerConfig", "0")

    def edit():
        return [change(STEAM / "config/config.vdf", edit_tool), change(account(), edit_options)]

    try:
        # While Steam runs, this only tells whether something is missing.
        if any(edit()) and running():
            stop()
            edit()
    except ValueError as problem:
        raise Stop(str(problem)) from None


def libraries():
    found = [STEAM]
    try:
        text = (STEAM / "steamapps/libraryfolders.vdf").read_text(errors="replace")
        found += [Path(one.replace("\\\\", "\\")) for one in re.findall(r'"path"\s+"([^"]+)"', text)]
    except OSError:
        pass
    return [one / "steamapps" for one in found]


def manifest(app):
    """The game's steamapps folder and Steam's record of the game, or None."""
    for apps in libraries():
        try:
            return apps, section(parse((apps / f"appmanifest_{app}.acf").read_text(errors="replace")), "AppState")
        except (OSError, ValueError):
            continue
    return None


def request(app, folder, gigabytes):
    """Have Steam download the game when it starts, without its question where to put it: the first of its folders with room."""
    if manifest(app):
        return
    free = {apps: shutil.disk_usage(apps.parent).free / 1e9 for apps in libraries() if apps.parent.is_dir()}
    apps = next((one for one in free if free[one] >= gigabytes), None)
    if not apps:
        raise Stop(f"The game needs {gigabytes} GB of free space, and there are {max(free.values()):.0f} GB. "
                   "Make room, or add a folder on another disk in Steam's settings under Storage. Then open this again.")
    stop()
    apps.mkdir(parents=True, exist_ok=True)
    (apps / f"appmanifest_{app}.acf").write_text(dump([["AppState", [
        ["appid", app], ["Universe", "1"], ["installdir", folder], ["StateFlags", "1026"]]]]))


def blocks(path):
    try:
        return path.lstat().st_blocks * 512
    except OSError:  # Steam has moved it to the game
        return 0


def wait(app, missing, rounds=24):
    """Wait for the download. missing is what to say when Steam does not begin it."""
    if not running():
        start("-silent")
    said = None
    quiet = 0
    while True:
        found = manifest(app)
        if found and get(found[1], "StateFlags") == "4":
            return found[0]
        total = int(get(found[1], "BytesToStage") or 0) if found else 0
        # Steam updates its own count only now and then. The files already have their full size, so count their blocks.
        done = sum(blocks(path) for path in (found[0] / "downloading" / app).rglob("*")) if total else 0
        percent = min(done * 100 // total // 10 * 10, 100) if total else None
        if percent is not None and percent != said:
            print(f"Steam downloads the game, {total / 1e9:.0f} GB: {percent} percent.", flush=True)
            said = percent
        quiet = 0 if total else quiet + 1
        if quiet == rounds:
            print(missing, flush=True)
        time.sleep(5)


def active(app, more=""):
    """Whether Steam runs something for the game. It starts all of it under a program called reaper."""
    return subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", f"SteamLaunch AppId={app} {more}"], stdout=subprocess.DEVNULL).returncode == 0


def finish_install(app):
    """Steam runs the game's install script after the download, and cannot start the game before that has ended."""
    quiet = 0
    for step in range(150):
        quiet = 0 if active(app, "Install=1") else quiet + 1
        if step == 5:
            print("Steam finishes the installation of the game. This can take a few minutes.", flush=True)
        if quiet == 5:
            return
        time.sleep(2)
    raise Stop("Steam does not finish the installation of the game. Restart the computer, then open this again.")


# What the setup of Forza Motorsport wants from its own Proton in the game's Windows folder.
FROM_PROTON = ("windows.gaming.input.dll", "drivers/mountmgr.sys", "xgameruntime.dll")


def foreign(prefix, tool):
    """The files of FROM_PROTON that are missing in the Windows folder, or come from another Proton."""
    system, wine = prefix / "pfx/drive_c/windows/system32", STEAM / "compatibilitytools.d" / tool / "files/lib/wine/x86_64-windows"
    return [system / name for name in FROM_PROTON if (system / name).is_symlink() or not (system / name).is_file()
            or (system / name).read_bytes() != (wine / Path(name).name).read_bytes()]


def end_all(prefix):
    """End every program of the game's Windows folder. The next start would wait for it forever."""
    folders = {f"STEAM_COMPAT_DATA_PATH={prefix}".encode(), f"WINEPREFIX={prefix}/pfx".encode(), f"WINEPREFIX={prefix}/pfx/".encode()}
    for number in (15, 9):  # ask first, then force
        for turn in range(10):
            left = []
            for one in Path("/proc").glob("[0-9]*"):
                try:
                    if one.name != str(os.getpid()) and folders & set((one / "environ").read_bytes().split(b"\0")):
                        left.append(int(one.name))
                except OSError:
                    continue
            if not left:
                return
            if turn == 0:
                for one in left:
                    try:
                        os.kill(one, number)
                    except OSError:
                        continue
            time.sleep(0.5)


def first_start(app, tool):
    """Start the game until this Proton has made its Windows folder, or taken over that of another Proton, then end it."""
    apps, _ = manifest(app)
    prefix = apps / f"compatdata/{app}"
    if wrong := foreign(prefix, tool):
        # Proton copies its files again when its record is missing, but keeps a file that somebody replaced.
        for one in (*wrong, prefix / "config_info"):
            one.unlink(missing_ok=True)
        print("Steam starts the game once, to prepare it. It is closed again by itself.", flush=True)
        start("-applaunch", app)
        for _ in range(450):
            time.sleep(2)
            if (prefix / "config_info").exists() and not foreign(prefix, tool):
                break
        else:
            raise Stop("Steam did not start the game. Look in Steam for a question, answer it, then open this again.")
        time.sleep(20)  # Proton still finishes the folder
    # The reaper that Steam starts every game under ends with everything in it.
    subprocess.run(["pkill", "-u", str(os.getuid()), "-f", f"SteamLaunch AppId={app} "], check=False)
    end_all(prefix)
    for _ in range(30):
        if not active(app):
            return
        time.sleep(1)
    raise Stop("The game does not close. Press Stop in Steam, then open this again.")


def main(step, app="", tool="", command="", folder="", gigabytes="0"):
    """The steps for programs that are shell scripts."""
    if step == "defaults":
        defaults()
    elif step == "install":
        sign_in()
        request(app, folder, int(gigabytes))
        wait(app, "Steam has not begun the download yet. If this stays so, check in Steam that your account owns the game.")
        finish_install(app)
    elif step == "stop":
        stop()
    elif step == "configure":
        configure(app, tool, command, re.escape(tool) + "$")
    elif step == "first-start":
        first_start(app, tool)
    elif step == "play":
        start("-applaunch", app)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (Stop, OSError) as problem:
        sys.exit(str(problem))
