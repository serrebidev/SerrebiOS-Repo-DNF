"""Build Linda from the commit in linda.json, and collect what her package needs.

Runs on the build host, with Docker. Usage: python3 linda.py OUTPUT_DIRECTORY
Linda is a Nix program of about 440 parts. Nix's public cache has nearly all of them, so the package carries only the
others, and serrebios-linda-install fetches the rest. Does nothing while the published package is from the same commit.
"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def nix(script, output):
    subprocess.run(["docker", "run", "--rm", "--privileged", "-v", "linda-nix:/nix", "-v", f"{output}:/out",
                    "nixos/nix:latest", "sh", "-euc", script], check=True)


def in_cache(path):
    request = urllib.request.Request(f"https://cache.nixos.org/{Path(path).name[:32]}.narinfo", method="HEAD")
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30):
                return True
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
        except OSError:
            pass
        time.sleep(5 * attempt)
    raise SystemExit(f"cache.nixos.org does not say whether it has {path}")


def split(references, cached):
    """The parts to package, in dependency order, and the cached parts they refer to."""
    own = [path for path in references if not cached[path]]
    return own, sorted({r for path in own for r in references[path] if cached[r]})


def main(output):
    url, sha, _date = json.loads(Path("linda.json").read_text())["linda"]
    if json.loads(Path("published.json").read_text()).get("getlinda-linda", "").endswith(" " + sha):
        print("Linda has not changed")
        return
    output.mkdir(parents=True, exist_ok=True)
    # Linda's tests expect the user that Nix's sandbox gives them; the sandbox needs --privileged.
    nix(f"""printf 'experimental-features = nix-command flakes\\nsandbox = true\\nmax-jobs = auto\\n' >>/etc/nix/nix.conf
nix build --no-link --print-out-paths {url.replace("https://github.com/", "github:")}/{sha} >/out/path
for part in $(nix-store -qR $(cat /out/path)); do echo $part $(nix-store -q --references $part); done >/out/references""", output)
    references = {}
    for line in (output / "references").read_text().splitlines():
        part, *others = line.split()
        references[part] = [other for other in others if other != part]
    with ThreadPoolExecutor(16) as pool:
        cached = dict(zip(references, pool.map(in_cache, references)))
    own, needs = split(references, cached)
    assert (output / "path").read_text().strip() in own
    (output / "needs").write_text("".join(path + "\n" for path in needs))
    (output / "own").write_text("".join(path + "\n" for path in own))
    nix("nix-store --export $(cat /out/own) >/out/linda.closure", output)
    subprocess.run(["zstd", "-q", "-19", "-T0", "--rm", "-f", str(output / "linda.closure")], check=True)
    (output / "key").write_text(sha + "\n")
    print(f"{len(own)} of {len(references)} parts are Linda's own,",
          (output / "linda.closure.zst").stat().st_size >> 20, "MiB compressed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
