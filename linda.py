"""Build Linda from the commit in linda.json, and collect what her package needs.

With pull requests after the version there, {number: commit}, she is built with those merged, in that order. None may
keep her from upstream's newest commit: one that conflicts is left out, and all are if she does not build with them.
Runs on the build host, with Docker. Usage: python3 linda.py OUTPUT_DIRECTORY
Linda is a Nix program of about 440 parts. Nix's public cache has nearly all of them, so the package carries only the
others, and serrebios-linda-install fetches the rest. Does nothing while the published package is from the same commit.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The workflow keeps this folder for the next build.
PARTS = Path("linda-parts").resolve()


def nix(script, output):
    subprocess.run(["docker", "run", "--rm", "--privileged", "-v", "linda-nix:/nix", "-v", f"{output}:/out",
                    "-v", f"{PARTS}:/parts:ro", "nixos/nix:latest", "sh", "-euc", script], check=True)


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


def merge(url, sha, pulls, work):
    """Check out sha in work and merge the pull requests that do not conflict. The same pins always give the same commit.
    Returns the numbers of those left out."""
    left_out = []
    git = ["git", "-C", str(work)]
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    # Deep enough for where each pull request left upstream. NVDA's whole history takes minutes.
    fetch = [*git, "fetch", "-q", "--depth=300", url]
    subprocess.run([*fetch, sha], check=True, timeout=600)
    subprocess.run([*git, "checkout", "-q", "--detach", sha], check=True, timeout=600)
    date = subprocess.check_output([*git, "log", "-1", "--format=%cI"], text=True).strip()
    who = {f"GIT_{role}_{what}": value for role in ("AUTHOR", "COMMITTER")
           for what, value in (("NAME", "SerrebiOS"), ("EMAIL", "serrebios@localhost"), ("DATE", date))}
    for number, head in pulls.items():
        try:
            subprocess.run([*fetch, head], check=True, timeout=600)
            subprocess.run([*git, "merge", "-q", "--no-ff", "-m", f"Merge pull request {number}", head],
                           check=True, timeout=600, env={**os.environ, **who})
        except subprocess.SubprocessError:
            left_out.append(number)
            subprocess.run([*git, "reset", "-q", "--hard"], check=True)
    return left_out


def key(sha, pulls=None):
    """Her commit, her pull requests and how build.py packages her, so that a change to any is published."""
    recipe = re.search(r"^def linda\(\):.*?(?=^for step in )", Path(__file__).with_name("build.py").read_text(), re.S | re.M).group()
    if pulls:
        recipe += json.dumps(pulls)
    return f"{sha}-{hashlib.sha256(recipe.encode()).hexdigest()[:16]}"


def main(output):
    url, sha, _version, *pulls = json.loads(Path("linda.json").read_text())["linda"]
    pulls = pulls[0] if pulls and isinstance(pulls[0], dict) else {}
    if json.loads(Path("published.json").read_text()).get("getlinda-linda", "").endswith(" " + key(sha, pulls)):
        print("Linda has not changed")
        return
    output.mkdir(parents=True, exist_ok=True)
    PARTS.mkdir(exist_ok=True)
    last = PARTS / "last.closure"
    if (PARTS / "linda.closure.zst").exists():
        # Nix uses a part again only if nothing it is made from has changed. Without these it builds every part.
        subprocess.run(["zstd", "-q", "-d", "-f", str(PARTS / "linda.closure.zst"), "-o", str(last)])
    build = "nix build --no-link --print-out-paths"
    upstream = f'{build} {url.replace("https://github.com/", "github:")}/{sha} >/out/path'
    # build.yml reports these, and report-problems.sh has muse.ai repair them.
    problems = []
    if pulls:
        problems = [f"Linda: PR #{number} does not merge, so she is built without it"
                    for number in merge(url, sha, pulls, output / "source")]
        # The copy is because Nix refuses a repository of another user.
        upstream = f"""cp -r --no-preserve=ownership /out/source /tmp/source
{build} 'git+file:///tmp/source?shallow=1' >/out/path || {{ touch /out/plain; {upstream}; }}"""
    # Linda's tests expect the user that Nix's sandbox gives them; the sandbox needs --privileged.
    nix(f"""printf 'experimental-features = nix-command flakes\\nsandbox = true\\nmax-jobs = auto\\n' >>/etc/nix/nix.conf
if [ -e /parts/last.closure ]; then
    nix-store --realise $(cat /parts/needs) >/dev/null && nix-store --import </parts/last.closure >/dev/null || echo "Building every part"
fi
{upstream}
for part in $(nix-store -qR $(cat /out/path)); do echo $part $(nix-store -q --references $part); done >/out/references""", output)
    last.unlink(missing_ok=True)
    shutil.rmtree(output / "source", ignore_errors=True)
    if (output / "plain").exists():
        problems.append("Linda: does not build with her PRs, so this is upstream alone")
        pulls = {}  # The key then differs from the pins, so the next build tries them again.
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
    for name in ("needs", "linda.closure.zst"):
        shutil.copyfile(output / name, PARTS / name)
    (output / "key").write_text(key(sha, pulls) + "\n")
    (output / "problems").write_text("".join(line + "\n" for line in problems))
    print(f"{len(own)} of {len(references)} parts are Linda's own,",
          (output / "linda.closure.zst").stat().st_size >> 20, "MiB compressed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
