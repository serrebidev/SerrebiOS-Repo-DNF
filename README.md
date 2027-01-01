# SerrebiOS DNF repository

[Browse the Linux app catalog](https://dnf.serrebiradio.com/) or [read the list here](catalog.txt). Packages target Fedora 45 on x86_64.

In SerrebiOS App Store, choose **Browse**, **Serrebi apps**, then press Alt+L. Select an app and press Enter to review it. The system updates installed packages through DNF. Adding a package to the catalog does not install it on anyone's computer.

## Set up an existing Fedora 45 desktop

Skip setup if /etc/yum.repos.d/serrebios.repo already exists. Download the public key first. Compare its full fingerprint with the one below before installing anything.

```sh
curl -fSLO https://dnf.serrebiradio.com/RPM-GPG-KEY-SerrebiOS
gpg --show-keys --fingerprint RPM-GPG-KEY-SerrebiOS
```

The signing key fingerprint is **C46B 5B10 9163 2364 DBB4 7090 AB1E F6AE 2F74 9D47**.

```sh
sudo install -D -m644 RPM-GPG-KEY-SerrebiOS /etc/pki/rpm-gpg/RPM-GPG-KEY-SerrebiOS
curl -fSLO https://dnf.serrebiradio.com/serrebios.repo
sudo install -m644 serrebios.repo /etc/yum.repos.d/serrebios.repo
dnf5 repoquery --repo=serrebios 'serrebi-*'
sudo dnf5 install serrebi-blindback
```

Short names work too, such as `sudo dnf5 install paperback` for trypsynth-paperback.

DNF may ask separately about the repository metadata key and the RPM key. Check both fingerprints. The Classic IPTV client needs RPM Fusion Free. Import Orca Remote from /usr/share/serrebi-orca-remote/remote.orca-ext using Orca's extension manager.

## Upgrade an older SerrebiOS installation

Use this section only on SerrebiOS 45. Install the repository as described above, close the bundled applications, and let any uploads finish. If the previous Google Drive service was enabled, disable it before switching to Rclone Manager.

```sh
systemctl --user disable --now serrebios-googledrive.service
```

On a SerrebiOS installation with the repository enabled, update the desktop first. This makes new repository definitions available to the next transaction.

```sh
sudo dnf5 --refresh upgrade --repo=serrebios
sudo dnf5 install serrebios-desktop
```

To also install the [image app selection](https://github.com/serrebidev/SerrebiOS/blob/main/overlay/usr/local/share/serrebios/image-apps), run `serrebios-install-image-apps` and review the DNF transaction. This can restore apps you previously removed. Restart afterwards. Normal updates do not rerun this command. See the [upgrade guide](https://github.com/serrebidev/SerrebiOS/blob/main/docs/user-guide.md#upgrade-an-existing-installation) for downloads and per-account setup.

## Build a release

Use a Linux host with Docker. Clone [SerrebiOS](https://github.com/serrebidev/SerrebiOS) next to this checkout or set SOURCE to its absolute path. Use a new release number for every publication. Never replace an RPM at a published URL.

```sh
docker build -t serrebi-dnf:45 .
export WORK="$HOME/serrebios-dnf-build"
export RELEASE=20261220.1
bash build.sh apps github desktop webapps teamtalk helpers sona sourceapps
```

- **apps** uses the SerrebiOS updater's release and verification rules for the seven bundled Serrebi applications.
- **github** builds the additional applications pinned in [github.json](github.json). Check the tag, Linux filename and SHA-256 digest against the upstream release before changing a pin. If a filename is reused, move its old copy out of the build cache first.
- **helpers** packages local helper scripts kept in this checkout, such as the Hearthstone Access patch helper, which downloads its patch from hearthstoneaccess.com when run and never packages the patch itself.
- **sona** builds the programs of [Sona Linux](https://github.com/sona-linux) by chasecichorz from the commits pinned in [sona.json](sona.json), which [sona.py](sona.py) keeps at each upstream repository's newest commit. For sona-tools that is the newest commit to the files it packages, as its repository holds a whole operating system. They always come from the newest commit, also where there are releases, and its date is the package version. The apps added on 2026-12-26 are only built again when their commit or their recipe in build.py changes. Left out are Sona's mirrors of other projects, the parts that only work on NixOS, and its Orca Remote fork. This target also packages the newest nightly build of Surge XT, which Sona Studio needs and Fedora does not have, with its sounds in a second package, because they seldom change.
- **serrebios-game-access** also supplies `mk9-access`, `budokai1-access`, `budokai3-access`, `sc2-access` and `sc3-access`. Each asks for an extracted Windows port, downloads only its accessibility mod with checksum verification and starts it through umu-run. See the [port requirements](https://github.com/serrebidev/SerrebiOS/blob/main/docs/user-guide.md#fighting-games-with-windows-pc-ports).
- **sourceapps** builds Fenrir, FastRoute, Whisper, Fauxdacious, OpenEVV, Vantage, umu-launcher, OCRdesktop, AntiMicroX, OSARA, NVGram, PortkeyDrop, TTRadioBot, HeadsetControl, FastSMRW, EasyMark, Linda's key helper, Prism's bridge, the Forza Motorsport setup and the programs and browser games of [matalvernaz](https://github.com/matalvernaz) from the commits pinned in [sourceapps.json](sourceapps.json), which [sourceapps.py](sourceapps.py) keeps current the same way. The build container carries their compilers and development libraries, so the SerrebiOS image carries none. Whisper's graphics card backend is in `/opt/whisper/gpu`, apart from the others, so that only Transcribe Audio loads it. [mtg-arena.sh](mtg-arena.sh) installs, updates and starts Magic: The Gathering Arena with the Accessible Arena mod. [umu-run.sh](umu-run.sh) starts umu's games so that they speak through Linda. [steam.sh](steam.sh) starts Steam so that screen readers can read it, and connects its Windows games to Linda. [steam_game.py](steam_game.py) changes Steam's settings for a game and downloads it. [civ5-access.py](civ5-access.py) uses that to install Civilization V and the Civ V Access mod. The mod is not in the package: the command downloads its newest release. [sfv-access.py](sfv-access.py) does the same for Street Fighter V Access, and [sfv-linda.py](sfv-linda.py) starts that mod inside Proton so that it speaks through Linda. [game-access.py](game-access.py) does it for the three Cook, Serve, Delicious! games, Killer Instinct, Dragon Ball Z: Kakarot, Soulcalibur VI and Hogwarts Legacy, whose mods speak through Prism. [prism-zdsr.c](prism-zdsr.c) lets Prism versions before 0.18.3 use the bridge to Linda too: they know no Linux screen reader, so it answers as the Chinese screen reader ZDSR, which they do know. [shadow-rine.sh](shadow-rine.sh) installs Shadow Rine with Audiogame Manager and sets it to English. [forza-motorsport.sh](forza-motorsport.sh) does the Forza Motorsport setup. The package has no Proton: the script downloads it from the upstream release that belongs to the packaged commit. If there is none, the package does not build and the published one stays.
- [linda.py](linda.py) builds Linda from the commit in [linda.json](linda.json), which sourceapps.py moves to upstream's newest commit. A fourth value there, or in sourceapps.json, is an upstream pull request to include until it is merged or closed. For Linda it can be several, as `{"number": "commit"}`: linda.py merges them into upstream's newest commit. None of them holds that commit back: one that conflicts is left out, which muse.ai is told to repair, and if Linda does not build with them, upstream alone is built. Linda is a Nix program of about 440 parts, and Nix's public cache has nearly all of them. So getlinda-linda carries only the others, and /usr/libexec/serrebios-linda-install fetches the rest into /nix after the package is installed. It switches to the new Linda only once she is complete and starts. Run it by hand to repeat a switch that failed, and read its log with `journalctl -u serrebios-linda-install`.
- [evolution.sh](evolution.sh) builds Evolution, its data server and Exchange support from GNOME's newest commits with Fedora's packaging, once a day if anything changed there. The packages are published as one set or not at all.
- [panel.sh](panel.sh) builds the MATE panel, its window list, its volume control, its power manager and Speech Dispatcher from Fedora's newest source, with the names and fixes in [panel-patches](panel-patches). The power manager's patch keeps the screen brightness you choose on battery. Drop Speech Dispatcher's patch once Fedora has a version after 0.12.1. It builds again when Fedora's source or a patch changes. If a patch no longer fits, the build fails and the published packages stay.
- [googledrive.sh](googledrive.sh) brings Google Drive back to the file manager. It builds gnome-online-accounts with its Google files switch on, its window with the keyboard and names it lacks, and serrebios-gvfs-google, the one program GVfs needs for it, from [GNOME's open merge request](https://gitlab.gnome.org/GNOME/gvfs/-/merge_requests/323). That code is a fixed, reviewed commit in [gvfs-google.patch](gvfs-google.patch). It builds again when Fedora's source changes. Drop it once Fedora has gvfsd-google.
- [installer.sh](installer.sh) builds the page of Fedora's installer with [installer-disks.patch](installer-disks.patch), which keeps that page's license, LGPL 2.1 or later. Each disk has its serial number and partition labels, and one last question names the disks to erase and to keep. It builds again when Fedora's source or the patch changes. If the patch no longer fits, the build fails and the published package stays.
- [browser-games.py](browser-games.py) opens accessible browser games in a window of their own. It adds the Cookie Clicker mod through the browser's debugging pipe, and downloads that mod from its newest release, because it has no license.
- **Sonarr**, **Radarr**, **Prowlarr** and **Jackett** publish no DNF repository, so the github target packages their releases. `fedora_dotnet()` in build.py takes out the .NET from Microsoft that they carry, and they run on Fedora's.
- [fenrir-console.py](fenrir-console.py) is in serrebios-fenrir. It runs Fenrir while a text console is in front and gives it sound there. The package also turns off kmscon, whose consoles no screen reader can read.
- [media-server.sh](media-server.sh) is in serrebios-plex and serrebios-emby. It installs and updates Plex Media Server and Emby Server from their makers, whose terms do not let others distribute them.
- [added.py](added.py) lists the day each package was first published, from the history of published.json. The server publishes that as added.txt, and App Store's Recently added reads it.
- **desktop** packages every file in the SerrebiOS overlay, listed in [desktop-files](desktop-files), except the three that Fedora packages own. If the overlay replaces another Fedora file, add it to that exception in [build.py](build.py), or the package cannot be installed. Regenerate that list from the overlay before building whenever a SerrebiOS file is added or removed. Publish this package before building an image with updated integration files.

Use a clean output directory for a complete rebuild. For a partial release, retain the latest signed RPM of each unchanged package in $WORK/out/x86_64. Keep the signing key outside the checkout. Set GNUPGHOME to the private key directory and run `bash sign.sh`. The signing container has no network access.

## Publish

1. Push the packaging changes to both remotes. Create matching release tags named after RELEASE on [GitHub](https://github.com/serrebidev/SerrebiOS-Repo-DNF/releases) and [Forgejo](https://git.serrebiradio.com/serrebi/SerrebiOS-Repo-DNF/releases).
2. Upload each new signed RPM under its exact filename on both releases. Keep past release files available for clients with cached metadata.
3. Install [repository.conf](repository.conf) in the dnf.serrebiradio.com nginx configuration. Test with `nginx -t` before reloading. The web root is /var/www/serrebios-dnf. Serve only the public key, repository configuration, catalog and signed metadata there.
4. Publish the new hashed metadata files in repodata before repomd.xml and its detached signature. Preserve the old hashed files for clients with cached indexes. Use mode 755 for directories and 644 for files.
5. Run `bash verify.sh` to compare the public catalogs and verify the packages from each host. This downloads the full collection twice.

GitHub is the primary RPM host. Forgejo is the second DNF base URL. Both paths share the metadata server at dnf.serrebiradio.com.

## Automatic updates from GitHub

Packages track their originating GitHub releases. Every 10 minutes **serrebios-dnf.timer** on serrebiradio.com runs [publish-update.sh](publish-update.sh):

1. It checks the [github.json](github.json) pins with [update.py](update.py), [build.py](build.py) and the SerrebiOS overlay. It also checks the bundled apps' newest releases with [bundled.py](bundled.py). When something changed, and once a day for AGNow, MewPark and TeamTalk, it starts the **Build packages** workflow on GitHub.
2. The [workflow](.github/workflows/build.yml) builds every package and keeps only those whose contents differ from [published.json](published.json), compared by [changed.py](changed.py). Then [check.py](check.py) installs, upgrades and starts each changed package on a clean Fedora 45. A package that does not build, install or start is not published: users keep its last working version, and the other packages go out. It is tried again the next day, or as soon as something changes.
3. The server signs those packages, publishes them on GitHub and Forgejo, updates the metadata and commits the new pins. The signing key never goes to GitHub.

whatSnap comes from upstream's development build, its only release with a Linux file. If that file disappears, the pin stays. While github.json names the serrebidev/whatSnap fork instead, [sync-whatsnap.sh](sync-whatsnap.sh) merges upstream's changes into the fork's linux-release branch at most once an hour, which publishes a release, and muse.ai repairs a merge conflict or a failed build there.

An app whose newest release has no Linux file yet keeps its pin until the file appears. [coverage.py](coverage.py) also names, once a day, each rolling download that is more than two days behind its source. [report-problems.sh](report-problems.sh) sends broken packages to muse.ai at once, and a failed AGNow, MewPark or TeamTalk check or a server script that stops early after two days. muse.ai repairs them from its own VM, tests the repair with this workflow on a branch, and merges it when that passes. Once a day [coverage.py](coverage.py) also names any serrebidev app with a Linux release that is not packaged here. No AI is used while everything works. muse.ai follows [muse-instructions.md](muse-instructions.md), which a chat gets before its first problem and again after a change. The chat is in /var/lib/serrebios-dnf/muse-thread, and a deleted one is replaced. The owner gets an e-mail when muse.ai cannot be reached, with the problems in it, and when a problem is still there after three days.

Run the tests with `python3 -m unittest`.

AGNow's download needs an account. [agnow.py](agnow.py) signs in with the repository secrets AGNOW_USERNAME and AGNOW_PASSWORD. It takes the one Linux version AGNow publishes, and keeps the version already here while there is none. MewPark's needs a Brynify account: [mewpark.py](mewpark.py) uses BRYNIFY_USERNAME and BRYNIFY_PASSWORD, and takes the newest Linux version of any channel the account can see. While the page lists none, the version already here stays. If the sign-in stops working, the workflow run fails with a message, but the other packages are still published.

On the server, the checkout is /opt/serrebios-dnf, the signed packages and state are in /var/lib/serrebios-dnf, and the key is in /root/.gnupg-serrebios. Read the log with `journalctl -u serrebios-dnf`. To start a build at once, delete /var/lib/serrebios-dnf/last-attempt and run `systemctl start serrebios-dnf`.

## What a dnf upgrade delivers, and what it cannot

Every file in the SerrebiOS overlay is in serrebios-desktop (the list is regenerated from the overlay at build time), every bundled app is a package, and TeamTalk and ReLoq C are packages too (`serrebi-teamtalk`, `serrebi-reloq-c`, kept current by [teamtalk.py](teamtalk.py) and the ReLoq C pins in [github.json](github.json)). serrebios-desktop pulls those two and Linda in, and its %post applies the system tweaks the image build makes in place: the Speech Dispatcher default module and rate, the BRLTTY API line, the BRLTTY SELinux module and `dconf update`. `serrebi-apps-update` does nothing on a system with serrebios-desktop installed. So an installed SerrebiOS system gets image changes from `dnf5-automatic` alone, with no new image.

Linda is a DNF package too, `getlinda-linda`, built from her newest commit. Still outside DNF, by nature: Sona Bluetooth pairing (`source-app-update`, a plain Python helper), Zoom (a vendor RPM installed by `zoom-update`), the one-time vendor installers (Bitwarden, Discord, Edge, Signal, Teams, drivers), Flatpak and Snap apps, and Distrobox containers. Fenrir, FastRoute, Whisper, Fauxdacious and OpenEVV are DNF packages (`serrebios-fenrir`, `serrebios-fastroute`, `serrebios-whisper`, `serrebios-fauxdacious`, `serrebios-openevv`) built from the commits pinned in [sourceapps.json](sourceapps.json), which [sourceapps.py](sourceapps.py) keeps at each upstream repository's newest commit; serrebios-desktop requires them and disables their old source-build timers on upgrade. The Sona programs by chasecichorz are DNF packages (`chase-sona-media-center`, `chase-sona-mud`, `chase-postroom`, `chase-sona-tools`); their old `source-app-update` timers are disabled by serrebios-desktop on upgrade. Image-only and never needed after install: branding and `/usr/lib/os-release`, the Anaconda installer defaults, `/etc/dnf/automatic.conf` (a Fedora-owned file, so no package may claim it) and anything under `/etc/skel`, which only reaches new accounts. Changes to those still need a new image; everything else does not.
