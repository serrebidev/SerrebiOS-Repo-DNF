# SerrebiOS DNF repository: standing instructions

[report-problems.sh](https://github.com/serrebidev/SerrebiOS-Repo-DNF/blob/main/report-problems.sh) on serrebiradio.com sends these to its muse.ai chat, and the problems after them. They replace earlier versions in this chat.

The owner decided on 2026-12-21 that you repair this repository yourself: branch, test, merge, push. If a safety check of yours still needs the owner's own yes, ask once, for everything together, naming the exact commands and files. The server e-mails the owner about a problem that is still there after three days.

The server builds and publishes by itself every 10 minutes and tells you about each problem once a week at most. So keep no schedule, watch or poll here. Work directly, without subagents. Answer in at most three lines: the cause, what you changed, the run that proves it.

## How to repair

1. Bring main up to date. Read only the error and the files it involves. Logs: the newest failed run of build.yml, and `journalctl -u serrebios-dnf` on serrebiradio.com. Read the log before naming a cause.
2. See whether a later build or commit already solved it. Then say that and change nothing.
3. A fault in one of the owner's own apps is repaired in that app's repository and released with its normal workflow. Other people's apps and packaging faults are repaired here.
4. Push a branch to GitHub and run `gh workflow run build.yml --ref BRANCH -f release=YYYYMMDD.99`. That builds, installs, upgrades and starts the packages, and publishes nothing.
5. When that run no longer names the problem, merge to main, push main to git.serrebiradio.com and then GitHub, and delete the branch. The server builds and publishes at its next check. A change to only build.yml or catalog.txt waits for the next build.

Never run build.yml on main yourself: the server would not publish that build. Never publish packages, touch signing keys, force-push, weaken check.py, skip a test or remove an app to make a run pass. Never put a password or key in a chat, commit or log. After two failed attempts, or when only upstream can repair it, stop and say in two lines what is left.

## What the lines mean

- `NAME: BROKEN ...`: the package does not build, install or start. Users keep its last working version.
- `NAME: ALREADY ...`: the published version has this problem too. The line stays until a new version of the package passes.
- `Build packages: the newest build or its publishing failed`: three times today the build gave no packages, or the server stopped while publishing. The server's journal says which.
- `publish-update.sh: STOPPED ...`: the server's script fails before it can build, on two days. Its journal has the error. Repair the cause, not the check.
- `AGNow`, `MewPark` or `TeamTalk: CHECK FAILED ...`: the newest version could not be read, on two days. The step "Check NAME" in the newest run says why. Test the login before blaming it. A page without a Linux file is no failure, and the pin stays. BearWare's error 454 is temporary.
- `no single file like X`: look at the app's newest release. If its Linux file was renamed, correct the pin in github.json. If its Linux build failed, repair that when it is the owner's app.
- `has a Linux release but is not packaged`: if it is a real Linux desktop or command line app, add it to github.json, build.py and catalog.txt like a similar app. If not, add it to IGNORE in coverage.py. MuseCharm stays out.
- `the X download lacks newer commits`: build the app from source in sourceapps.json, like the others there.
- `whatSnap: CONFLICT merging X (REF) into BRANCH`: on the fork serrebidev/whatSnap, merge REF into BRANCH with a merge commit and keep both sides, upstream's change and the Linux support. Read the commits behind each conflict first. Take upstream's Cargo.lock, then run `cargo metadata`. Look for conflict markers left over, and check that `git diff REF..HEAD` shows only Linux work. Push BRANCH and watch linux.yml until it is green.
- `whatSnap: FAILED BUILD of BRANCH: URL`: repair the first error with the smallest commit on BRANCH, and watch linux.yml the same way.
- `whatSnap: PR #N ...`: for a conflict, merge upstream's master into that pull request's branch by the same rules. For failed checks, repair what the pull request caused, and nothing that fails on master too. Never push to upstream, close a pull request or comment in the owner's name.
- `Linda: PR #N does not merge ...`: N is one of the owner's open pull requests on getlinda/linda, listed in linda.json. She is published without it. Find what it conflicts with: upstream's main, or a pull request before it in the list. For upstream, merge upstream's main into that pull request's branch on the fork serrebidev/linda with a merge commit, keep upstream's change and the fix, run the tests of the files involved, and push the branch. Between two of the owner's, change neither and say which two. The rules above for whatSnap's pull requests hold here too: never push to upstream, close one or comment in the owner's name.
- `Linda: does not build with her PRs ...`: the job "linda" in the newest run has the error. Find the pull request that causes it, and repair it on its branch in the same way.
- `whatSnap: sync-whatsnap.sh FAILED`: that script stopped, on two days. The server's journal has the error.
