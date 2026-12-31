import io
import json
import os
import runpy
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

pin = Path(__file__).with_name("agnow.json")


def run(answer):
    """What agnow.py prints when the server gives this version, or this HTTP error."""
    def reply(request, timeout):
        if request == "https://agnow.brynify.me/api/linuxclient":
            if isinstance(answer, int):
                raise urllib.error.HTTPError(request, answer, "", None, None)
            return io.BytesIO(json.dumps({"version": answer}).encode())
        if isinstance(request, str):
            raise AssertionError(f"downloads {request}")
        return io.BytesIO()

    said = io.StringIO()
    with mock.patch("urllib.request.build_opener") as opener, redirect_stdout(said), \
            mock.patch.dict(os.environ, AGNOW_USERNAME="name", AGNOW_PASSWORD="word"):
        opener.return_value.open = reply
        try:
            runpy.run_path(str(pin.with_name("agnow.py")))
        except SystemExit as end:
            if end.code:
                raise
    return said.getvalue()


class AGNowTest(unittest.TestCase):
    def test_keeps_the_pin(self):
        for answer in (json.loads(pin.read_text())["version"], "0.1", 404):
            self.assertTrue(run(answer).startswith("SAME"), answer)

    def test_stops_when_the_sign_in_fails(self):
        with self.assertRaises(urllib.error.HTTPError):
            run(401)

    def test_downloads_a_newer_version(self):
        with self.assertRaisesRegex(AssertionError, "agnow-linux-999.0.tar.gz"):
            run("999.0")


if __name__ == "__main__":
    unittest.main()
