"""Install, upgrade and start every changed package on a clean Fedora before users can get it.

Runs on the build host after changed.py. Usage: python3 check.py OUTPUT_DIRECTORY
A package that breaks is taken out, so its published version stays, and is named in OUTPUT_DIRECTORY/failed.
"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

INSIDE = r"""
name=$1 new=$2
dbus-uuidgen >/etc/machine-id  # Qt programs and games stop without one
mkdir -p /run/dbus
dbus-daemon --system --fork  # Every real system has a system bus. Without one, mate-power-preferences stops and mate-power-statistics crashes.
install -m644 /repo/serrebios.repo /etc/yum.repos.d/
install -Dm644 /repo/RPM-GPG-KEY-SerrebiOS /etc/pki/rpm-gpg/RPM-GPG-KEY-SerrebiOS
printf '[new]\nname=new\nbaseurl=file:///new\ngpgcheck=0\n' >/etc/yum.repos.d/new.repo

# Prints why the program cannot run, or nothing. Other errors are normal here: there is no sound card or account.
start() {
    local file command log=/tmp/start.log code
    for file in $(rpm -ql "$name" | grep -E '^/usr/(local/)?bin/|/speech-dispatcher-modules/'); do
        file=$(readlink -f "$file")
        ldd "$file" 2>/dev/null | grep 'not found' | sed "s#^[[:space:]]*#$file needs #"
    done
    if [ "$name" = getlinda-linda ]; then
        # The whole installation, with the parts from Nix's cache. Without a screen Linda can only show her help.
        /usr/libexec/serrebios-linda-install >$log 2>&1 && runuser -u tester -- env HOME=/home/tester linda --help >>$log 2>&1 ||
            echo "Linda does not install: $(tail -n 5 $log | tr '\n' ' ')"
        return 0
    fi
    # The entries of the desktop open programs people may not have installed, and the installer's need its own session.
    case $name in serrebios-desktop|anaconda-webui) return 0 ;; esac
    if [ "$name" = mate-power-manager ]; then
        # Its programs talk to logind and UPower, which every real system runs and this container does not.
        mkdir -p /run/systemd/system
        [ -x /usr/lib/systemd/systemd-logind ] && ! pgrep -f systemd-logind >/dev/null 2>&1 && { /usr/lib/systemd/systemd-logind >/dev/null 2>&1 & }
        [ -x /usr/libexec/upowerd ] && ! pgrep -x upowerd >/dev/null 2>&1 && { /usr/libexec/upowerd >/dev/null 2>&1 & }
        sleep 2
    fi
    for file in $(rpm -ql "$name" | grep '/applications/.*[.]desktop$'); do
        command=$(sed -n 's/^Exec=//p' "$file" | head -n 1 | sed 's/ %[a-zA-Z]//g')
        code=0
        runuser -u tester -- env HOME=/home/tester timeout -k 5 20 dbus-run-session xvfb-run -a sh -c "$command" >$log 2>&1 || code=$?
        # Installed programs belong to root, so one that saves beside itself loses the user's settings.
        if grep -qiE 'could not (save|create).*permission denied' $log; then
            echo "$command cannot save: $(grep -iE 'could not (save|create).*permission denied' $log | head -n 1)"
            continue
        fi
        # 124 and 137: still running when the time was up, as it should be.
        case $code in 0|124|137) continue ;; esac
        # 127 is a missing program. The others are crashes: SIGILL, SIGABRT, SIGBUS, SIGFPE and SIGSEGV.
        if [[ $code =~ ^(127|132|134|135|136|139)$ ]] ||
           grep -qE 'error while loading shared libraries|cannot open shared object|ImportError|ModuleNotFoundError|SyntaxError|undefined symbol|version .GLIBC|^Traceback|could not install' $log; then
            echo "$command stopped with code $code: $(grep -vE '^\s*$' $log | tail -n 3 | tr '\n' ' ')"
        fi
    done
}

# A mirror can fail once, and a failed old install would make every file of the new package look new.
if dnf5 -qy --disable-repo=new install "$name" >/tmp/old.log 2>&1 || { sleep 20; dnf5 -qy --disable-repo=new --refresh install "$name" >>/tmp/old.log 2>&1; }; then
    old=$(start)
else
    old="not installed"
fi
rpm -ql "$name" 2>/dev/null | sort >/tmp/old.files
if ! dnf5 -y install "$new" >/tmp/new.log 2>&1; then
    # A mirror can fail once.
    sleep 20
    dnf5 -y --refresh install "$new" >/tmp/new.log 2>&1 || { echo "BROKEN does not install: $(grep -vE '[0-9]+% [|]' /tmp/new.log | tail -n 12 | tr '\n' ' ')"; exit; }
