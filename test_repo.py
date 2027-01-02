"""Run with: python3 -m unittest"""
import contextlib
import hashlib
import http.client
import importlib.util
import io
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

import check
import coverage
import linda
import update


def release(tag, *names, prerelease=False, state="uploaded"):
    return {"tag_name": tag, "prerelease": prerelease,
            "assets": [{"name": n, "digest": "sha256:" + n, "state": state} for n in names]}


class Pins(unittest.TestCase):
    def run_main(self, pins, fetch):
        with mock.patch.multiple(update, pins=pins, fetch=fetch, changed=[], pins_path=mock.Mock()), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            update.main()
        return out.getvalue(), err.getvalue()

    def test_half_uploaded_release_keeps_its_pin_and_the_others_move(self):
        pins = {"A": ["v1.0", "A-v1.0-linux.tar.gz", "x"], "B": ["v1.0", "B-v1.0-linux.tar.gz", "x"]}
        out, err = self.run_main(pins, lambda url, headers: release("v1.1", "A.exe") if "/A/" in url
                                 else release("v1.1", "B-v1.1-linux.tar.gz"))
        self.assertEqual((pins["A"][0], pins["B"][0]), ("v1.0", "v1.1"))
        self.assertIn("CHANGED", out)
        self.assertIn("A: no single file", err)

    def test_cut_off_answer_does_not_stop_the_other_apps(self):
        def fetch(url, headers):
            if "/A/" in url:
                raise http.client.IncompleteRead(b"")
            return release("v1.1", "B-v1.1.zip")
        pins = {"A": ["v1.0", "A-v1.0.zip", "x"], "B": ["v1.0", "B-v1.0.zip", "x"]}
        self.run_main(pins, fetch)
        self.assertEqual((pins["A"][0], pins["B"][0]), ("v1.0", "v1.1"))

    def test_unfinished_upload_is_ignored(self):
        self.assertIsNone(update.find_asset(release("v2", "A-v2.zip", state="starter"), "v1", "A-v1.zip"))

    def test_rate_limit_never_selects_a_prerelease(self):
        def fetch(url, headers):
            if url.endswith("/latest"):
                raise urllib.error.HTTPError(url, 403, "limit", {}, None)
            return [release("v2-beta", "A-v2-beta.zip", prerelease=True)]
        pins = {"A": ["v1", "A-v1.zip", "x"]}
        self.run_main(pins, fetch)
        self.assertEqual(pins["A"][0], "v1")

    def test_second_file_of_a_stable_release_is_not_testing(self):
        urls = []
        self.run_main({"o/R@addon": ["v1", "R-v1.zip", "x"], "o/R@testing": ["v1", "R-v1.zip", "x"]},
                      lambda url, headers: urls.append(url) or (release("v1", "R-v1.zip") if url.endswith("latest")
                                                                else [release("v1", "R-v1.zip")]))
        self.assertEqual([u.rpartition("/")[2] for u in urls], ["latest", "releases?per_page=10"])

    def test_fabric_api_follows_the_mods_minecraft(self):
        def fetch(url, headers):
            if "fabric-api" in url:
                return [release(t, f"fabric-api-{t}.jar") for t in ("0.9.0+26.3", "0.8.0+26.4", "0.7.0+26.3")]
            return release("v2.0+mc26.4", "united-2.0+mc26.4.jar")
        pins = {"FabricMC/fabric-api": ["0.7.0+26.3", "fabric-api-0.7.0+26.3.jar", "x"],
                "blindgoofball/united-Minecraft": ["v1.0+mc26.3", "united-1.0+mc26.3.jar", "x"]}
        self.run_main(pins, fetch)
        self.assertEqual(pins["FabricMC/fabric-api"][0], "0.8.0+26.4")

    def test_whatsnap_moves_upstream_once_it_has_the_linux_file(self):
        name, upstream = "whatSnap-linux-x86_64.tar.gz", "aryanchoudharypro/whatSnap"
        for files, owner, tag in ((["whatSnap.zip"], "whatSnap", "linux-v0.2.9"), (["whatSnap.tar.gz"], upstream, "latest")):
            pins = {"whatSnap": ["linux-v0.2.8", name, "x"]}
            self.run_main(pins, lambda url, headers: release("latest", *files) if upstream in url
                          else release("linux-v0.2.9", name))
            self.assertEqual({k: v[0] for k, v in pins.items()}, {owner: tag})


class Sona(unittest.TestCase):
    def pin_after(self, date, app="sona-tools", branch="behind"):
        """The app's pin after sona-tools last changed on date, with our own branch ahead of upstream or behind it."""
        def urlopen(request, timeout):
            if "/compare/" in request.full_url:
                newest = {"sha": "c" * 40, "commit": {"committer": {"date": date}}}
                return io.StringIO(json.dumps({"status": branch, "commits": [newest]}))
            found = {"sha": "b" * 40, "commit": {"committer": {"date": date}}}
            return io.StringIO(json.dumps([found] if "path=" in request.full_url else found))
        pins = {app: ["r", "a" * 40, "20261222"] for app in json.loads(Path("sona.json").read_text())}
        saved = []
        with mock.patch("urllib.request.urlopen", urlopen), \
                mock.patch.object(subprocess, "check_output", lambda *a, **k: "a" * 40 + "\tHEAD"), \
                mock.patch.object(Path, "read_text", lambda *a, **k: json.dumps(pins)), \
                mock.patch.object(Path, "write_text", lambda self, text: saved.append(text)), \
                contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path("sona.py")
        return json.loads(saved[0])[app][1:] if saved else None

    def test_only_a_change_to_the_packaged_files_is_an_update(self):
        self.assertIsNone(self.pin_after("2026-12-20T22:58:10Z"))
        self.assertEqual(self.pin_after("2026-12-23T01:00:00Z"), ["b" * 40, "20261223"])

    def test_our_branch_is_built_only_while_it_is_ahead_of_upstream(self):
        self.assertEqual(self.pin_after("2026-12-23T01:00:00Z", "sona-telegram", "ahead"), ["c" * 40, "20261223"])
        self.assertEqual(self.pin_after("2026-12-23T01:00:00Z", "sona-telegram", "diverged"), ["a" * 40, "20261222"])


