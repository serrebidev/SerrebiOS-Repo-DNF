"""Run in a Fedora 45 build container. Only package the selected SerrebiOS files."""
import io
import os
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

overlay = Path("/src/overlay")
updater = runpy.run_path(str(overlay / "usr/local/bin/serrebi-apps-update"))
release = os.environ["RELEASE"]
assert re.fullmatch(r"[0-9]+[.][0-9]+", release)
output = Path("/output")
root = Path("/tmp/payload")


def package(name, version, summary, requires, files):
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]+)*", version):
        raise ValueError(version)
    spec = Path("/tmp/package.spec")
    spec.write_text(f"""%global source_date_epoch_from_changelog 0
%global __os_install_post %{{nil}}
%global debug_package %{{nil}}
%global _build_id_links none
%global _binary_payload w6.zstdio
Name: {name}
Version: {version}
Release: {release}.fc45
Summary: {summary}
License: LicenseRef-SerrebiOS-distribution
URL: https://github.com/serrebidev/SerrebiOS-Repo-DNF
AutoReqProv: no
Requires: {requires}

%description
{summary} for the SerrebiOS Fedora 45 desktop.

%install
mkdir -p %{{buildroot}}
cp -a {root}/. %{{buildroot}}/

%files
%defattr(-,root,root,-)
{files}
""")
    subprocess.run(["rpmbuild", "-bb", "--define", f"_rpmdir {output}", str(spec)], check=True)
    shutil.rmtree(root)


def desktop():
    files = Path("desktop-files").read_text().splitlines()
    for name in files:
        target = root / name.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(overlay / name.lstrip("/"), target)
        target.chmod(0o755 if any(p in name for p in ("/bin/", "/xinitrc.d/", "/dispatcher.d/")) else 0o644)
    package("serrebios-desktop", "1", "SerrebiOS desktop tools and cloud integration",
            "python3 python3-gobject gtk3 python3-caja caja rclone fuse3 zenity mate-terminal python3-requests python3-rpm minisign",
            "\n".join(files))


def apps():
    for app in updater["APPS"]:
        if app.get("github") or app["id"] == "teamtalk":
            continue
        key = app["id"]
        updater["update"](app)
        path = Path("/opt") / key
        version = (path / ".release-tag").read_text().strip().removeprefix("v")
        assert os.access(path / app["exe"], os.X_OK)
        (root / "opt").mkdir(parents=True)
        shutil.copytree(path, root / "opt" / key, symlinks=True)
        files = [f"/opt/{key}", f"/usr/local/bin/{key}", f"/usr/local/share/applications/{key}.desktop"]
        for item in files[1:]:
            dest = root / item.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if Path(item).is_symlink():
                dest.symlink_to(os.path.relpath(Path(item).resolve(), Path(item).parent))
            else:
                shutil.copy2(item, dest)
        package("serrebi-" + key, version, app["comment"], "gtk3 glibc libstdc++", "\n".join(files))


if "apps" in sys.argv:
    apps()
if "desktop" in sys.argv:
    desktop()


def github():
    import hashlib
    import json
    import tarfile
    import urllib.request

    programs = {
        "BlindBack": ("blindback", "blindback", "BlindBack", "Folder backup", "Utility;"),
        "Plexible": ("plexible", "Plexible", "Plexible", "Accessible Plex client", "AudioVideo;Player;"),
        "Caster": ("caster", "Caster", "Caster", "Cast media and screen content", "AudioVideo;"),
        "InstallTheCli-s": ("installthecli", "InstallTheCli", "InstallTheCli", "Install AI command line tools", "Development;"),
        "tone-generator": ("tone-generator", "ToneGenerator", "Tone Generator", "Generate audio test tones", "AudioVideo;Audio;"),
        "BlindRSS": ("blindrss-classic", "BlindRSS", "BlindRSS Classic", "Python feed reader", "Network;News;"),
        "FastSM": ("fastsm", "FastSM", "FastSM", "Accessible Mastodon and Bluesky client", "Network;"),
    }
    versions = {"FastSM": "0.5.0", "facebook-cli": "0.1.5.129"}
    for repo, (tag, filename, digest) in json.loads(Path("github.json").read_text()).items():
        version = versions.get(repo, tag.removeprefix("v"))
        archive = Path("/github") / filename
        if not archive.exists():
            url = f"https://github.com/serrebidev/{repo}/releases/download/{tag}/{filename}"
            urllib.request.urlretrieve(url, archive)
        with archive.open("rb") as stream:
            if "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(filename)
        root.mkdir()
        if repo == "facebook-cli":
            with tarfile.open(archive) as tar:
                tar.extractall(root, filter="data")
            (root / "usr/bin").mkdir(parents=True)
            binary = root / "usr/bin/fb"
            shutil.move(str(root / "fb"), binary)
            binary.chmod(0o755)
            for extra in root.iterdir():
                if extra.name != "usr":
                    extra.unlink()
            package("serrebi-facebook-cli", version, "Facebook and Messenger command line client",
                    "glibc", "/usr/bin/fb")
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
                    "python3 python3-wxpython4 python3-vlc vlc /usr/bin/ffmpeg",
                    "/usr/bin/accessible-iptv-client\n/usr/lib/accessible-iptv-client\n/usr/share/applications/accessible-iptv-client.desktop\n/usr/share/doc/accessible-iptv-client\n/usr/share/man/man1/accessible-iptv-client.1*")
        else:
            key, exe, title, comment, category = programs[repo]
            source = updater["unpack"](archive, root)
            dest = root / "opt" / key
            dest.parent.mkdir()
            source.rename(dest)
            if (root / "unpacked").exists():
                (root / "unpacked").rmdir()
            if not os.access(dest / exe, os.X_OK):
                raise ValueError(exe)
            link = root / "usr/bin" / key
            link.parent.mkdir(parents=True)
            link.symlink_to(f"../../opt/{key}/{exe}")
            menu = root / "usr/share/applications" / f"serrebi-{key}.desktop"
            menu.parent.mkdir(parents=True)
            menu.write_text(f"[Desktop Entry]\nType=Application\nName={title}\nComment={comment}\nExec=/usr/bin/{key}\nCategories={category}\n")
            package("serrebi-" + key, version, f"{title} - {comment}", "gtk3 glibc libstdc++",
                    f"/opt/{key}\n/usr/bin/{key}\n/usr/share/applications/{menu.name}")


if "github" in sys.argv:
    github()
