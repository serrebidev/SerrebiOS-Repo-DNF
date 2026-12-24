"""Run with: python3 -m unittest"""
import contextlib
import http.client
import importlib.util
import io
import json
import runpy
import subprocess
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
        for files, owner, tag in ((["whatSnap.zip"], "whatSnap", "linux-v0.2.9"), ([name], upstream, "0.2.1")):
            pins = {"whatSnap": ["linux-v0.2.8", name, "x"]}
            self.run_main(pins, lambda url, headers: release("0.2.1", *files) if upstream in url
                          else release("linux-v0.2.9", name))
            self.assertEqual({k: v[0] for k, v in pins.items()}, {owner: tag})


class Sona(unittest.TestCase):
    def pin_after(self, date):
        """The sona-tools pin after its files last changed on date."""
        def urlopen(request, timeout):
            found = {"sha": "b" * 40, "commit": {"committer": {"date": date}}}
            return io.StringIO(json.dumps([found] if "path=" in request.full_url else found))
        pins = {app: ["r", "a" * 40, "20261222"] for app in ("sona-tools", "sona-media-center", "sona-mud", "postroom")}
        saved = []
        with mock.patch("urllib.request.urlopen", urlopen), \
                mock.patch.object(subprocess, "check_output", lambda *a, **k: "a" * 40 + "\tHEAD"), \
                mock.patch.object(Path, "read_text", lambda *a, **k: json.dumps(pins)), \
                mock.patch.object(Path, "write_text", lambda self, text: saved.append(text)), \
                contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path("sona.py")
        return json.loads(saved[0])["sona-tools"][1:] if saved else None

    def test_only_a_change_to_the_packaged_files_is_an_update(self):
        self.assertIsNone(self.pin_after("2026-12-20T22:58:10Z"))
        self.assertEqual(self.pin_after("2026-12-23T01:00:00Z"), ["b" * 40, "20261223"])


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


class Check(unittest.TestCase):
    def test_linda_packages_only_what_the_nix_cache_does_not_have(self):
        references = {"glibc": [], "espeak": ["glibc"], "python": ["glibc"], "linda": ["espeak", "python"]}
        cached = {"glibc": True, "espeak": False, "python": True, "linda": False}
        self.assertEqual(linda.split(references, cached), (["espeak", "linda"], ["glibc", "python"]))

    def test_evolution_is_held_back_as_one_set(self):
        names = ["evolution", "evolution-data-server", "evolution-ews", "mason-fastgh"]
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(check, "check", lambda rpm: (n := rpm.name.rsplit("-", 2)[0], rpm, "BROKEN x" if n == "evolution-ews" else "OK")):
            Path("out/x86_64").mkdir(parents=True)
            for name in names:
                Path(f"out/x86_64/{name}-2-20270101.1.fc45.x86_64.rpm").touch()
            Path("out/published.json").write_text(json.dumps(dict.fromkeys(names, "2 new")))
            Path("published.json").write_text(json.dumps(dict.fromkeys(names, "1 old")))
            check.main(Path("out"))
            self.assertEqual(json.loads(Path("out/published.json").read_text()), {**dict.fromkeys(names, "1 old"), "mason-fastgh": "2 new"})
            self.assertEqual([p.name[:12] for p in Path("out/x86_64").iterdir()], ["mason-fastgh"])


if __name__ == "__main__":
    unittest.main()