class PullRequest(unittest.TestCase):
    def pin_after(self, pull):
        """What sourceapps.py leaves in linda.json when GitHub answers pull for pull request 7."""
        saved = []

        def answer(request, timeout):
            data = pull if "/pulls/7" in request.full_url else {"commit": {"committer": {"date": "2026-12-24T01:00:00Z"}}}
            return contextlib.nullcontext(io.StringIO(json.dumps(data)))
        with mock.patch("sys.argv", ["sourceapps.py", "linda.json"]), mock.patch("urllib.request.urlopen", answer), \
                mock.patch("subprocess.check_output", return_value="c" * 40 + "\tHEAD\n"), mock.patch("time.sleep"), \
                mock.patch.object(Path, "read_text", lambda self: json.dumps({"linda": ["https://github.com/o/r", "a" * 40, "20261223", 7]})), \
                mock.patch.object(Path, "write_text", lambda self, text: saved.append(text)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            runpy.run_path("sourceapps.py")
        return json.loads(saved[0])["linda"][1:] if saved else None

    def test_an_open_pull_request_is_included_until_it_is_merged_or_closed(self):
        self.assertEqual(self.pin_after({"state": "open", "mergeable": True, "merge_commit_sha": "b" * 40}), ["b" * 40, "20261224", 7])
        self.assertEqual(self.pin_after({"state": "closed", "mergeable": None, "merge_commit_sha": "b" * 40}), ["c" * 40, "20261224"])

    def test_the_pin_stays_when_it_conflicts_or_github_is_not_ready(self):
        for mergeable in (False, None):
            self.assertIsNone(self.pin_after({"state": "open", "mergeable": mergeable, "merge_commit_sha": "b" * 40}))


class PullRequests(unittest.TestCase):
    def pins_after(self, pulls):
        """What sourceapps.py leaves in linda.json, which has upstream's newest commit and pull requests 7 and 8."""
        saved = []

        def answer(request, timeout):
            number = request.full_url.rsplit("/", 1)[1]
            if number in "78" and number not in pulls:
                raise OSError("no answer")
            data = pulls.get(number, {"commit": {"committer": {"date": "2026-12-24T01:00:00Z"}}})
            return contextlib.nullcontext(io.StringIO(json.dumps(data)))
        pins = {"linda": ["https://github.com/o/r", "a" * 40, "20261224", {"7": "7" * 40, "8": "8" * 40}]}
        with mock.patch("sys.argv", ["sourceapps.py", "linda.json"]), mock.patch("urllib.request.urlopen", answer), \
                mock.patch("subprocess.check_output", return_value="a" * 40 + "\tHEAD\n"), \
                mock.patch.object(Path, "read_text", lambda self: json.dumps(pins)), \
                mock.patch.object(Path, "write_text", lambda self, text: saved.append(text)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            runpy.run_path("sourceapps.py")
        return json.loads(saved[0])["linda"][1:] if saved else None

    def test_each_is_followed_until_it_is_merged_or_closed(self):
        def pull(state, sha):
            return {"state": state, "head": {"sha": sha * 40}}
        self.assertIsNone(self.pins_after({"7": pull("open", "7"), "8": pull("open", "8")}))
        self.assertEqual(self.pins_after({"7": pull("open", "9"), "8": pull("open", "8")}),
                         ["a" * 40, "20261224", {"7": "9" * 40, "8": "8" * 40}])
        self.assertEqual(self.pins_after({"7": pull("closed", "7"), "8": pull("open", "8")}),
                         ["a" * 40, "20261224", {"8": "8" * 40}])
        self.assertEqual(self.pins_after({"7": pull("closed", "7"), "8": pull("closed", "8")}), ["a" * 40, "20261224"])
        self.assertEqual(self.pins_after({"8": pull("open", "9")}), ["a" * 40, "20261224", {"7": "7" * 40, "8": "9" * 40}])

    def test_one_that_conflicts_is_left_out(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            repo, git = Path(folder, "repo"), ["git", "-C", str(Path(folder, "repo")), "-c", "user.name=t", "-c", "user.email=t@t"]

            def commit(name, text):
                (repo / name).write_text(text)
                subprocess.run([*git, "add", name], check=True)
                subprocess.run([*git, "commit", "-q", "-m", name], check=True)
                return subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()

            def pull(name, text):
                subprocess.run([*git, "checkout", "-q", "--detach", base], check=True)
                return commit(name, text)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run([*git, "config", "uploadpack.allowAnySHA1InWant", "true"], check=True)
            base = commit("a", "old")
            pulls = {"1": pull("b", "one"), "2": pull("a", "two"), "3": pull("c", "three"), "4": "f" * 40}
            newest = pull("a", "new")
            work = Path(folder, "work")
            self.assertEqual(linda.merge(f"file://{repo}", newest, pulls, work), ["2", "4"])
            self.assertEqual({path.name: path.read_text() for path in work.iterdir() if path.is_file()}, {"a": "new", "b": "one", "c": "three"})


class Hearthstone(unittest.TestCase):
    def test_apply_fetches_the_current_patch_and_falls_back_to_the_staged_one(self):
        spec = importlib.util.spec_from_file_location("access", "hearthstone-access.py")
        access = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(access)

        def patch(path, text):
            with zipfile.ZipFile(path, "w") as archive:
                for folder in ("Accessibility", "Hearthstone_Data", "Strings"):
                    archive.writestr(f"patch/{folder}/a.txt", text)
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            staged, game = Path(folder, "staged.zip"), Path(folder, "game")
            game.mkdir()
            patch(staged, "old")
            access.STAGED, access.GAME_CANDIDATES = staged, (game,)
            with mock.patch.object(access, "stage", side_effect=SystemExit(1)):
                access.apply_patch()
            self.assertEqual((game / "Strings/a.txt").read_text(), "old")
            with mock.patch.object(access, "stage", lambda: patch(staged, "new")):
                access.apply_patch()
            self.assertEqual((game / "Strings/a.txt").read_text(), "new")


class Coverage(unittest.TestCase):
    def test_linux_files(self):
        for name in ("BlindFB.tar.gz", "App-linux-x64.zip", "app_1_amd64.deb", "remote.orca-ext"):
            self.assertTrue(coverage.is_linux(name), name)
        for name in ("MuseCharm.zip", "fb-aarch64-darwin.tar.gz", "x-linux.nvda-addon", "BlindFB.tar.gz.minisig"):
            self.assertFalse(coverage.is_linux(name), name)

    def test_a_release_file_that_was_replaced_is_checked_against_its_new_checksum(self):
        import ast
        import urllib.request
        code = ast.parse(Path("build.py").read_text(encoding="utf8"))
        code.body = [one for one in code.body if getattr(one, "name", "") in ("download", "release_file")]
        new = hashlib.sha256(b"new").hexdigest()
        digests = ["sha256:" + new]
        names = {"hashlib": hashlib, "urllib": urllib, "github_json": lambda _: {"assets": [
            {"name": "other", "digest": "x"}, {"name": "app.tar.gz", "digest": digests[0]}]}}
        exec(compile(code, "build.py", "exec"), names)
        with tempfile.TemporaryDirectory() as folder, mock.patch("urllib.request.urlretrieve", lambda _, path: path.write_bytes(b"new")):
            path = Path(folder, "app.tar.gz")
            names["release_file"]("a/b", "latest", "app.tar.gz", path, "0" * 64)
            self.assertEqual(path.read_bytes(), b"new")
            digests[0] = "sha256:" + "1" * 64  # neither the pin nor GitHub knows this file
            with self.assertRaises(ValueError):
                names["release_file"]("a/b", "latest", "app.tar.gz", path, "0" * 64)

    def test_a_download_older_than_its_source_is_reported(self):
        def commit(message):
            return {"commit": {"message": message, "committer": {"date": "2026-12-20T00:00:00Z"}}}

        with mock.patch.object(coverage, "gh", return_value=json.dumps({
                "target_commitish": "9" * 40, "assets": [], "commits": [commit("Fix the keys")]})), \
                mock.patch("builtins.print") as said:
            coverage.stale({"one/App": ["latest", "a.tar.gz", ""], "one/Stable": ["v1", "a.tar.gz", ""]})
        self.assertEqual(said.call_count, 1)
        self.assertNotRegex(said.call_args.args[0], r" \d+ ")  # the same words each day, or it never counts as lasting
        self.assertEqual(coverage.lagging([commit("ci: faster"), commit("Merge pull request #1")]), 0)


class Added(unittest.TestCase):
    def test_an_update_does_not_make_an_old_package_new(self):
        import added
        log = '@2026-12-19\n@@ -0,0 +1,2 @@\n+{\n+  "a": "1 x",\n@2026-12-22\n+  "b": "1 x",\n@2026-12-24\n-  "a": "1 x",\n+  "a": "2 y",\n'
        self.assertEqual(added.added(log), [("b", "2026-12-22"), ("a", "2026-12-19")])


class Check(unittest.TestCase):
    def test_braille_auth_ignores_examples_and_preserves_local_settings(self):
        source = Path("build.py").read_text()
        start = source.index("if [ -f /etc/brltty.conf ]")
        script = source[start:source.index("\nfi", start) + 3].replace("/etc/brltty.conf", "brltty.conf")
        with tempfile.TemporaryDirectory() as folder:
            conf = Path(folder) / "brltty.conf"
            example = "#api-parameters Auth=keyfile:/etc/brlapi.key\n"
            conf.write_text(example)
            for _ in range(2):
                subprocess.run(["sh", "-ec", script], cwd=folder, check=True)
            self.assertEqual(conf.read_text(), example + "api-parameters Auth=keyfile:/etc/brlapi.key+user:1000+user:lightdm+polkit\n")
            for value in ("  api-parameters Auth=group:braille", "api-parameters Host=:0,auth=polkit"):
                conf.write_text(value + "\n")
                subprocess.run(["sh", "-ec", script], cwd=folder, check=True)
                self.assertEqual(conf.read_text(), value + "\n")


    def test_backgrounds_stands_in_for_the_wallpaper_packages(self):
        build = Path("build.py").read_text()
        for name in ("f40-backgrounds-mate", "f40-backgrounds-base", "f45-backgrounds-base",
                     "desktop-backgrounds-compat"):
            self.assertIn(f"Provides: {name} =", build)
            self.assertIn(f"Conflicts: {name}\n", build)
            self.assertIn(f"Obsoletes: {name}\n", build)
        self.assertIn('package("serrebios-backgrounds", "1"', build)
        self.assertIn("/usr/share/backgrounds/default.jxl", build)
        self.assertIn("backgrounds", Path(".github/workflows/build.yml").read_text())

    def test_desktop_leaves_fedora_owned_autostart_files_to_the_image(self):
        build = Path("build.py").read_text()
        for name in ("geoclue-demo-agent", "liveinst-setup", "org.gnome.Evolution-alarm-notify"):
            self.assertIn(f'"/etc/xdg/autostart/{name}.desktop"', build)

    def test_the_check_container_has_a_system_bus_and_retries_the_old_install(self):
        self.assertIn("dbus-daemon --system --fork", check.INSIDE)
        self.assertIn('sleep 20; dnf5 -qy --disable-repo=new --refresh install "$name"', check.INSIDE)

    def test_incomplete_check_cannot_report_success(self):
        for code, text in [(1, "OK"), (0, "starting"), (125, "ALREADY failed")]:
            with self.subTest(code=code, text=text), mock.patch.object(subprocess, "run",
                    return_value=subprocess.CompletedProcess([], code, text, "interrupted")):
                verdict = check.check(Path("app-1-2.fc45.x86_64.rpm"))[2]
                self.assertTrue(verdict.startswith("BROKEN"), verdict)


    def test_linda_packages_only_what_the_nix_cache_does_not_have(self):
        references = {"glibc": [], "espeak": ["glibc"], "python": ["glibc"], "linda": ["espeak", "python"]}
        cached = {"glibc": True, "espeak": False, "python": True, "linda": False}
        self.assertEqual(linda.split(references, cached), (["espeak", "linda"], ["glibc", "python"]))

    def test_a_change_to_how_linda_is_packaged_is_published(self):
        before = linda.key("a" * 40)
        self.assertNotEqual(before, linda.key("b" * 40))
        text = Path("build.py").read_text()
        for old, same in (("Linda is now $path", False), ("def steam():", True)):
            self.assertIn(old, text)
            with mock.patch.object(Path, "read_text", return_value=text.replace(old, old + "#")):
                self.assertEqual(linda.key("a" * 40) == before, same)

    def test_steam_packages_are_published_only_with_the_same_steam_files(self):
        old = "@old serrebios-steam-access\nserrebios-steam-files(1)\n@old game\nserrebios-steam-files(1)\n@old other\nglibc\n"
        new = "@new serrebios-steam-access\nserrebios-steam-files(2)\n@new game\nserrebios-steam-files(2)\n@new other\nglibc\n"
        self.assertEqual(check.steam(new + old, []), [])
        self.assertEqual(check.steam(new + old, ["game"]), ["serrebios-steam-access"])
        self.assertEqual(check.steam("@new game\nserrebios-steam-files(2)\n" + old, []), ["game"])  # the other did not build
        self.assertEqual(check.steam("@new game\nserrebios-steam-files(1)\n" + old, []), [])
        self.assertEqual(check.steam("@new other\nglibc\n" + old, ["other"]), [])

    def test_packages_that_need_each_other_are_held_back_as_sets(self):
        names = ["evolution", "evolution-data-server", "evolution-ews", "gnome-online-accounts-libs", "mason-fastgh", "mate-panel", "mate-panel-libs", "mate-media", "libwnck3", "serrebios-gvfs-google"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "")), \
                mock.patch.object(check, "check", lambda rpm: (n := rpm.name.rsplit("-", 2)[0], rpm, "BROKEN x" if n in ("evolution-ews", "mate-panel-libs", "serrebios-gvfs-google") else "OK")):
            Path("out/x86_64").mkdir(parents=True)
            for name in names:
                Path(f"out/x86_64/{name}-2-20270101.1.fc45.x86_64.rpm").touch()
            Path("out/published.json").write_text(json.dumps(dict.fromkeys(names, "2 new")))
            Path("published.json").write_text(json.dumps(dict.fromkeys(names, "1 old")))
            check.main(Path("out"))
            self.assertEqual(json.loads(Path("out/published.json").read_text()), {**dict.fromkeys(names, "1 old"), "mason-fastgh": "2 new"})
            self.assertEqual([p.name[:12] for p in Path("out/x86_64").iterdir()], ["mason-fastgh"])


class Changed(unittest.TestCase):
    def test_recommendations_alone_can_trigger_a_desktop_update(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("sys.argv", ["changed.py", folder]), \
                contextlib.redirect_stdout(io.StringIO()):
            output = Path(folder)
            (output / "x86_64").mkdir()
            script = shutil.copyfile("changed.py", output / "changed.py")
            rpm = output / "x86_64/serrebios-desktop-1-2.fc45.x86_64.rpm"
            for recommends, changed in [(b"voice", True), (b"voice", False), (b"voice drive", True)]:
                def query(command, text=False):
                    if text:
                        return "serrebios-desktop 1 0"
                    return recommends if "RECOMMENDNEVRS" in command[-2] else b"same"

                rpm.touch()
                with mock.patch.object(subprocess, "check_output", query):
                    runpy.run_path(str(script))
                self.assertEqual(rpm.exists(), changed)
                rpm.unlink(missing_ok=True)


    def test_an_app_that_was_not_built_again_stays_published(self):
        def rpm(command, text=False):
            return "new 2 0" if text else b"contents"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(subprocess, "check_output", rpm), \
                mock.patch("sys.argv", ["changed.py", folder]), contextlib.redirect_stdout(io.StringIO()):
            output = Path(folder)
            (output / "x86_64").mkdir()
            (output / "x86_64/new-2-1.x86_64.rpm").touch()
            script = shutil.copyfile("changed.py", output / "changed.py")
            (output / "published.json").write_text(json.dumps({"same": "1 abc", "moved": "1 abc", "gone": "1 abc"}))
            (output / "same-key").write_text("abc")
            (output / "moved-key").write_text("def")
            runpy.run_path(str(script))
            self.assertEqual(sorted(json.loads((output / "published.json").read_text())), ["new", "same"])

    @unittest.skipUnless(shutil.which("rpm"), "needs rpm")
    def test_an_older_version_is_held_back_and_named(self):
        real = subprocess.check_output
        for version, epoch, kept in (("2.0", 0, False), ("2.0", 1, True), ("20261231000000", 0, True)):
            def rpm(command, text=False):
                if "--eval" in command:
                    return real(command, text=text)
                return f"app {version} {epoch}" if text else b"contents"
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(subprocess, "check_output", rpm), \
                    mock.patch("sys.argv", ["changed.py", folder]), contextlib.redirect_stdout(io.StringIO()):
                output = Path(folder)
                (output / "x86_64").mkdir()
                file = output / "x86_64/app-1-1.x86_64.rpm"
                file.touch()
                script = shutil.copyfile("changed.py", output / "changed.py")
                (output / "published.json").write_text('{"app": "20261229054753 abc"}')
                runpy.run_path(str(script))
                self.assertEqual(file.exists(), kept)
                self.assertEqual((output / "failed").exists(), not kept)
                self.assertEqual(json.loads((output / "published.json").read_text())["app"].endswith(" abc"), not kept)


class Civ5(unittest.TestCase):
    """The game's own files must survive the mod, in every order of setup, repair and removal."""

    def setUp(self):
        import steam_game
        spec = importlib.util.spec_from_file_location("civ5_access", Path(__file__).parent / "civ5-access.py")
        self.civ5 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.civ5)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.steam = Path(folder.name)
        apps = self.steam / "steamapps"
        self.apps = apps
        self.game = apps / "common/Civ 5"
        # Other case than the mod's archives use.
        self.stock = {"lua51_Win32.dll": b"stock lua", "assets/dlc/Expansion2/CvGameCore_Expansion2.dll": b"stock engine",
                      "assets/dlc/Expansion2/Civ5XP2_Opening_Movie_en_US.wmv": b"stock film", "CivilizationV.exe": b"game"}
        self.put(self.stock)
        self.documents = apps / "compatdata/8930/pfx/drive_c/users/steamuser/Documents/My Games/Sid Meier's Civilization 5"
        (self.documents / "cache").mkdir(parents=True)
        (self.documents / "cache/old.db").touch()
        (apps / "appmanifest_8930.acf").write_text('"AppState"\n{\n"StateFlags"\t"4"\n"installdir"\t"Civ 5"\n}')
        self.version = "1"
        for patch in (mock.patch.object(steam_game, "STEAM", self.steam), mock.patch.object(self.civ5, "fetch", self.fetch), mock.patch.object(self.civ5, "running", lambda: False),
                      contextlib.redirect_stdout(io.StringIO())):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)

    def put(self, files):
        for name, data in files.items():
            (self.game / name).parent.mkdir(parents=True, exist_ok=True)
            (self.game / name).write_bytes(data)

    def fetch(self, url, path, digest=None):
        mod = {"core-blind": {"CivVAccess_2.Civ5Pkg": b"mod " + self.version.encode(), "UI\\FrontEnd\\Menu.lua": b"menu"}, "engine": {"CvGameCore_Expansion2.dll": b"CivVAccess"},
               "runtime": {"lua51_Win32.dll": b"lua51_original.dll", "Tolk.dll": b"tolk"},
               "cinematics": {"Civ5XP2_Opening_Movie_en_US.wmv": b"described", "Civ5XP2_Opening_Movie_de_DE.wma": b"described"}}
        if digest is None:
            Path(path).write_text(json.dumps({"manifestVersion": 2, "version": self.version, "artifacts": [
                {"id": name, "file": name, "sha256": "x"} for name in mod]}))
        else:
            with zipfile.ZipFile(path, "w") as file:
                for name, data in mod[url.rsplit("/", 1)[1]].items():
                    info = zipfile.ZipInfo("x")
                    info.filename = name  # ZipInfo itself would change the backslashes on Windows
                    file.writestr(info, data)

    def files(self):
        return {path.relative_to(self.game).as_posix(): path.read_bytes() for path in self.game.rglob("*") if path.is_file()}

    def test_install_repair_update_and_remove(self):
        game, documents = self.civ5.folders(self.apps)
        self.assertEqual((game, documents), (self.game, self.documents))
        self.civ5.install(game, documents)
        files = self.files()
        self.assertNotIn("Assets", [path.name for path in self.game.iterdir()])
        self.assertEqual(files["lua51_original.dll"], b"stock lua")
        self.assertEqual(files["assets/dlc/DLC_CivVAccess/UI/FrontEnd/Menu.lua"], b"menu")
        self.assertEqual(files["assets/dlc/Expansion2/CvGameCore_Expansion2.dll"], b"CivVAccess")
        self.assertEqual(list((self.documents / "cache").iterdir()), [])
        # Steam verified the files, and then a new version of the mod comes.
        self.put(self.stock)
        self.civ5.install(game, documents)
        self.assertEqual(self.files(), files)
        self.version = "2"
        self.civ5.install(game, documents)
        self.assertEqual(self.files()["assets/dlc/DLC_CivVAccess/CivVAccess_2.Civ5Pkg"], b"mod 2")
        self.civ5.remove(game, documents)
        self.assertEqual(self.files(), self.stock)

    def test_refuses_what_it_cannot_undo(self):
        for name, data in (("lua51_Win32.dll", b"lua51_original.dll"), ("assets/dlc/VPUI/file", b"")):
            self.put({name: data})
            before = self.files()
            with self.assertRaises(self.civ5.Stop):
                self.civ5.install(self.game, self.documents)
            self.assertEqual(self.files(), before)
            self.put(self.stock)

    def test_native_game(self):
        (self.game / "lua51_Win32.dll").unlink()
        with self.assertRaisesRegex(self.civ5.Stop, "Windows version"):
            self.civ5.check(self.game)


class StreetFighter(unittest.TestCase):
    """An update of the mod must keep the player's settings, and the game must start whatever happens to the mod."""

    def test_install_update_and_start(self):
        spec = importlib.util.spec_from_file_location("sfv_access", Path(__file__).parent / "sfv-access.py")
        sfv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sfv)
        version = "1"

        def release(*_, **_more):
            return io.BytesIO(json.dumps({"tag_name": version, "assets": [
                {"name": "mod.zip", "size": 1, "digest": "sha256:x", "browser_download_url": "mod"}]}).encode())

        def fetch(_url, path, _digest):
            with zipfile.ZipFile(path, "w") as file:
                for name in ("run.py", "python/pythonw.exe", f"only-{version}"):
                    file.writestr("SFV Access/" + name, version)

        command = ["proton", "waitforexitandrun", "/games/StreetFighterV/StreetFighterV.exe", "-lowspec"]
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(sfv, "MOD", Path(folder, "mod")), mock.patch.object(sfv, "HERE", Path(__file__).parent), \
                mock.patch.object(sfv, "fetch", fetch), mock.patch.object(sfv.urllib.request, "urlopen", release), \
                mock.patch.object(sfv.shutil, "which", lambda _: None):
            self.assertEqual(sfv.with_mod(command), command)
            sfv.install()
            (sfv.MOD / "settings.json").write_text("mine")
            (sfv.MOD / "snapshots").mkdir()
            version = "2"
            sfv.install()
            self.assertEqual(sorted(path.name for path in sfv.MOD.iterdir()),
                             ["only-2", "python", "run.py", "serrebios-version", "settings.json", "snapshots"])
            self.assertEqual((sfv.MOD / "settings.json").read_text(), "mine")
            self.assertEqual([path.name for path in Path(folder).iterdir()], ["mod"])
            started = sfv.with_mod(command)
            self.assertEqual((started[:2], started[-2:]), (command[:2], command[2:]))
            self.assertEqual(started[2], str(sfv.MOD / "python/pythonw.exe"))
            self.assertTrue((sfv.MOD / "sfv-linda.py").exists())