fi
[ "$(rpm -q "$name")" = "$new" ] || { echo "BROKEN $new was not chosen, $(rpm -q "$name") is installed"; exit; }
# A file name shared with a Fedora package matters when it is new. The older ones have been fine.
# A package that Obsoletes the Fedora one replaces it, so the two are never installed together.
# Fedora packages have no files in /opt, and looking up thousands of them takes many minutes.
files=$(rpm -ql "$name" | grep -v '^/opt/' | sort | comm -23 - /tmp/old.files | while read -r f; do [ -d "$f" ] || printf '%s,' "$f"; done)
[ -z "$files" ] || owners=$(dnf5 -q --repo=fedora --repo=updates --setopt=optional_metadata_types=filelists repoquery --qf '%{name}\n' --file="$files" 2>/dev/null | sort -u |
    grep -vxFf <(rpm -q --obsoletes "$name" | cut -d ' ' -f 1) | tr '\n' ' ')
[ -z "${owners:-}" ] || { echo "BROKEN contains files that belong to Fedora packages: $owners"; exit; }
now=$(start)
if [ -z "$now" ]; then echo OK
elif [ "$old" = "$now" ]; then echo "ALREADY $now"
else echo "BROKEN $now"
fi
"""


def check(rpm):
    new = rpm.name.removesuffix(".rpm")
    name = new.rsplit("-", 2)[0]
    command = ["docker", "run", "--rm", "--security-opt", "label=disable", "-v", f"{Path.cwd()}:/repo:ro", "-v", f"{rpm.parent.resolve()}:/new:ro",
               "serrebi-check:45", "bash", "-c", INSIDE, "check", name, new]
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=1500)
        verdict = run.stdout.strip()
        if run.returncode or not (verdict == "OK" or verdict.startswith(("ALREADY ", "BROKEN "))):
            return name, rpm, f"BROKEN check exited {run.returncode}: {verdict[:300]} {run.stderr[-500:]}"
        return name, rpm, " ".join(verdict.splitlines())[:900]
    except subprocess.TimeoutExpired:
        return name, rpm, "BROKEN the check took longer than 25 minutes"


# The Steam files each package needs or provides: the new packages, then the published ones.
STEAM = r"""
install -m644 /repo/serrebios.repo /etc/yum.repos.d/
install -Dm644 /repo/RPM-GPG-KEY-SerrebiOS /etc/pki/rpm-gpg/RPM-GPG-KEY-SerrebiOS
for rpm in /new/*.rpm; do rpm -qp --nosignature --qf '@new %{NAME}\n[%{PROVIDENEVRS}\n][%{REQUIRENEVRS}\n]' "$rpm" || exit; done
dnf5 -qy --repo=serrebios --setopt=serrebios.skip_if_unavailable=False repoquery --latest-limit=1 --qf '@old %{name}\n%{provides}\n%{requires}\n'
"""


def steam(listing, broken):
    """The new Steam packages to hold back because one with other Steam files would stay beside them.

    A game needs exactly the Steam files it was made with, so DNF cannot install a mixture.
    """
    new, old, name = {}, {}, None
    for line in listing.splitlines():
        if line.startswith("@"):
            age, name = line[1:].split()
            files = new if age == "new" else old
        elif line.startswith("serrebios-steam-files("):
            files[name] = line.strip()
    new = {name: needs for name, needs in new.items() if name not in broken}
    return sorted(new) if len(set({**old, **new}.values())) > 1 else []


def main(output):
    rpms = sorted(output.glob("x86_64/*.rpm"))
    before = json.loads(Path("published.json").read_text())
    after = json.loads((output / "published.json").read_text())
    problems, broken = [], []
    with ThreadPoolExecutor(4) as pool:
        for name, rpm, verdict in pool.map(check, rpms):
            print(f"{name}: {verdict}", flush=True)
            if verdict == "OK":
                continue
            problems.append(f"{name}: {verdict}")
            if verdict.startswith("ALREADY"):  # no worse than what users have, so do not hold it back
                continue
            broken.append(name)
    if rpms:
        listing = subprocess.run(["docker", "run", "--rm", "--security-opt", "label=disable", "-v", f"{Path.cwd()}:/repo:ro",
                                  "-v", f"{rpms[0].parent.resolve()}:/new:ro", "serrebi-check:45", "bash", "-c", STEAM],
                                 stdout=subprocess.PIPE, text=True, timeout=600, check=True).stdout
        held = steam(listing, broken)
        if held:
            print("held back with the other Steam packages:", *held)
            broken += held
    # Only now: the checks above install packages that need each other. These only work as one set.
    sets = (("evolution",), ("mate-panel", "libwnck3", "mate-media"), ("speech-dispatcher", "python3-speechd"), ("gnome-online-accounts", "serrebios-gvfs-google"))
    held = tuple(one for names in sets if any(name.startswith(names) for name in broken) for one in names)
    for rpm in rpms:
        name = rpm.name.rsplit("-", 2)[0]
        if name in broken or name.startswith(held):
            rpm.unlink()
            after.pop(name, None)
            if name in before:
                after[name] = before[name]
    (output / "published.json").write_text(json.dumps(dict(sorted(after.items())), indent=2) + "\n")
    if problems:
        with (output / "failed").open("a") as failed:
            failed.write("\n".join(problems) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
