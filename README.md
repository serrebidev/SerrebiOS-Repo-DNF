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

Install the desktop integration and the seven previously bundled apps together. The desktop package updates the [listed files](desktop-files) and transfers responsibility for those apps to DNF. The second command installs FastGH and checks the other independently updated programs.

```sh
sudo dnf5 install serrebios-desktop serrebi-accessible-iptv serrebi-blinddl serrebi-blindfb serrebi-blindpilot serrebi-blindradio serrebi-blindrss serrebi-serrebitorrent
sudo /usr/local/bin/serrebi-apps-update
```

Sign out and back in to reload Caja. The old launcher and service files on older images are unowned files. Retire those two files separately if present. Keep your rclone configuration and cloud folders.

## Build a release

Use a Linux host with Docker. Clone [SerrebiOS](https://github.com/serrebidev/SerrebiOS) next to this checkout or set SOURCE to its absolute path. Use a new release number for every publication. Never replace an RPM at a published URL.

```sh
docker build -t serrebi-dnf:45 .
export WORK="$HOME/serrebios-dnf-build"
export RELEASE=20261220.1
bash build.sh apps github desktop webapps
```

- **apps** uses the SerrebiOS updater's release and verification rules for the seven bundled Serrebi applications.
- **github** builds the additional applications pinned in [github.json](github.json). Check the tag, Linux filename and SHA-256 digest against the upstream release before changing a pin. If a filename is reused, move its old copy out of the build cache first.
- **desktop** packages every file in the SerrebiOS overlay, listed in [desktop-files](desktop-files), except the two that Fedora packages own. If the overlay replaces another Fedora file, add it to that exception in [build.py](build.py), or the package cannot be installed. Regenerate that list from the overlay before building whenever a SerrebiOS file is added or removed. Publish this package before building an image with updated integration files.

Use a clean output directory for a complete rebuild. For a partial release, retain the latest signed RPM of each unchanged package in $WORK/out/x86_64. Keep the signing key outside the checkout. Set GNUPGHOME to the private key directory and run `bash sign.sh`. The signing container has no network access.

## Publish

1. Push the packaging changes to both remotes. Create matching release tags named after RELEASE on [GitHub](https://github.com/serrebidev/SerrebiOS-Repo-DNF/releases) and [Forgejo](https://git.serrebiradio.com/serrebi/SerrebiOS-Repo-DNF/releases).
2. Upload each new signed RPM under its exact filename on both releases. Keep past release files available for clients with cached metadata.
3. Install [repository.conf](repository.conf) in the dnf.serrebiradio.com nginx configuration. Test with `nginx -t` before reloading. The web root is /var/www/serrebios-dnf. Serve only the public key, repository configuration, catalog and signed metadata there.
4. Publish the new hashed metadata files in repodata before repomd.xml and its detached signature. Preserve the old hashed files for clients with cached indexes. Use mode 755 for directories and 644 for files.
5. Run `bash verify.sh` to compare the public catalogs and verify the packages from each host. This downloads the full collection twice.

GitHub is the primary RPM host. Forgejo is the second DNF base URL. Both paths share the metadata server at dnf.serrebiradio.com.

## Automatic updates from GitHub

Packages track their originating GitHub releases. The **SerrebiOS DNF Auto-Update** scheduled task on the owner's PC runs [auto-update.ps1](auto-update.ps1) daily. It refreshes the [github.json](github.json) pins with [update.py](update.py), rebuilds the bundled apps (which always fetch their newest release), regenerates [desktop-files](desktop-files) from the current SerrebiOS overlay, and publishes a new signed release only when a package version or the overlay changed. Run `py update.py` by hand to check whether any pin has moved.