class GameAccess(unittest.TestCase):
    """The game's own files and the player's settings must survive the mod, and an unknown mod is not overwritten."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("game_access", Path(__file__).parent / "game-access.py")
        self.games = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.games)

    def test_sc2_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.input", return_value="") as ask, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp).resolve()
            player = folder / "user/Soulcalibur II"
            (player / "logs").mkdir(parents=True)
            (player / "saves").mkdir()
            (player / "saves/progress").write_text("original")
            log = player / "logs/game.log"
            log.write_text("host-crash")
            self.games.sc2_recovery(folder)
            ask.assert_not_called()
            log.write_text("recomp stop: save:journal-unreadable (the save folder couldn't be opened) exit_code=2")
            self.games.sc2_recovery(folder)
            self.assertTrue((player / "saves/progress").is_file())
            ask.return_value = "YES"
            self.games.sc2_recovery(folder)
            self.assertFalse((player / "saves").exists())
            (player / "saves").mkdir()
            self.games.sc2_recovery(folder)
            self.assertTrue((player / "saves").exists())
            self.assertEqual((player / "saves.before-recovery/progress").read_text(), "original")

    def test_port_mods(self):
        games = self.games
        for name, asset, launcher in (
            ("mk9-access", "MK9Access-1.0.30.zip", "mk9.exe"),
            ("budokai1-access", "Budokai1Access.zip", "Play Budokai 1 Access.exe"),
            ("budokai3-access", "Budokai3Access.zip", "Play Budokai 3 Access.exe"),
            ("sc2-access", "SoulcaliburIIAccess.zip", "Play Soulcalibur Access.exe"),
            ("sc3-access", "SoulCalibur3Access-0.9.17.zip", "Play SC3 Access.exe"),
        ):
            game = games.PORTS[name]
            self.assertRegex(asset, game["zip"])
            self.assertNotRegex("Budokai3Access-with-port.zip", game["zip"])
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp, mock.patch.object(Path, "home", return_value=Path(tmp)), \
                    mock.patch.dict(os.environ), mock.patch("os.chdir"), mock.patch("os.execvp") as start, mock.patch.object(games, "install") as install:
                folder = Path(tmp).resolve() / "My Game"
                folder.mkdir()
                with self.assertRaises(games.Stop):
                    games.port(name, [str(folder)])
                install.assert_not_called()
                (folder / game["exe"]).touch()
                if name == "sc2-access":
                    with self.assertRaises(games.Stop):
                        games.port(name, [str(folder)])
                    (folder / "soulcalibur2-launcher.exe").touch()
                (folder / "game_root.nxpack").touch()
                games.port(name, [str(folder)])
                games.port(name, [])
                self.assertEqual(start.call_args.args[1][:2], ["umu-run", str(folder / launcher)])
                self.assertEqual(os.environ["GAMEID"], "umu-" + name)
                if name == "mk9-access":
                    self.assertIn("--mk9_plugins=true", start.call_args.args[1])
                if name == "sc2-access":
                    self.assertEqual(os.environ["SC2ACCESS_FAKE_NO_GPU"], "1")
                    (folder / launcher).touch()
                    (folder / "SC2Access").mkdir()
                    (folder / "SC2Access/SC2Access.dll").touch()
                    install.reset_mock()
                    games.port(name, [])
                    install.assert_not_called()
                    self.assertEqual(start.call_args.args[1], ["umu-run", str(folder / launcher)])

    def test_copied_mods(self):
        games, version = self.games, "1"

        def fetch(_url, path, _digest):
            with zipfile.ZipFile(path, "w") as file:
                for name in ("dinput8.dll", "kiaccess/kiaccess.ini", f"kiaccess/only-{version}"):
                    info = zipfile.ZipInfo("x")
                    info.filename = name.replace("/", "\\")
                    file.writestr(info, version)

        game = games.GAMES["ki-access"]
        with tempfile.TemporaryDirectory() as name, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(games, "fetch", fetch), \
                mock.patch.object(games, "newest", lambda _: (version, "x", "x", 1)), \
                mock.patch.object(games.steam_game, "manifest", lambda _: (Path(name), [])), mock.patch.object(games.steam_game, "active", lambda _: False):
            folder = Path(name, "common", game["folder"])
            folder.mkdir(parents=True)
            (folder / "game.exe").touch()
            (folder / "dinput8.dll").write_text("another mod")
            with self.assertRaises(games.Stop):
                games.install(game, folder)
            self.assertEqual((folder / "dinput8.dll").read_text(), "another mod")
            (folder / "dinput8.dll").unlink()
            games.install(game, folder)
            (folder / "kiaccess/kiaccess.ini").write_text("mine")
            version = "2"
            games.install(game, folder)
            self.assertEqual((folder / "kiaccess/kiaccess.ini").read_text(), "mine")
            self.assertEqual(sorted(path.name for path in folder.rglob("*") if path.is_file()),
                             ["dinput8.dll", "game.exe", "kiaccess.ini", "only-2", "serrebios-mod.json"])
            games.remove("ki-access")
            self.assertEqual(sorted(path.name for path in folder.rglob("*") if path.is_file()), ["game.exe", "kiaccess.ini"])

    def test_libraries_of_the_mod_and_of_proton(self):
        games = self.games
        for name, before, after in (("kakarot-access", None, "msvcp140,msvcp140_1,msvcp140_2=b"), ("ki-access", None, "dinput8=n,b"),
                                    ("ff12-access", "x=n", "x=n;dinput8=n,b;msvcp140,msvcp140_1,msvcp140_2=b"), ("csd1-access", None, None)):
            with self.subTest(name), mock.patch.dict("os.environ"), mock.patch.object(games.steam_game, "manifest", lambda _: None), \
                    mock.patch.object(games.os, "execvp"):
                games.os.environ.pop("WINEDLLOVERRIDES", None)
                if before:
                    games.os.environ["WINEDLLOVERRIDES"] = before
                games.run(name, ["game"])
                self.assertEqual(games.os.environ.get("WINEDLLOVERRIDES"), after)

    def test_cook_serve_delicious_is_patched_again_after_an_update_of_the_game(self):
        games, runs = self.games, []
        game = games.GAMES["csd1-access"]

        def fetch(_url, path, _digest):
            with zipfile.ZipFile(path, "w") as file:
                file.writestr("AccessDelicious1/AccessDelicious1Installer.exe", "")

        def installer(command, **_):
            runs.append(command)
            (folder / "data.win.orig").write_bytes((folder / "data.win").read_bytes())
            (folder / "data.win").write_text("patched " + "x" * len(runs))
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as name, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(games, "fetch", fetch), \
                mock.patch.object(games, "newest", lambda _: ("1", "x", "x", 1)), mock.patch.object(games.subprocess, "run", installer):
            folder = Path(name)
            (folder / "data.win").write_text("original")
            command = ["proton", "waitforexitandrun", f"/x/{game['exe']}", "-a"]
            games.update(game, folder, command)
            games.update(game, folder, command)
            self.assertEqual((len(runs), runs[0][:2], runs[0][2:6]), (1, command[:2], ["cmd.exe", "/c", "AccessDelicious1Installer.exe", "--cli"]))
            (folder / "data.win").write_text("the game's update")
            games.update(game, folder, command)
            self.assertEqual(len(runs), 2)

    def test_hogwarts_legacy_is_set_up_once_for_each_version(self):
        games, runs, version = self.games, [], "1"
        game = games.GAMES["hogwarts-access"]

        def fetch(_url, path, _digest):
            with zipfile.ZipFile(path, "w") as file:
                file.writestr("Wandsong/WandsongSetup.exe", "")

        def setup(command, **_):
            runs.append(command)
            (folder / game["has"]).parent.mkdir(parents=True, exist_ok=True)
            (folder / game["has"]).touch()
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as name, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(games, "fetch", fetch), \
                mock.patch.object(games, "newest", lambda _: (version, "x", "x", 1)), mock.patch.object(games.subprocess, "run", setup), \
                mock.patch.object(games.steam_game, "manifest", lambda _: (Path(name), [])), mock.patch.object(games.steam_game, "active", lambda _: False):
            folder = Path(name, "common", game["folder"])
            folder.mkdir(parents=True)
            command = ["proton", "waitforexitandrun", f"/x/{game['exe']}"]
            games.update(game, folder, command)
            games.update(game, folder, command)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0][2:7], ["cmd.exe", "/c", "WandsongSetup.exe", "--install", "--offline"])
            version = "2"
            games.update(game, folder, command)
            self.assertEqual(len(runs), 2)
            games.remove("hogwarts-access")
            self.assertFalse((folder / game["has"]).exists())

    def test_final_fantasy_viii_gets_its_driver_its_voice_and_its_own_files_back(self):
        games, runs = self.games, []
        game = games.GAMES["ff8-access"]

        def fetch(url, path, _digest):
            if url.endswith(".dll"):
                return Path(path).write_text("mod")
            with zipfile.ZipFile(path, "w") as file:
                for name in ("AF3DN.P", "FFNx_steam_api.dll", "FFNx.toml"):
                    file.writestr(name, "FFNx")

        def proton(command, **_):
            runs.append(command)
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as name, contextlib.redirect_stdout(io.StringIO()), mock.patch.object(games, "fetch", fetch), \
                mock.patch.object(games, "newest", lambda one: ("1", "x" + (".dll" if "needs" in one else ".zip"), "x", 1)), \
                mock.patch.object(games.steam_game, "manifest", lambda _: (Path(name), [])), mock.patch.object(games.steam_game, "active", lambda _: False), \
                mock.patch.object(games.subprocess, "run", proton), mock.patch.dict("os.environ", STEAM_COMPAT_DATA_PATH=name):
            folder = Path(name, "common", game["folder"])
            folder.mkdir(parents=True)
            (folder / "FF8_EN.exe").touch()
            (folder / "AF3DN.P").write_text("the game's own")
            Path(name, "version").write_text("proton 1")
            command = [f"{name}/proton", "waitforexitandrun", f"{folder}/FF8_Launcher.exe"]
            games.update(game, folder, command)
            games.update(game, folder, command)
            self.assertEqual((len(runs), runs[0][:6]), (1, [*command[:2], "cmd.exe", "/c", "reg", "add"]))
            Path(name, "version").write_text("proton 2")
            games.update(game, folder, command)
            self.assertEqual((len(runs), (folder / "AF3DN.P").read_text(), (folder / "dinput8.dll").read_text()), (2, "FFNx", "mod"))
            with mock.patch.object(games.os, "chdir"):
                self.assertEqual(games.with_mod(game, folder, command), [*command[:2], str(folder / "FF8_EN.exe")])
            games.remove("ff8-access")
            self.assertEqual((folder / "AF3DN.P").read_text(), "the game's own")
            self.assertEqual(sorted(path.name for path in folder.iterdir()), ["AF3DN.P", "FF8_EN.exe"])

    def test_mods_go_where_their_makers_say(self):
        def places(name, *names):
            return sorted(self.games.places(self.games.GAMES[name], names))
        self.assertEqual(places("ff6-access", "Reader V1.2/hid.dll", "Reader V1.2/.ffpr-deps/prism/prism.dll"), [".ffpr-deps/prism/prism.dll", "hid.dll"])
        self.assertEqual(places("ff10-access", "install/dinput8.dll", "PrismRuntime/prism.dll", "SHA256SUMS.txt"), ["PrismRuntime/prism.dll", "dinput8.dll"])
        self.assertEqual(places("ff12-access", "dinput8.dll"), ["x64/dinput8.dll"])
        self.assertEqual(places("ff-resonance-access", "FFRSAccess/dateien/Win64/ue4ss/UE4SS.dll", "FFRSAccess/install.ps1"), ["FFRS/Binaries/Win64/ue4ss/UE4SS.dll"])
        self.assertEqual(places("ki-access", "dinput8.dll"), ["dinput8.dll"])

    def test_kakarot_starts_through_its_mod(self):
        game = self.games.GAMES["kakarot-access"]
        command = ["proton", "waitforexitandrun", "/g/DRAGON BALL Z KAKAROT/dlc/Remaster/AT.exe", "-x"]
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self.assertEqual(self.games.with_mod(game, folder, command), command)
            (folder / "KakarotAccess").mkdir()
            (folder / game["has"]).touch()
            self.assertEqual(self.games.with_mod(game, folder, command)[2:],
                             [str(folder / game["has"]), "--no-update-check", "--steam", "Z:\\g\\DRAGON BALL Z KAKAROT\\dlc\\Remaster\\AT.exe"])


class MelonLoader(unittest.TestCase):
    def test_it_knows_the_game_and_leaves_the_launch_options_of_the_player(self):
        import struct
        spec = importlib.util.spec_from_file_location("melonloader", Path(__file__).parent / "steam-melonloader.py")
        melon = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(melon)
        for old, new in ((f"{melon.COMMAND} %command%", ""), (f"A=1 {melon.COMMAND} %command% -x", "A=1 %command% -x"), ("mangohud %command%", "mangohud %command%")):
            self.assertEqual(melon.without(old), new)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name, "deeper")
            (folder / "Game_Data").mkdir(parents=True)
            self.assertIsNone(melon.unity(Path(name)))
            (folder / "Game_Data/globalgamemanagers").touch()
            self.assertEqual(melon.unity(Path(name)), folder)
            self.assertIsNone(melon.program(folder))
            for machine, kind in ((0x8664, "x64"), (0x014C, "x86")):
                (folder / "Game.exe").write_bytes(b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<H", machine))
                self.assertEqual(melon.bits(melon.program(folder)), kind)


class BrowserGames(unittest.TestCase):
    def test_a_mod_is_updated_checked_and_kept_without_internet(self):
        spec = importlib.util.spec_from_file_location("browser_games", Path(__file__).parent / "browser-games.py")
        games = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(games)
        import hashlib
        import json
        digest = "sha256:" + hashlib.sha256(b"new").hexdigest()

        def fetch(address):
            if "api.github.com" not in address:
                return b"new"
            return json.dumps({"tag_name": "v2", "assets": [{"name": "x.user.js", "browser_download_url": "https://x", "digest": digest}]}).encode()

        def offline(_address):
            raise OSError("offline")

        with tempfile.TemporaryDirectory() as name, contextlib.redirect_stderr(io.StringIO()):
            folder = Path(name)
            with mock.patch.object(games, "fetch", offline), self.assertRaises(SystemExit):
                games.user_script("a/b", folder)
            (folder / "mod.js").write_text("old")
            with mock.patch.object(games, "fetch", offline):
                self.assertEqual(games.user_script("a/b", folder), "old")
            digest, good = "sha256:0", digest
            with mock.patch.object(games, "fetch", fetch):
                self.assertEqual(games.user_script("a/b", folder), "old")
                digest = good
                self.assertEqual(games.user_script("a/b", folder), "new")


class SteamSettings(unittest.TestCase):
    def test_forza_linda_launch(self):
        script = Path("forza-motorsport.sh").read_text()
        script = script[script.index("speech() {"):script.index("phase() {")]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            client = home / "lib/linda/wine/bin/nvdaControllerClient64.dll"
            client.parent.mkdir(parents=True)
            client.write_bytes(b"Linda")
            (home / "bin").mkdir()
            (home / "bin/linda").touch(mode=0o755)
            (home / "scripts").mkdir()
            options = home / "scripts/print-steam-options"
            options.write_text("#!/bin/sh\necho 'WINEDLLOVERRIDES=xgameruntime=b /usr/bin/printf \"%s\\\\0\" %command%'\n")
            options.chmod(0o755)
            for name in ("forza-launch.exe", "forza-speech.dll"):
                (home / name).write_bytes(b"version one")
            script = script.replace("/usr/libexec/serrebios-forza", tmp)
            script += """
