"""Print each package with the day it was first published, newest first. App Store's Recently added reads this."""
import re
import subprocess


def added(log):
    first, day = {}, ""
    for line in log.splitlines():
        if re.fullmatch(r"@[0-9-]+", line):  # not a hunk's @@
            day = line[1:]
        elif match := re.match(r'\+  "([^"]+)":', line):
            first.setdefault(match[1], day)
    return list(first.items())[::-1]


if __name__ == "__main__":
    log = subprocess.check_output(["git", "log", "--reverse", "--format=@%as", "-p", "--", "published.json"], text=True)
    for name, day in added(log):
        print(day, name)
