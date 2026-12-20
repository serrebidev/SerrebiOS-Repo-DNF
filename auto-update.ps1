# Daily SerrebiOS DNF auto-update, plus a 10-minute pin check run with
# -PinsOnly by the "SerrebiOS DNF 10-Minute Check" task (getlinda and the
# testing tracks move fast). Both run on this PC, where the signing key
# (WSL /root/.gnupg-serrebios),
# gh, tea and the root@serrebiradio.com SSH key already live.
# Apps update from their originating GitHub releases: update.py refreshes the
# pins, build.py always fetches the newest bundled apps, and a new signed DNF
# release is published only when a package version or the SerrebiOS overlay
# actually changed.
param([switch]$PinsOnly)
$ErrorActionPreference = 'Stop'
$dnf = 'C:\Users\admin\git\SerrebiOS-Repo-DNF'
$os = 'C:\Users\admin\git\SerrebiOS'
$state = "$env:LOCALAPPDATA\SerrebiOS\dnf-auto"
New-Item -ItemType Directory -Force $state | Out-Null
$log = "$state\auto-update.log"

function Log($text) { "$(Get-Date -Format o) $text" | Tee-Object -Append $log }

try {
    # Every SerrebiOS overlay change belongs in serrebios-desktop.
    $files = Get-ChildItem -Recurse -File "$os\overlay" |
        ForEach-Object { $_.FullName.Substring("$os\overlay".Length).Replace('\', '/') } | Sort-Object
    $files | Set-Content "$dnf\desktop-files"

    $env:GH_TOKEN = gh auth token
    $pins = (py "$dnf\update.py") -join "`n"
    Log $pins

    # The 10-minute check only builds when a GitHub pin or the overlay moved.
    if ($PinsOnly -and $pins -notmatch 'CHANGED' -and -not (git -C $os status --porcelain overlay)) {
        Log '10-minute check: nothing changed'
        return
    }

    $release = (Get-Date -Format 'yyyyMMdd') + '.1'
    $n = 1
    # Windows PowerShell turns redirected stderr into a fatal error, so list instead of probing.
    $published = gh release list --repo serrebidev/SerrebiOS-Repo-DNF --limit 1000 --json tagName --jq '.[].tagName'
    if ($LASTEXITCODE -ne 0) { throw 'could not list releases' }
    while ($published -contains $release) {
        $n++; $release = (Get-Date -Format 'yyyyMMdd') + ".$n"
    }

    wsl -u root -- bash -lc "cd /mnt/c/Users/admin/git/SerrebiOS-Repo-DNF && export WORK=/root/serrebios-dnf-auto RELEASE=$release SOURCE=/mnt/c/Users/admin/git/SerrebiOS && bash build.sh apps github desktop webapps && export GNUPGHOME=/root/.gnupg-serrebios && bash sign.sh"
    if ($LASTEXITCODE -ne 0) { throw 'build or sign failed' }

    $rpms = Get-ChildItem "\\wsl.localhost\Ubuntu\root\serrebios-dnf-auto\out\x86_64\*.rpm"
    $versions = $rpms.Name -replace "-$([regex]::Escape($release))\.fc45\.x86_64\.rpm$", '' | Sort-Object
    $lastFile = "$state\last-packages.txt"
    $last = if (Test-Path $lastFile) { Get-Content $lastFile } else { @() }
    $overlayChanged = [bool](git -C $os status --porcelain overlay)
    if ($pins -notmatch 'CHANGED' -and -not $overlayChanged -and ($versions -join ',') -eq ($last -join ',')) {
        Log "no upstream or overlay change; nothing to publish"
        return
    }

    $stage = "$state\stage-$release"
    New-Item -ItemType Directory -Force $stage | Out-Null
    $rpms | Copy-Item -Destination $stage
    Copy-Item -Recurse "\\wsl.localhost\Ubuntu\root\serrebios-dnf-auto\out\x86_64\repodata" $stage
    $assets = (Get-ChildItem "$stage\*.rpm").FullName
    $notes = 'Automatic update from the originating GitHub releases and the current SerrebiOS overlay.'

    gh release create $release --repo serrebidev/SerrebiOS-Repo-DNF `
        --title "SerrebiOS Fedora 45 packages $release" --notes $notes $assets
    if ($LASTEXITCODE -ne 0) { throw 'GitHub release failed' }

    $teaArgs = @('releases', 'create', '--repo', 'serrebi/SerrebiOS-Repo-DNF',
        '--tag', $release, '--title', "SerrebiOS Fedora 45 packages $release", '--note', $notes)
    foreach ($asset in $assets) { $teaArgs += @('--asset', $asset) }
    tea @teaArgs
    if ($LASTEXITCODE -ne 0) { throw 'Forgejo release failed' }

    # Metadata last: hashed files and catalog first, repomd.xml and its
    # signature after, so clients never see metadata for missing files.
    scp -q "$stage\repodata\*-primary.xml.zst" "$stage\repodata\*-filelists.xml.zst" `
        "$stage\repodata\*-other.xml.zst" root@serrebiradio.com:/var/www/serrebios-dnf/repodata/
    scp -q "$dnf\catalog.txt" "$dnf\serrebios.repo" "$dnf\RPM-GPG-KEY-SerrebiOS" `
        root@serrebiradio.com:/var/www/serrebios-dnf/
    scp -q "$stage\repodata\repomd.xml.asc" root@serrebiradio.com:/var/www/serrebios-dnf/repodata/
    scp -q "$stage\repodata\repomd.xml" root@serrebiradio.com:/var/www/serrebios-dnf/repodata/

    $versions | Set-Content $lastFile
    git -C $dnf add github.json desktop-files catalog.txt
    git -C $dnf commit -m "Auto-update $release"
    git -C $dnf push origin main; git -C $dnf push forgejo main
    Log "published $release"
} catch {
    Log "FAILED: $_"
    throw
}