same_folders() { :; }
phase() { echo READY_TO_ATTEMPT; }
say() { :; }
data="$HOME/data folder"
tools=$HOME
run "$@"
"""
            def launch(command, enabled="1"):
                env = dict(os.environ, HOME=tmp, PATH=tmp + "/bin:" + os.environ["PATH"], FORZA_LINDA=enabled)
                result = subprocess.check_output(["bash", "-eu", "-c", script, "--", *command], env=env)
                return result.decode().split("\0")[:-1]

            original = ["Proton FM/proton", "waitforexitandrun", "/Steam Games/Forza_Steamworks_Release_Final.exe",
                        "one two", "", "$HOME"]
            dest = home / "data folder/speech"
            self.assertEqual(launch(original, "0"), original)
            self.assertEqual(launch(["proton", "/setup.exe"]), ["proton", "/setup.exe"])
            self.assertFalse(dest.exists())
            expected = original[:2] + [str(dest / "forza-launch.exe"),
                                       r"Z:\Steam Games\Forza_Steamworks_Release_Final.exe"] + original[3:]
            self.assertEqual(launch(original), expected)
            self.assertEqual((dest / client.name).read_bytes(), b"Linda")
            (home / "forza-speech.dll").write_bytes(b"updated")
            self.assertEqual(launch(original), expected)
            self.assertEqual((dest / "forza-speech.dll").read_bytes(), b"updated")
            client.unlink()
            self.assertEqual(launch(original), original)

    def test_defaults_let_games_speak(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(steam, "STEAM", Path(folder)), \
                mock.patch.object(steam, "running", lambda: False), mock.patch.dict("os.environ", XDG_CONFIG_HOME=folder):
            config = Path(folder, "config/config.vdf")
            account = Path(folder, "userdata/7/config/localconfig.vdf")
            for path, text in ((config, '"InstallConfigStore"\n{\n}\n'), (account, """"UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" {
                    "245170" { "LaunchOptions" "linda --wine-exec %command%" }
                    "8930" { "LaunchOptions" "A=1 /usr/local/bin/linda --wine-exec %command% -x" }
                    "20" { "LaunchOptions" "mangohud %command%" } "30" { "LastPlayed" "5" } } } } } }""")):
                path.parent.mkdir(parents=True)
                path.write_text(text)
            steam.defaults()
            games = steam.section(steam.parse(account.read_text()), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
            self.assertEqual([steam.get(game, "LaunchOptions") for _, game in games], ["", "A=1 %command% -x", "mangohud %command%", ""])

            def tool():
                return steam.get(steam.section(steam.parse(config.read_text()), "InstallConfigStore", "Software", "Valve", "Steam",
                                               "CompatToolMapping", "245170"), "name")
            self.assertEqual(tool(), "proton_experimental")
            config.write_text(config.read_text().replace("proton_experimental", "proton_9"))
            steam.defaults()
            self.assertEqual(tool(), "proton_9")  # The user's choice stays.

    def test_setups_open_steam_the_way_the_player_does(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("os.environ", XDG_DATA_HOME=folder), mock.patch.object(steam.subprocess, "Popen") as popen:
            def opened(*arguments):
                steam.start(*arguments)
                return popen.call_args.args[0][1:]
            self.assertEqual(opened("-silent"), ["-silent"])
            Path(folder, "serrebios").mkdir()
            Path(folder, "serrebios/steam-big-picture").touch()
            self.assertEqual(opened("-silent"), ["steam://open/bigpicture"])
            self.assertEqual(opened("-applaunch", "1"), ["-applaunch", "1"])

    def test_first_start_takes_over_the_folder_of_another_proton(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder:
            home, prefix = Path(folder), Path(folder, "steamapps/compatdata/5")
            wine, system = home / "compatibilitytools.d/FM/files/lib/wine/x86_64-windows", prefix / "pfx/drive_c/windows/system32"
            wine.mkdir(parents=True)
            (system / "drivers").mkdir(parents=True)
            for name in steam.FROM_PROTON:
                (wine / Path(name).name).write_text("FM " + name)
            (system / "kernel32.dll").touch()
            (system / "xgameruntime.dll").write_text("replaced by hand")
            (prefix / "config_info").write_text("other")

            def proton(*_):
                self.assertFalse((prefix / "config_info").exists() or (system / "xgameruntime.dll").exists())
                for name in steam.FROM_PROTON:
                    (system / name).write_text("FM " + name)
                (prefix / "config_info").touch()
            with mock.patch.object(steam, "STEAM", home), mock.patch.object(steam, "manifest", lambda _: (home / "steamapps", [])), \
                    mock.patch.object(steam, "start", side_effect=proton) as start, mock.patch.object(steam.time, "sleep"), \
                    mock.patch.object(steam, "active", lambda _: False), mock.patch.object(steam.subprocess, "run"), mock.patch("builtins.print"), \
                    mock.patch.object(steam.os, "getuid", lambda: 1000, create=True):
                steam.first_start("5", "FM")
                steam.first_start("5", "FM")
            start.assert_called_once()  # The second time everything is there.

    @unittest.skipUnless(Path("/proc/self/environ").exists(), "needs Linux")
    def test_ending_a_game_ends_what_it_left_behind(self):
        import subprocess
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder:
            stubborn = ["sh", "-c", "trap '' TERM; while :; do sleep 1; done"]
            left = subprocess.Popen(stubborn, env={**os.environ, "WINEPREFIX": folder + "/pfx"})
            other = subprocess.Popen(["sleep", "60"], env={**os.environ, "WINEPREFIX": folder + "2/pfx"})
            try:
                steam.end_all(Path(folder))
                self.assertEqual(left.wait(5), -9)
                self.assertIsNone(other.poll())
            finally:
                left.kill()
                other.kill()
                other.wait()

    def test_download_goes_where_there_is_room(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder:
            small, large = Path(folder, "small"), Path(folder, "large")
            for one in (small, large):
                one.mkdir()
            free = {small: 5e9, large: 200e9}
            with mock.patch.object(steam, "STEAM", small), mock.patch.object(steam, "stop"), \
                    mock.patch.object(steam, "libraries", lambda: [small / "steamapps", large / "steamapps"]), \
                    mock.patch.object(steam.shutil, "disk_usage", lambda path: mock.Mock(free=free[path])):
                with self.assertRaisesRegex(steam.Stop, "needs 300 GB.* 200 GB"):
                    steam.request("8930", "Game", 300)
                self.assertFalse(list(Path(folder).glob("*/steamapps")))
                steam.request("8930", "Game", 100)
                self.assertTrue((large / "steamapps/appmanifest_8930.acf").exists())
                self.assertFalse((small / "steamapps").exists())

    def test_start_at_login_uses_our_command(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(steam, "STEAM", Path(folder)), \
                mock.patch.dict(steam.os.environ, {"XDG_CONFIG_HOME": folder}):
            entry = Path(folder, "autostart/steam.desktop")
            entry.parent.mkdir()
            entry.write_text("Exec=/usr/bin/steam -silent %U\n")
            steam.defaults()
            steam.defaults()
            self.assertEqual(entry.read_text(), "Exec=/usr/local/bin/steam -silent %U\n")

    def test_changes_only_the_game(self):
        import steam_game as steam
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(steam, "STEAM", Path(folder)), \
                mock.patch.object(steam, "running", lambda: False):
            config, local = Path(folder, "config/config.vdf"), Path(folder, "userdata/5/config/localconfig.vdf")
            for path, top in ((config, "InstallConfigStore"), (local, "UserLocalConfigStore")):
                path.parent.mkdir(parents=True)
                path.write_text(steam.dump([[top, [["a", r'say \"x\" C:\\'], ["software", [["Valve", [["Steam", [["b", ""]]]]]]], ["a", "2"]]]]))
            before = steam.parse(local.read_text())
            steam.configure("8930", "proton_experimental", "civ5-access run")
            saved = config.read_text(), local.read_text()
            self.assertIn('"name"\t\t"proton_experimental"', saved[0])
            self.assertIn('"LaunchOptions"\t\t"civ5-access run %command%"', saved[1])
            after = steam.parse(saved[1])
            self.assertEqual([len(after[0][1]), after[0][1][0], after[0][1][2]], [3, before[0][1][0], before[0][1][2]])
            steam.configure("8930", "proton_experimental", "civ5-access run")
            self.assertEqual((config.read_text(), local.read_text()), saved)
            self.assertNotIn("UseSteamControllerConfig", saved[1])
            forza = "2440510", "GE-Proton11-3-FM", "forza-motorsport run"
            steam.configure(*forza)
            own = steam.section(steam.parse(local.read_text()), "UserLocalConfigStore", "apps", "2440510")
            self.assertEqual(own, [["UseSteamControllerConfig", "0"]])
            local.write_text(local.read_text().replace('"UseSteamControllerConfig"\t\t"0"', '"UseSteamControllerConfig"\t\t"2"'))
            steam.configure(*forza)
            self.assertIn('"UseSteamControllerConfig"\t\t"2"', local.read_text())

    def test_keeps_the_users_launch_options(self):
        import steam_game as steam
        self.assertEqual(steam.options_with("x run", "A=1 %command% -b"), "A=1 x run %command% -b")
        self.assertEqual(steam.options_with("x run", "-b"), "x run %command% -b")

    @unittest.skipUnless(sys.platform == "linux", "needs Linux")
    def test_forza_goes_on_with_other_disk_numbers_and_folders(self):
        script = Path("forza-motorsport.sh").read_text()
        start = script.index("same_folders() {")
        script = script[start:script.index("\n}\n", start) + 3]
        stub = """import hashlib, json, os, types
