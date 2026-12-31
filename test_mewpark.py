import unittest

import mewpark


def entry(number, version, system="linux.tar.gz"):
    return (f'<p>Linux: <a href="/downloads/file/{number}">Download Mewpark-{version}-{system}</a>, 95.7 MB.</p>'
            f"<p>SHA-256 <code>{number:064x}</code></p>")


class NewestTest(unittest.TestCase):
    def test_takes_the_highest_linux_version_of_any_channel(self):
        page = ("<h2>MewPark: beta</h2>" + entry(9, "0.30.0") + "<h2>MewPark: stable</h2>" + entry(8, "0.28.0", "windows.zip")
                + entry(5, "0.9.0") + entry(7, "0.27.0"))
        self.assertEqual(mewpark.newest(page), ("0.30.0", mewpark.site + "/downloads/file/9", f"{9:064x}"))

    def test_keeps_the_pin_when_no_linux_archive_is_listed(self):
        history = "<h2>What you've downloaded</h2><td>Mewpark-0.27.0-linux.tar.gz</td><td>Linux</td>"
        page = "<h2>MewPark: stable</h2>" + entry(8, "0.28.4", "windows.zip") + history
        self.assertIsNone(mewpark.newest(page))

    def test_stops_at_a_linux_archive_it_cannot_read(self):
        with self.assertRaises(SystemExit):
            mewpark.newest("<h2>MewPark: beta</h2>" + entry(9, "0.30.0-beta2") + entry(7, "0.27.0"))

    def test_stops_at_the_sign_in_page(self):
        with self.assertRaises(SystemExit):
            mewpark.newest("<h1>Sign in to Brynify</h1>")


if __name__ == "__main__":
    unittest.main()
