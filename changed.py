"""Delete the packages whose contents match published.json, and write the new published.json next to the rest.

Run in the build container. Usage: python3 changed.py OUTPUT_DIRECTORY
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

# Everything a user would notice, without the release number, build time and signature.
QUERY = ("%{SUMMARY}\n[%{REQUIRENEVRS}\n][%{PROVIDENAME}\n]"
         "[Recommends: %{RECOMMENDNEVRS}\n][Suggests: %{SUGGESTNEVRS}\n]"
         "[Supplements: %{SUPPLEMENTNEVRS}\n][Enhances: %{ENHANCENEVRS}\n]"
         "[Conflicts: %{CONFLICTNEVRS}\n][Obsoletes: %{OBSOLETENEVRS}\n]"
         "[%{FILENAMES} %{FILEMODES:octal} %{FILELINKTOS} %{FILEDIGESTS}\n]")
output = Path(sys.argv[1])


def older(new, old):
    return subprocess.check_output(["rpm", "--eval", f"%{{lua:print(rpm.vercmp('{new}', '{old}'))}}"], text=True).strip() == "-1"


PANEL = ("mate-panel", "mate-panel-libs", "libwnck3", "mate-media", "mate-power-manager", "python3-speechd",
         *("speech-dispatcher" + part for part in ("", "-devel", "-doc", "-espeak-ng", "-festival", "-flite", "-libs", "-utils")))
DRIVE = ("gnome-online-accounts", "gnome-online-accounts-gtk", "gnome-online-accounts-libs", "serrebios-gvfs-google")
published_path = Path(__file__).with_name("published.json")
published = json.loads(published_path.read_text()) if published_path.exists() else {}
current = {}
for rpm in sorted(output.glob("x86_64/*.rpm")):
    name, version, epoch = subprocess.check_output(
        ["rpm", "-qp", "--nosignature", "--qf", "%{NAME} %{VERSION} %{EPOCHNUM}", rpm], text=True).split()
    contents = subprocess.check_output(["rpm", "-qp", "--nosignature", "--qf", QUERY, rpm])
    contents += subprocess.check_output(["rpm", "-qp", "--nosignature", "--scripts", rpm])
    # Evolution's packages name each other's release, so only the commits they come from tell whether they changed.
    # Linda's also differs in every build of the same commit.
    key = output / ("evolution-key" if name.startswith("evolution") else "panel-key" if name in PANEL else
                    "googledrive-key" if name in DRIVE else f"{name}-key")
    digest = key.read_text().strip() if key.exists() else hashlib.sha256(contents).hexdigest()
    current[name] = f"{version} {digest}"
    if published.get(name) == current[name]:
        rpm.unlink()
    elif name in published and older(version, published[name].split()[0]) and epoch == "0":
        # DNF never installs it, so whoever has the published one would get no more updates.
        with (output / "failed").open("a") as failed:
            failed.write(f"{name}: BROKEN version {version} is older than the published {published[name].split()[0]}\n")
        current[name] = published[name]
        rpm.unlink()
    else:
        print("changed:", name, version)
if not current:
    raise SystemExit("no packages were built")
if "evolution" not in current:  # evolution.sh found nothing new
    current = dict(sorted({**{name: value for name, value in published.items() if name.startswith("evolution")}, **current}.items()))
if "mate-panel" not in current:  # panel.sh found nothing new
    current = dict(sorted({**{name: value for name, value in published.items() if name in PANEL}, **current}.items()))
if "serrebios-gvfs-google" not in current:  # googledrive.sh found nothing new
    current = dict(sorted({**{name: value for name, value in published.items() if name in DRIVE}, **current}.items()))
for path in output.glob("*-key"):  # build.py's unchanged() found nothing new
    name = path.name.removesuffix("-key")
    if published.get(name, "").endswith(f" {path.read_text().strip()}"):
        current = dict(sorted({name: published[name], **current}.items()))
if "getlinda-linda" in published:  # linda.py found nothing new, unless it is there already
    current = dict(sorted({"getlinda-linda": published["getlinda-linda"], **current}.items()))
if (output / "failed").exists():
    # Packages that did not build stay published in their last version.
    current = dict(sorted({**published, **current}.items()))
(output / "published.json").write_text(json.dumps(current, indent=2) + "\n")
