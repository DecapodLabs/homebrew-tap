"""Reconcile one stable GitHub release. Never execute downloaded binaries."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin",
           "aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(value):
    require(re.fullmatch(r"\d+\.\d+\.\d+", value), value)
    return tuple(map(int, value.split(".")))


def reconcile(app, release, directory):
    tag = release["tag_name"]
    require(tag.startswith("v") and not release["draft"] and not release["prerelease"], tag)
    new = version(tag[1:])
    path = Path("Formula", app + ".rb")
    formula = path.read_text()
    old = re.search(r'^  version "([^"]+)"$', formula, re.M)[1]
    require(new >= version(old), "Refusing downgrade")
    assets = {a["name"]: a["digest"] for a in release["assets"]}

    def verified(name):
        data = (directory / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(assets[name] == "sha256:" + digest, name)
        return digest, data

    if app == "memoria":
        sums = verified("SHA256SUMS.txt")[1].decode().splitlines()
    for target in TARGETS:
        if app == "memoria":
            name = f"memoria-{tag}-{target}.tar.gz"
        else:
            name = f"decapod-{target}.tar.xz"
            sums = verified(name + ".sha256")[1].decode().splitlines()
        digest = verified(name)[0]
        matches = [line.split() for line in sums if line.endswith(name)]
        require(matches in ([[digest, name]], [[digest, "*" + name]]), name)
        pattern = rf'({target}\.tar\.(?:gz|xz)"\s+sha256 ")[0-9a-f]{{64}}"'
        formula, count = re.subn(pattern, lambda m: m[1] + digest + '"', formula)
        require(count == 1, target)
    formula = formula.replace(f'version "{old}"', f'version "{tag[1:]}"')
    if formula != path.read_text():
        require(new > version(old), "Same-version artifact changed")
        path.write_text(formula)


def sync(app):
    require(app in ("decapod", "memoria"), app)
    repo = "DecapodLabs/" + app
    release = json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/releases/latest"]))
    tag = release["tag_name"]
    version(tag.removeprefix("v"))
    # Avoid downloading unchanged archives every hour.
    if f'version "{tag[1:]}"' in Path("Formula", app + ".rb").read_text() and "--verify" not in sys.argv:
        return
    with TemporaryDirectory() as tmp:
        subprocess.run(["gh", "release", "download", tag, "-R", repo, "-D", tmp,
                        "-p", app + "-*.tar.*", "-p", "SHA256SUMS.txt"], check=True)
        reconcile(app, release, Path(tmp))


if __name__ == "__main__":
    sync(sys.argv[1])
