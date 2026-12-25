import unittest

import mewpark


def entry(number, version, system="linux.tar.gz"):
    return (f'<p>Linux: <a href="/downloads/file/{number}">Download Mewpark-{version}-{system}</a>, 95.7 MB.</p>'
            f"<p>SHA-256 <code>{number:064x}</code></p>")


class NewestTest(unittest.TestCase):
    def test_takes_the_highest_stable_linux_version(self):
        page = ("<h2>MewPark: beta</h2>" + entry(9, "0.30.0") + "<h2>MewPark: stable</h2>" + entry(8, "0.28.0", "windows.zip")
                + entry(5, "0.9.0") + entry(7, "0.27.0"))
        self.assertEqual(mewpark.newest(page), ("0.27.0", mewpark.site + "/downloads/file/7", f"{7:064x}"))

    def test_stops_without_a_linux_archive(self):
        with self.assertRaises(SystemExit):
            mewpark.newest("<h1>Sign in to Brynify</h1>")


if __name__ == "__main__":
    unittest.main()