class BootstrapError(Exception): pass
_binding = lambda path: {"path": str(path), "device": os.stat(path).st_dev, "inode": os.stat(path).st_ino}
def discover_steam(env):
    steam = os.path.join(env["HOME"], "Steam")
    return types.SimpleNamespace(steam_root=steam, library_root=steam, game_root=steam + "/game", prefix_candidates=[steam + "/pfx"])
canonical_json = lambda value: json.dumps(value, sort_keys=True).encode()
sha256_bytes = lambda data: hashlib.sha256(data).hexdigest()
open_owned_root = lambda path: os.open(path, os.O_RDONLY)
read_private_json = lambda fd, name: json.load(open(name, opener=lambda path, flags: os.open(path, flags, dir_fd=fd)))
atomic_write_private_json = lambda fd, name, value: open(f"/proc/self/fd/{fd}/{name}", "w").write(json.dumps(value))
"""
        digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            (home / "tools/forza_bootstrap").mkdir(parents=True)
            for name in ("composed_setup", "model", "platform_check", "safeio"):
                (home / f"tools/forza_bootstrap/{name}.py").write_text(stub)
            folder = home / ".local/state/forza-motorsport-linux/bootstrap-v2" / ("a" * 24)
            folder.mkdir(parents=True)
            for name in ("game", "pfx/system32"):
                (home / "Steam" / name).mkdir(parents=True)
            place = lambda path, device=0, inode=0: {"path": str(path), "device": path.stat().st_dev + device, "inode": path.stat().st_ino + inode}
            now = {"home": place(home), "steam": place(home / "Steam"), "library": place(home / "Steam"), "game": place(home / "Steam/game")}
            prepare = {"bindings": {**now, "home": place(home, device=1), "game": place(home / "Steam/game", inode=1)}}
            system = home / "Steam/pfx/system32"
            finish = {"prefix": place(system.parent, inode=1), "system32": place(system, inode=1), "licensed": {"destination_logical": str(system / "x.threading")}}
            state = {"phase": "READY_TO_ATTEMPT", "prepare_plan_sha256": digest(prepare), "finish_plan_sha256": digest(finish)}
            for name, value in (("prepare-plan", prepare), ("finish-plan", finish), ("state", state)):
                (folder / f"{name}.json").write_text(json.dumps(value))
            (folder / "licensed").mkdir()
            (folder.parent / "active.json").write_text(json.dumps({"transaction_id": "a" * 24}))
            subprocess.run(["bash", "-c", f"tools={home}/tools\n{script}\nsame_folders"], check=True, env={**os.environ, "HOME": temporary})
            after = {name: json.loads((folder / f"{name}.json").read_text()) for name in ("prepare-plan", "finish-plan", "state")}
            self.assertEqual(after["prepare-plan"]["bindings"], now)
            self.assertEqual(after["finish-plan"]["system32"], place(system))
            # The new Windows folder has no copy of Microsoft's file.
            self.assertEqual(after["state"], {"phase": "INSTALLING_FINISH", "prepare_plan_sha256": digest(after["prepare-plan"]),
                                              "finish_plan_sha256": digest(after["finish-plan"])})
            self.assertFalse((folder / "licensed").exists())

    def test_refuses_damaged_settings(self):
        import steam_game as steam
        for text in ('"a" {', '"a" "b" }', '"a"', '"a" "b'):
            with self.assertRaises(ValueError):
                steam.parse(text)



    @unittest.skipUnless(sys.platform == "linux", "needs Linux")
    def test_console_speech_prefers_speakers_to_screens(self):
        card = runpy.run_path("fenrir-console.py")["card"]
        self.assertEqual(card("00-03: HDMI 0 : HDMI 0 : playback 1\n01-00: ALC257 Analog : ALC257 Analog : playback 1 : capture 1\n"), "sysdefault:1")
        self.assertEqual(card("00-00: DMIC : : capture 1\n00-03: HDMI 0 : HDMI 0 : playback 1\n"), "plughw:0,3")
        self.assertEqual(card(""), "default")


class GoogleDriveSetupTest(unittest.TestCase):
    def run_setup(self, show, error="", own="", inactive="3", leftover=False, name="", refuse=False):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "client.conf").write_text("client_id = id\nclient_secret = secret\n")
            (folder / "show").write_text(show)
            (folder / "error").write_text(error)
            (folder / "home/GoogleDrive").mkdir(parents=True)
            if leftover:
                (folder / "home/GoogleDrive/letter.txt").touch()
            stubs = {"rclone": 'echo "rclone $*" >>"$T/log"\ncase "$1 $2" in\n"config show") cat "$T/show" ;;\n'
                               'lsd*) cat "$T/error" >&2; [ ! -s "$T/error" ] ;;\n"config create") echo TOKEN; [ ! -e "$T/refuse" ] ;;\n*) echo TOKEN ;;\nesac\n',
                     "systemctl": 'echo "systemctl $*" >>"$T/log"\n[ "$3" != is-active ] || exit "$INACTIVE"\n',
                     "mountpoint": "exit 1\n", "pkill": "exit 1\n"}
            if refuse:
                (folder / "refuse").touch()
            for stub, text in stubs.items():
                (folder / stub).write_text("#!/bin/sh\n" + text)
                (folder / stub).chmod(0o755)
            script = Path("rclone-gdrive-setup.sh").read_text().replace("/usr/share/serrebi-rclone-gdrive", str(folder))
            run = subprocess.run(["bash", "-c", script, "setup", *(["--own"] if own else []), *(["--name", name] if name else [])], input=own, capture_output=True, text=True,
                                 env={"PATH": f"{folder}:/usr/bin", "HOME": str(folder / "home"), "T": str(folder), "INACTIVE": inactive})
            self.assertNotIn("TOKEN", run.stdout + run.stderr)
            self.folders = sorted(str(p.relative_to(folder / "home")) for p in (folder / "home").rglob("*"))
            log = folder / "log"
            return run.returncode, log.read_text() if log.exists() else ""

    def test_more_accounts(self):
        code, log = self.run_setup("# couldn't find type of fs\n", name="Work mail")
        self.assertEqual(code, 0)
        self.assertIn("config create Work mail drive client_id id", log)
        self.assertIn("prompt=select_account", log)
        self.assertIn(r"--user enable serrebi-rclone@Work\x20mail.service", log)
        self.assertNotIn("serrebi-rclone-gdrive.service", log)
        self.assertIn("Cloud/Work mail", self.folders)
        # A sign-in that was cancelled leaves no account and no folder.
        code, log = self.run_setup("# couldn't find type of fs\n", name="Work mail", refuse=True)
        self.assertEqual(code, 1)
        self.assertIn("config delete Work mail", log)
        self.assertNotIn("systemctl", log)
        self.assertNotIn("Cloud/Work mail", self.folders)
        # The first account keeps what it has, so that the next try can finish it.
        code, log = self.run_setup("# couldn't find type of fs\n", refuse=True)
        self.assertEqual(code, 1)
        self.assertNotIn("config delete", log)
        for bad in ("../up", "-x", "a/b", "..", "end "):
            code, log = self.run_setup("", name=bad)
            self.assertEqual((code, log), (1, ""), bad)

    def test_signs_in_only_when_needed(self):
        code, log = self.run_setup("# couldn't find type of fs\n")
        self.assertEqual(code, 0)
        self.assertIn("config create gdrive drive client_id id", log)
        self.assertIn("--user restart serrebi", log)
        # A closed browser leaves a remote without a sign-in.
        code, log = self.run_setup("type = drive\n", "empty token found")
        self.assertEqual(code, 0)
        self.assertIn("config update gdrive client_id id", log)
        code, log = self.run_setup("type = drive\ntoken = x\n")
        self.assertEqual(code, 0)
        self.assertNotIn("client_id", log)

    def test_running_mount_and_leftover_files(self):
        # Signed out while the folder is open: the mount needs a restart to see the new sign-in.
        code, log = self.run_setup("type = drive\ntoken = x\n", "invalid_grant", inactive="0", leftover=True)
        self.assertEqual(code, 0)
        self.assertIn("--user restart serrebi", log)
        code, log = self.run_setup("type = drive\ntoken = x\n", leftover=True)
        self.assertEqual(code, 1)
        self.assertNotIn("enable", log)

    def test_own_client(self):
        _, log = self.run_setup("type = drive\nclient_id = id\ntoken = x\n", own="mine\nhush\n")
        self.assertIn("config update gdrive client_id mine client_secret hush", log)
        _, log = self.run_setup("type = drive\nclient_id = mine\ntoken = x\n", "invalid_grant")
        self.assertIn("config update gdrive scope drive", log)
        _, log = self.run_setup("type = drive\nclient_id = \ntoken = x\n", "invalid_grant")
        self.assertIn("config update gdrive client_id id", log)

    def test_other_errors_change_nothing(self):
        for show, error in (("type = drive\n", "no such host"), ("type = dropbox\n", "")):
            code, log = self.run_setup(show, error)
            self.assertEqual(code, 1)
            self.assertNotIn("client_id", log)
            self.assertNotIn("systemctl", log)


class ProblemReports(unittest.TestCase):
    """report-problems.sh with a pretend muse.ai, mail program and clock."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.state = self.home / "state"
        self.state.mkdir()
        (self.home / "bin").mkdir()
        self.write("alert-email", "owner")
        self.write("muse-thread", "chat1\n")
        self.day = 1000
        for name, script in {
            "muse-cli": """echo "$*" >>"$HOME/log"
case $1 in
    session-start) echo '{"session_id": "chat2"}' ;;
    send) case ${MUSE:-} in
        login) echo "auth error: api/session -> 401" >&2; exit 3 ;;
        deleted) [ "$3" = chat2 ] || { echo '{"message":"session not found"}' >&2; exit 3; } ;; esac ;;
    status) [ "${MUSE:-}" != login ] ;;
esac""",
            "mail": """{ echo "MAIL $*"; cat; } >>"$HOME/log" """,
            "date": """case $1 in +%s) echo $((DAY * 86400)) ;; *) echo "day $DAY" ;; esac""",
            "python3": "exit 0",
        }.items():
            (self.home / "bin" / name).write_text("#!/bin/bash\n" + script + "\n")
            (self.home / "bin" / name).chmod(0o755)

    def write(self, name, text):
        (self.state / name).write_text(text)

    def report(self, muse="", ok=True):
        """What one run sends and mails."""
        log = self.home / "log"
        log.write_text("")
        env = dict(os.environ, HOME=str(self.home), STATE=str(self.state), DAY=str(self.day), MUSE=muse,
                   PATH=f"{self.home}/bin:{os.environ['PATH']}")
        result = subprocess.run(["bash", "report-problems.sh"], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return log.read_text()

    def test_a_problem_is_sent_once_with_the_instructions_first(self):
        self.write("sent", "2026-W53\nold: BROKEN\n")
        self.write("broken", "app: BROKEN x\n")
        first = self.report()
        self.assertIn("--thread chat1", first)
        self.assertLess(first.index("standing instructions"), first.index("app: BROKEN x"))
        self.assertNotIn("send", self.report())
        self.write("broken", "app: BROKEN x\nother: BROKEN y\n")
        second = self.report()
        self.assertIn("other: BROKEN y", second)
        self.assertNotIn("app: BROKEN x", second)
        self.assertNotIn("## How to repair", second)

    def test_a_problem_is_sent_again_when_it_returns_or_stays(self):
        self.write("broken", "app: BROKEN x\n")
        self.report()
        self.write("broken", "")
        self.day += 1
        self.report()
        self.write("broken", "app: BROKEN x\n")
        self.day += 1
        self.assertIn("app: BROKEN x", self.report())
        sent = []
        for _ in range(8):
            self.day += 1
            sent.append("send" in self.report())
        self.assertEqual(sent, [False] * 6 + [True, False])

    def test_the_owner_hears_of_a_problem_that_stays(self):
        self.write("broken", "app: BROKEN x\n")
        mails = []
        for _ in range(6):
            mails.append(self.report().count("MAIL") + self.report().count("MAIL"))
            self.day += 1
        self.assertEqual(mails, [0, 0, 0, 1, 0, 0])

    def test_a_deleted_chat_is_replaced(self):
        self.write("broken", "app: BROKEN x\n")
        log = self.report("deleted")
        self.assertIn("## How to repair", log[log.index("--thread chat2"):])
        self.assertNotIn("MAIL", log)
        self.assertEqual((self.state / "muse-thread").read_text(), "chat2\n")
        self.assertNotIn("send", self.report("deleted"))

    def test_an_expired_login_is_mailed_with_the_problems_and_tried_again(self):
        self.write("broken", "app: BROKEN x\n")
        self.assertIn("MAIL", self.report("login", ok=False))
        self.assertNotIn("MAIL", self.report("login", ok=False))
        self.assertIn("app: BROKEN x", self.report())
        self.write("broken", "")
        self.day += 1
        self.assertIn("login on serrebiradio.com expired", self.report("login"))

    def test_a_problem_of_a_published_package_stays_until_it_changes(self):
        script = Path("publish-update.sh").read_text()
        start = script.index("    touch $state/already")
        end = "$state/already || true\n"
        script = script[start:script.index(end, start) + len(end)]
        (self.state / "new").mkdir()

        def build(names, failed):
            self.write("new/failed", failed)
            subprocess.run(["bash", "-euo", "pipefail", "-c", f"state={self.state} names=({names})\n{script}"], check=True)
            return (self.state / "broken").read_text()

        line = "app-x: ALREADY no window\n"
        self.assertEqual(build("app-x-1.0", line), line)
        self.assertEqual(build("", "other: BROKEN y\n"), line + "other: BROKEN y\n")
        self.assertEqual(build("other-2", ""), line)
        self.assertEqual(build("app-x-1.1", ""), "")

    def test_publishing_names_a_noarch_package_of_this_release(self):
        script = Path("publish-update.sh").read_text()
        start = script.index("files=(*.rpm")
        end = "done\n"
        script = script[start:script.index(end, start) + len(end)]
        folder = self.home / "new"
        folder.mkdir()
        for name in ("app-1-20270101.1.fc45.x86_64.rpm", "app-doc-1-20270101.1.fc45.noarch.rpm"):
            (folder / name).touch()
        result = subprocess.run(["bash", "-euo", "pipefail", "-c",
                                 f"release=20270101.1\n{script}" + "printf '%s\n' \"${names[@]}\""],
                                cwd=folder, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "app-1\napp-doc-1\n")

    def test_a_failed_check_is_sent_only_when_it_lasts(self):
        self.write("checks", "MewPark: CHECK FAILED\n")
        self.assertNotIn("send", self.report())
        self.day += 1
        self.assertIn("MewPark: CHECK FAILED", self.report())


if __name__ == "__main__":
    unittest.main()
