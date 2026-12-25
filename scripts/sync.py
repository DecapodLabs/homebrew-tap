"""Reconcile one stable GitHub release. Never execute downloaded binaries."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

APPS = ("decapod", "memoria", "darkmatter")
APP_REPOS = {
    "decapod": "DecapodLabs/decapod",
    "memoria": "DecapodLabs/memoria",
    "darkmatter": "DecapodLabs/darkmatter-releases",
}
DECAPOD_MEMORIA_DEP = 'depends_on "decapodlabs/tap/memoria"'
DARKMATTER_REQUIRED_LINES = (
    "depends_on arch: :arm64",
    "depends_on macos: :sonoma",
    'bin.install "darkmatter"',
    'libexec.install "Darkmatter.app"',
)
DARKMATTER_FORBIDDEN_LINES = (
    'bin.install "decapod"',
    'bin.install "memoria"',
    'depends_on "memoria"',
)
TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin",
           "aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu")
SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(value):
    require(bool(SEMVER_RE.fullmatch(value)), value)
    return tuple(map(int, value.split(".")))


def formula_version(app, formula_dir=Path("Formula")):
    formula = (Path(formula_dir) / f"{app}.rb").read_text()
    match = re.search(r'^  version "([^"]+)"$', formula, re.M)
    require(match is not None, f"Missing version line in Formula/{app}.rb")
    return match[1]


def required_assets(app, tag):
    require(app in APPS, app)
    require(tag.startswith("v"), tag)
    if app == "memoria":
        return ("SHA256SUMS.txt",) + tuple(f"memoria-{tag}-{target}.tar.gz" for target in TARGETS)
    if app == "darkmatter":
        ver = tag[1:]
        return (f"darkmatter_{ver}_darwin_arm64.tar.gz", "SHA256SUMS", "release-manifest.json")
    names = []
    for target in TARGETS:
        archive = f"decapod-{target}.tar.xz"
        names.append(archive)
        names.append(archive + ".sha256")
    return tuple(names)


def missing_release_assets(app, release):
    tag = release.get("tag_name", "")
    if not tag.startswith("v") or not SEMVER_RE.fullmatch(tag[1:]):
        return [f"invalid-tag:{tag}"]
    assets = {a.get("name"): a.get("digest") for a in release.get("assets", [])}
    missing = []
    for name in required_assets(app, tag):
        digest = assets.get(name)
        if not isinstance(digest, str) or not SHA256_DIGEST_RE.fullmatch(digest):
            missing.append(name)
    return missing


def is_stable_release(release):
    tag = release.get("tag_name", "")
    return (
        not release.get("draft", False)
        and not release.get("prerelease", False)
        and tag.startswith("v")
        and bool(SEMVER_RE.fullmatch(tag[1:]))
    )


def select_releases(app, releases):
    """Select newest stable and newest complete stable releases from GitHub release metadata."""
    require(app in APPS, app)
    stable = []
    prereleases = []
    for release in releases:
        if release.get("draft", False):
            continue
        tag = release.get("tag_name", "")
        if is_stable_release(release):
            stable.append(release)
        elif release.get("prerelease", False) or tag.startswith("v"):
            prereleases.append(tag)
    stable.sort(key=lambda r: version(r["tag_name"][1:]), reverse=True)
    newest_stable = stable[0] if stable else None
    newest_complete = next((r for r in stable if not missing_release_assets(app, r)), None)
    return newest_stable, newest_complete, prereleases


def reconcile(app, release, directory, formula_dir=Path("Formula")):
    tag = release["tag_name"]
    require(tag.startswith("v") and not release["draft"] and not release["prerelease"], tag)
    new = version(tag[1:])
    path = Path(formula_dir) / (app + ".rb")
    original = path.read_text()
    formula = original
    old = re.search(r'^  version "([^"]+)"$', formula, re.M)[1]
    require(new >= version(old), "Refusing downgrade")
    assets = {a["name"]: a.get("digest") for a in release["assets"]}

    def verified(name):
        data = (Path(directory) / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(assets.get(name) == "sha256:" + digest, name)
        return digest, data

    if app == "darkmatter":
        ver = tag[1:]
        name = f"darkmatter_{ver}_darwin_arm64.tar.gz"
        sums = verified("SHA256SUMS")[1].decode().splitlines()
        manifest = json.loads(verified("release-manifest.json")[1].decode())
        require(manifest.get("version") == ver, "release-manifest.json version mismatch")
        digest = verified(name)[0]
        if isinstance(manifest.get("archive"), dict):
            archive_meta = manifest["archive"]
            require(archive_meta.get("filename") == name, "release-manifest.json archive filename mismatch")
            require(archive_meta.get("sha256") == digest, "release-manifest.json archive sha256 mismatch")
        matches = [line.split() for line in sums if line.endswith(name)]
        require(matches in ([[digest, name]], [[digest, "*" + name]]), name)
        pattern = r'(darkmatter_#\{version\}_darwin_arm64\.tar\.gz"\s+sha256 ")[0-9a-f]{64}"'
        formula, count = re.subn(pattern, lambda m: m[1] + digest + '"', formula)
        require(count == 1, name)
    else:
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
    if app == "decapod":
        require(
            DECAPOD_MEMORIA_DEP in formula,
            f"Formula/decapod.rb must declare {DECAPOD_MEMORIA_DEP}",
        )
        require(
            'bin.install "memoria"' not in formula,
            'Formula/decapod.rb must not install "memoria" directly (use depends_on to avoid link conflicts)',
        )
    elif app == "darkmatter":
        for line in DARKMATTER_REQUIRED_LINES:
            require(line in formula, f"Formula/darkmatter.rb must declare {line}")
        for line in DARKMATTER_FORBIDDEN_LINES:
            require(line not in formula, f"Formula/darkmatter.rb must not contain {line}")
    if formula != original:
        require(new > version(old), "Same-version artifact changed")
        path.write_text(formula)
        return True
    return False


def _default_fetch_releases(repo):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/releases?per_page=20"]))


def _default_download_release(app, repo, tag, destination):
    cmd = ["gh", "release", "download", tag, "-R", repo, "-D", str(destination)]
    for name in required_assets(app, tag):
        cmd.extend(["-p", name])
    subprocess.run(cmd, check=True)


def sync(app, verify=False, formula_dir=Path("Formula"), fetch_releases=None, download_release=None):
    require(app in APPS, app)
    repo = APP_REPOS[app]
    releases = (fetch_releases or _default_fetch_releases)(repo)
    newest_stable, newest_complete, _ = select_releases(app, releases)
    require(newest_stable is not None, f"No stable release found for {repo}")

    current = version(formula_version(app, formula_dir=formula_dir))
    newest_stable_ver = version(newest_stable["tag_name"][1:])
    require(newest_stable_ver >= current, "Refusing downgrade")

    changed = False
    if newest_complete is not None:
        complete_tag = newest_complete["tag_name"]
        complete_ver = version(complete_tag[1:])
        # Avoid downloading unchanged archives on routine polls unless --verify is requested.
        if complete_ver > current or (complete_ver == current and verify):
            with TemporaryDirectory() as tmp:
                (download_release or _default_download_release)(app, repo, complete_tag, Path(tmp))
                changed = reconcile(app, newest_complete, Path(tmp), formula_dir=formula_dir)

    if newest_complete is None or newest_stable_ver > version(newest_complete["tag_name"][1:]):
        if newest_stable_ver > current:
            missing = missing_release_assets(app, newest_stable)
            raise RuntimeError(
                f"assets_unavailable: {repo} {newest_stable['tag_name']} missing {missing}"
            )
    return changed


if __name__ == "__main__":
    sync(sys.argv[1], verify="--verify" in sys.argv[2:])
