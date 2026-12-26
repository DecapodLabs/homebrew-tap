"""Deterministic DecapodLabs Dependency Tree Auto-Cascade Engine.

Validates the canonical public product DAG (release-graph.json), verifies upstream
GitHub Releases + crates.io completeness, inspects downstream dependency pins,
enforces diamond barriers (e.g., pincher embedded decapod parity before darkmatter
rebuilds), and emits verified GitHub repository_dispatch events to ready higher-order
repositories.

Python 3.9+ standard library only (zero third-party dependencies).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import heapq
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

SCHEMA_VERSION = 1
REPORT_SCHEMA_VERSION = "decapodlabs.release_cascade.status.v1"
PLAN_SCHEMA_VERSION = "decapodlabs.release_cascade.plan.v1"
DISPATCH_SCHEMA_VERSION = "decapodlabs.release_cascade.dispatch.v1"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GRAPH_PATH = REPO_ROOT / "release-graph.json"
DEFAULT_EVENT_TYPE = "upstream-release-published"

GITHUB_API_BASE = "https://api.github.com"
CRATES_API_BASE = "https://crates.io/api/v1"
USER_AGENT = "DecapodLabs-Release-Cascade/1.0 (+https://github.com/DecapodLabs/homebrew-tap)"

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

VALID_PIN_KINDS = ("cargo_dep", "shell_default_var", "homebrew_formula")


class GraphValidationError(ValueError):
    """Raised when release-graph.json violates DAG or schema invariants."""


class PinParseError(ValueError):
    """Raised when a downstream pin file cannot be parsed cleanly."""


def parse_semver(value: str) -> Tuple[int, int, int]:
    if not isinstance(value, str) or not SEMVER_RE.fullmatch(value):
        raise ValueError(f"Invalid semver: {value!r}")
    major, minor, patch = value.split(".")
    return (int(major), int(minor), int(patch))


def format_iso8601(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_graph(path: Path = DEFAULT_GRAPH_PATH) -> Tuple[Dict[str, Any], str]:
    raw = Path(path).read_bytes()
    graph_sha = hashlib.sha256(raw).hexdigest()
    try:
        graph = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise GraphValidationError(f"Failed to parse {path}: {exc}") from exc
    if not isinstance(graph, dict):
        raise GraphValidationError("Graph root must be a JSON object")
    return graph, graph_sha


def validate_graph(graph: Dict[str, Any]) -> List[str]:
    """Validate schema, strict DAG (Kahn's topological sort), tier monotonicity, and pins.

    Returns the deterministic topological order (tie-broken by (tier, package_name)).
    """
    if not isinstance(graph, dict):
        raise GraphValidationError("Graph root must be a JSON object")

    schema_ver = graph.get("schema_version")
    if schema_ver != SCHEMA_VERSION:
        raise GraphValidationError(
            f"Unsupported schema_version: {schema_ver!r} (expected {SCHEMA_VERSION})"
        )

    packages = graph.get("packages")
    if not isinstance(packages, dict) or not packages:
        raise GraphValidationError("Graph must define a non-empty 'packages' mapping")

    # 1. Per-node structural validation and unknown/self dependency checks.
    for pkg, spec in packages.items():
        if not isinstance(spec, dict):
            raise GraphValidationError(f"Package {pkg!r} spec must be an object")

        tier = spec.get("tier")
        if not isinstance(tier, int) or isinstance(tier, bool) or tier < 0:
            raise GraphValidationError(f"Package {pkg!r} tier must be a non-negative integer")

        repo = spec.get("repo")
        if not isinstance(repo, str) or not REPO_SLUG_RE.fullmatch(repo):
            raise GraphValidationError(f"Package {pkg!r} has invalid repo slug: {repo!r}")

        release_repo = spec.get("release_repo")
        if release_repo is not None and (
            not isinstance(release_repo, str) or not REPO_SLUG_RE.fullmatch(release_repo)
        ):
            raise GraphValidationError(
                f"Package {pkg!r} has invalid release_repo slug: {release_repo!r}"
            )

        crates = spec.get("crates", [])
        if not isinstance(crates, list) or not all(isinstance(c, str) and c for c in crates):
            raise GraphValidationError(f"Package {pkg!r} 'crates' must be a list of strings")

        req_assets = spec.get("required_assets", [])
        if not isinstance(req_assets, list) or not all(isinstance(a, str) and a for a in req_assets):
            raise GraphValidationError(
                f"Package {pkg!r} 'required_assets' must be a list of strings"
            )

        depends_on = spec.get("depends_on")
        if not isinstance(depends_on, list):
            raise GraphValidationError(f"Package {pkg!r} 'depends_on' must be a list")
        seen_deps = set()
        for dep in depends_on:
            if dep not in packages:
                raise GraphValidationError(f"Package {pkg!r} depends on unknown package {dep!r}")
            if dep == pkg:
                raise GraphValidationError(f"Package {pkg!r} cannot depend on itself (cycle)")
            if dep in seen_deps:
                raise GraphValidationError(f"Package {pkg!r} declares duplicate dependency {dep!r}")
            seen_deps.add(dep)

        downstream = spec.get("downstream", [])
        if not isinstance(downstream, list):
            raise GraphValidationError(f"Package {pkg!r} 'downstream' must be a list")
        seen_down = set()
        for child in downstream:
            if child not in packages:
                raise GraphValidationError(
                    f"Package {pkg!r} declares unknown downstream package {child!r}"
                )
            if child == pkg:
                raise GraphValidationError(f"Package {pkg!r} cannot list itself as downstream")
            if child in seen_down:
                raise GraphValidationError(
                    f"Package {pkg!r} declares duplicate downstream {child!r}"
                )
            seen_down.add(child)

    # 2. Kahn's topological sort (strict DAG / cycle rejection).
    in_degree: Dict[str, int] = {pkg: len(spec["depends_on"]) for pkg, spec in packages.items()}
    adj: Dict[str, List[str]] = {pkg: [] for pkg in packages}
    for pkg, spec in packages.items():
        for dep in spec["depends_on"]:
            adj[dep].append(pkg)

    heap: List[Tuple[int, str]] = [
        (packages[pkg]["tier"], pkg) for pkg, deg in in_degree.items() if deg == 0
    ]
    heapq.heapify(heap)
    topo_order: List[str] = []

    while heap:
        _, node = heapq.heappop(heap)
        topo_order.append(node)
        for nxt in adj[node]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(heap, (packages[nxt]["tier"], nxt))

    if len(topo_order) != len(packages):
        cycle_nodes = sorted(pkg for pkg, deg in in_degree.items() if deg > 0)
        raise GraphValidationError(
            f"Dependency graph contains a cycle involving: {', '.join(cycle_nodes)}"
        )

    # 3. Tier monotonicity & bidirectional downstream consistency.
    for pkg, spec in packages.items():
        pkg_tier = spec["tier"]
        for dep in spec["depends_on"]:
            dep_tier = packages[dep]["tier"]
            if dep_tier >= pkg_tier:
                raise GraphValidationError(
                    f"Tier monotonicity violated: {pkg!r} (tier {pkg_tier}) depends on "
                    f"{dep!r} (tier {dep_tier}); upstream tier must be strictly lower"
                )
            if pkg not in packages[dep].get("downstream", []):
                raise GraphValidationError(
                    f"Asymmetric edge: {pkg!r} depends on {dep!r}, but {dep!r}.downstream "
                    f"does not include {pkg!r}"
                )
        for child in spec.get("downstream", []):
            if pkg not in packages[child]["depends_on"]:
                raise GraphValidationError(
                    f"Asymmetric edge: {pkg!r}.downstream includes {child!r}, but "
                    f"{child!r}.depends_on does not include {pkg!r}"
                )

    # Compute transitive ancestors for every package in deterministic topological order.
    ancestors: Dict[str, Set[str]] = {}
    for pkg in topo_order:
        anc: Set[str] = set()
        for dep in packages[pkg]["depends_on"]:
            anc.add(dep)
            anc.update(ancestors[dep])
        ancestors[pkg] = anc

    # 4. Pin specifications & diamond invariant integrity.
    for pkg, spec in packages.items():
        direct_deps = set(spec["depends_on"])
        all_ancestors = ancestors[pkg]

        pins = spec.get("pins", {})
        if not isinstance(pins, dict):
            raise GraphValidationError(f"Package {pkg!r} 'pins' must be an object")

        invariants = spec.get("diamond_invariants", [])
        if not isinstance(invariants, list):
            raise GraphValidationError(f"Package {pkg!r} 'diamond_invariants' must be a list")

        invariant_targets: Set[str] = set()
        for idx, inv in enumerate(invariants):
            if not isinstance(inv, dict):
                raise GraphValidationError(
                    f"Package {pkg!r} diamond_invariants[{idx}] must be an object"
                )
            dep = inv.get("dep")
            embedded = inv.get("embedded")
            must_equal = inv.get("must_equal")
            if dep not in direct_deps:
                raise GraphValidationError(
                    f"Package {pkg!r} diamond_invariant dep {dep!r} is not in depends_on"
                )
            if must_equal not in direct_deps:
                if must_equal not in packages:
                    raise GraphValidationError(
                        f"Package {pkg!r} diamond_invariant must_equal {must_equal!r} is an unknown package"
                    )
                if must_equal not in ancestors[dep]:
                    raise GraphValidationError(
                        f"Package {pkg!r} diamond_invariant must_equal {must_equal!r} is neither in "
                        f"depends_on nor an ancestor of {dep!r}"
                    )
                if must_equal not in pins:
                    raise GraphValidationError(
                        f"Package {pkg!r} diamond_invariant must_equal {must_equal!r} requires a pin spec in {pkg!r}.pins"
                    )
            dep_spec = packages[dep]
            if embedded not in dep_spec["depends_on"] and embedded not in ancestors[dep]:
                raise GraphValidationError(
                    f"Package {pkg!r} diamond_invariant embedded {embedded!r} is not in "
                    f"{dep!r}.depends_on or ancestors"
                )
            dep_emb_specs = dep_spec.get("embedded_deps", {})
            dep_pins = dep_spec.get("pins", {})
            if embedded not in dep_emb_specs and embedded not in dep_pins:
                raise GraphValidationError(
                    f"Package {dep!r} lacks embedded_deps/pins specification for {embedded!r}"
                )
            invariant_targets.add(must_equal)

        for dep in spec["depends_on"]:
            if dep not in pins:
                raise GraphValidationError(
                    f"Package {pkg!r} depends on {dep!r} but has no pin spec for {dep!r}"
                )

        for pin_dep, pin_spec in pins.items():
            if pin_dep not in packages:
                raise GraphValidationError(
                    f"Package {pkg!r} pins unknown package {pin_dep!r}"
                )
            if pin_dep not in direct_deps:
                if pin_dep not in all_ancestors:
                    raise GraphValidationError(
                        f"Package {pkg!r} pins {pin_dep!r} which is not in depends_on or transitive ancestors"
                    )
                if pin_dep not in invariant_targets:
                    raise GraphValidationError(
                        f"Package {pkg!r} declares transitive pin {pin_dep!r} without a guarding diamond_invariant"
                    )
            _validate_pin_spec(f"{pkg}.pins.{pin_dep}", pin_spec)

        embedded_deps = spec.get("embedded_deps", {})
        if not isinstance(embedded_deps, dict):
            raise GraphValidationError(f"Package {pkg!r} 'embedded_deps' must be an object")
        for emb_dep, emb_spec in embedded_deps.items():
            if emb_dep not in direct_deps and emb_dep not in pins:
                raise GraphValidationError(
                    f"Package {pkg!r} embedded_deps references {emb_dep!r} not in depends_on or pins"
                )
            _validate_pin_spec(f"{pkg}.embedded_deps.{emb_dep}", emb_spec)

    return topo_order


def _validate_pin_spec(label: str, pin_spec: Any) -> None:
    if not isinstance(pin_spec, dict):
        raise GraphValidationError(f"{label} must be an object")
    kind = pin_spec.get("kind")
    if kind not in VALID_PIN_KINDS:
        raise GraphValidationError(f"{label} has unsupported kind {kind!r}")
    path = pin_spec.get("file")
    if not isinstance(path, str) or not path:
        raise GraphValidationError(f"{label} must specify a non-empty 'file'")
    if kind == "cargo_dep" and not pin_spec.get("key"):
        raise GraphValidationError(f"{label} (cargo_dep) must specify 'key'")
    if kind == "shell_default_var" and not pin_spec.get("var"):
        raise GraphValidationError(f"{label} (shell_default_var) must specify 'var'")


# ---------------------------------------------------------------------------
# Pin parsers
# ---------------------------------------------------------------------------


def _normalize_cargo_version(raw: str) -> str:
    cleaned = raw.strip().lstrip("=^~>< ")
    if not SEMVER_RE.fullmatch(cleaned):
        raise PinParseError(f"Unsupported Cargo semver pin value: {raw!r}")
    return cleaned


def parse_cargo_dep_version(content: str, key: str) -> str:
    """Extract a dependency's semver version from a Cargo.toml file."""
    escaped = re.escape(key)
    # 1) Direct string assignment: `key = "=0.2.0"`
    m_str = re.search(rf'^\s*{escaped}\s*=\s*["\']([^"\']+)["\']', content, re.M)
    if m_str:
        return _normalize_cargo_version(m_str.group(1))

    # 2) Inline table assignment: `key = { package = "decapod", version = "=0.201.2", ... }`
    m_inline = re.search(rf'^\s*{escaped}\s*=\s*\{{([^}}]+)\}}', content, re.M)
    if m_inline:
        m_ver = re.search(r'\bversion\s*=\s*["\']([^"\']+)["\']', m_inline.group(1))
        if m_ver:
            return _normalize_cargo_version(m_ver.group(1))

    # 3) Table header: `[dependencies.<key>]` or `[workspace.dependencies.<key>]`
    header_re = re.compile(
        rf'^\s*\[(?:workspace\.)?dependencies\.{escaped}\]\s*$', re.M
    )
    m_hdr = header_re.search(content)
    if m_hdr:
        rest = content[m_hdr.end():]
        next_hdr = re.search(r'^\s*\[', rest, re.M)
        section = rest[: next_hdr.start()] if next_hdr else rest
        m_ver = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']', section, re.M)
        if m_ver:
            return _normalize_cargo_version(m_ver.group(1))

    raise PinParseError(f"Could not find Cargo.toml version pin for {key!r}")


def parse_shell_default_var(content: str, var: str) -> str:
    """Extract a pinned version from a shell script default variable declaration."""
    escaped = re.escape(var)
    # Preferred: VAR="${VAR:-0.201.2}"
    m_default = re.search(
        rf'^\s*(?:export\s+)?{escaped}="\$\{{{escaped}:-([^}}]+)\}}"', content, re.M
    )
    if m_default:
        val = m_default.group(1).strip()
        if SEMVER_RE.fullmatch(val):
            return val
        raise PinParseError(f"Non-semver value for {var}: {val!r}")

    # Fallback: VAR="0.201.2" or VAR='0.201.2'
    m_plain = re.search(rf'^\s*(?:export\s+)?{escaped}=["\']?(\d+\.\d+\.\d+)["\']?\s*(?:#.*)?$', content, re.M)
    if m_plain:
        return m_plain.group(1)

    raise PinParseError(f"Could not find shell variable pin {var!r}")


def parse_homebrew_formula_version(content: str) -> str:
    """Extract `version "X.Y.Z"` from a Homebrew Ruby formula."""
    m = re.search(r'^\s*version\s+"([^"]+)"\s*$', content, re.M)
    if not m:
        raise PinParseError("Could not find Homebrew formula version line")
    val = m.group(1).strip()
    if not SEMVER_RE.fullmatch(val):
        raise PinParseError(f"Non-semver Homebrew formula version: {val!r}")
    return val


def extract_pin(content: str, pin_spec: Dict[str, Any]) -> str:
    kind = pin_spec["kind"]
    if kind == "cargo_dep":
        return parse_cargo_dep_version(content, pin_spec["key"])
    if kind == "shell_default_var":
        return parse_shell_default_var(content, pin_spec["var"])
    if kind == "homebrew_formula":
        return parse_homebrew_formula_version(content)
    raise PinParseError(f"Unsupported pin kind: {kind!r}")


# ---------------------------------------------------------------------------
# Upstream release & asset verification
# ---------------------------------------------------------------------------


def is_stable_release(release: Dict[str, Any]) -> bool:
    tag = str(release.get("tag_name") or "")
    return (
        not release.get("draft", False)
        and not release.get("prerelease", False)
        and tag.startswith("v")
        and bool(SEMVER_RE.fullmatch(tag[1:]))
    )


def expand_required_assets(patterns: Sequence[str], tag: str) -> List[str]:
    ver = tag[1:] if tag.startswith("v") else tag
    return [p.replace("{version}", ver).replace("{tag}", tag) for p in patterns]


def check_release_assets(required_patterns: Sequence[str], release: Optional[Dict[str, Any]]) -> List[str]:
    if release is None:
        return ["no-stable-release"]
    tag = str(release.get("tag_name") or "")
    if not tag.startswith("v") or not SEMVER_RE.fullmatch(tag[1:]):
        return [f"invalid-tag:{tag}"]
    assets = {a.get("name"): a.get("digest") for a in release.get("assets", [])}
    missing = []
    for name in expand_required_assets(required_patterns, tag):
        digest = assets.get(name)
        if not isinstance(digest, str) or not SHA256_DIGEST_RE.fullmatch(digest):
            missing.append(name)
    return missing


def select_latest_stable(releases: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    stable = [r for r in releases if is_stable_release(r)]
    if not stable:
        return None
    stable.sort(key=lambda r: parse_semver(r["tag_name"][1:]), reverse=True)
    return stable[0]


# ---------------------------------------------------------------------------
# Fetcher abstraction (injectable for deterministic tests)
# ---------------------------------------------------------------------------


class CascadeFetcher:
    """Abstract transport interface for upstream inspection and dispatch emission."""

    def fetch_releases(self, repo: str) -> List[Dict[str, Any]]:
        raise NotImplementedError

    def fetch_crate_version(self, crate_name: str) -> Optional[str]:
        raise NotImplementedError

    def fetch_file(self, repo: str, path: str, ref: Optional[str] = None) -> str:
        raise NotImplementedError

    def emit_dispatch(
        self, repo: str, event_type: str, client_payload: Dict[str, Any], token: str
    ) -> Dict[str, Any]:
        raise NotImplementedError


def _discover_read_github_token() -> Optional[str]:
    for env_key in ("CASCADE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"], stderr=subprocess.DEVNULL, timeout=5
        )
        token = out.decode("utf-8").strip()
        return token or None
    except Exception:
        return None


def _repo_token_env_key(repo: str) -> str:
    """Derive per-repo token env var, e.g. DecapodLabs/homebrew-tap -> CASCADE_TOKEN_HOMEBREW_TAP."""
    name = repo.split("/", 1)[-1]
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper()
    return f"CASCADE_TOKEN_{normalized}"


def _resolve_dispatch_token(repo: Optional[str] = None) -> str:
    """Resolve explicit token for write dispatches (never implicitly scrapes CLI keyring)."""
    if repo:
        repo_val = (os.environ.get(_repo_token_env_key(repo)) or "").strip()
        if repo_val:
            return repo_val
    for env_key in ("CASCADE_TOKEN", "GH_TOKEN"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    return ""


class LiveFetcher(CascadeFetcher):
    """Python stdlib urllib fetcher for GitHub API and crates.io."""

    def __init__(
        self,
        read_token: Optional[str] = None,
        local_repos: Optional[Dict[str, Path]] = None,
        repo_tokens: Optional[Dict[str, str]] = None,
        timeout: int = 20,
        github_api_base: str = GITHUB_API_BASE,
        crates_api_base: str = CRATES_API_BASE,
    ) -> None:
        self.read_token = read_token if read_token is not None else _discover_read_github_token()
        self.local_repos = local_repos or {}
        self.repo_tokens = dict(repo_tokens or {})
        self.timeout = timeout
        self.github_api_base = github_api_base.rstrip("/")
        self.crates_api_base = crates_api_base.rstrip("/")

    def _resolve_read_token_for_repo(self, repo: str) -> Optional[str]:
        if repo in self.repo_tokens and self.repo_tokens[repo]:
            return self.repo_tokens[repo]
        env_val = (os.environ.get(_repo_token_env_key(repo)) or "").strip()
        if env_val:
            return env_val
        return self.read_token

    def _github_headers(self, token: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        tok = token if token is not None else self.read_token
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        return headers

    def _http_get_json(self, url: str, headers: Dict[str, str]) -> Any:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch_releases(self, repo: str) -> List[Dict[str, Any]]:
        url = f"{self.github_api_base}/repos/{repo}/releases?per_page=20"
        data = self._http_get_json(
            url, self._github_headers(token=self._resolve_read_token_for_repo(repo))
        )
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected releases payload for {repo}")
        return data

    def fetch_crate_version(self, crate_name: str) -> Optional[str]:
        quoted = urllib.parse.quote(crate_name, safe="")
        url = f"{self.crates_api_base}/crates/{quoted}"
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        try:
            data = self._http_get_json(url, headers)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        crate = data.get("crate") if isinstance(data, dict) else None
        if not isinstance(crate, dict):
            return None
        ver = crate.get("max_stable_version") or crate.get("max_version")
        return str(ver) if ver else None

    def fetch_file(self, repo: str, path: str, ref: Optional[str] = None) -> str:
        if ref is None and repo in self.local_repos:
            candidate = Path(self.local_repos[repo]) / path
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")

        quoted_path = urllib.parse.quote(path, safe="/")
        url = f"{self.github_api_base}/repos/{repo}/contents/{quoted_path}"
        if ref:
            url += f"?ref={urllib.parse.quote(ref, safe='')}"
        data = self._http_get_json(
            url, self._github_headers(token=self._resolve_read_token_for_repo(repo))
        )
        if not isinstance(data, dict) or "content" not in data:
            raise RuntimeError(f"Unexpected contents response for {repo}:{path}@{ref or 'default'}")
        encoding = data.get("encoding", "base64")
        if encoding != "base64":
            raise RuntimeError(f"Unsupported content encoding {encoding!r} for {repo}:{path}")
        return base64.b64decode(data["content"]).decode("utf-8")

    def emit_dispatch(
        self, repo: str, event_type: str, client_payload: Dict[str, Any], token: str
    ) -> Dict[str, Any]:
        url = f"{self.github_api_base}/repos/{repo}/dispatches"
        body = json.dumps({"event_type": event_type, "client_payload": client_payload}).encode(
            "utf-8"
        )
        headers = self._github_headers(token=token)
        headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return {
                    "status": "dispatched",
                    "http_status": resp.status,
                    "reason": f"repository_dispatch '{event_type}' accepted by {repo}",
                }
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                raw_err = exc.read().decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw_err) if raw_err.startswith("{") else {}
                detail = parsed.get("message") or raw_err[:200]
            except Exception:
                detail = str(exc)
            if exc.code in (401, 403, 404):
                return {
                    "status": "skipped_insufficient_scope",
                    "http_status": exc.code,
                    "reason": (
                        f"Token lacks cross-repo dispatch permission for {repo} "
                        f"(HTTP {exc.code}: {detail})"
                    ),
                }
            return {
                "status": "error",
                "http_status": exc.code,
                "reason": f"GitHub API error dispatching to {repo} (HTTP {exc.code}: {detail})",
            }
        except Exception as exc:
            return {
                "status": "error",
                "http_status": None,
                "reason": f"Network error dispatching to {repo}: {exc}",
            }


# ---------------------------------------------------------------------------
# Cascade evaluation, planning, and dispatch
# ---------------------------------------------------------------------------


def evaluate_cascade(
    graph: Dict[str, Any],
    graph_sha: str,
    fetcher: CascadeFetcher,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate upstream completeness, downstream pins, and diamond barriers across the DAG."""
    topo_order = validate_graph(graph)
    packages = graph["packages"]
    checked_at = now or datetime.now(timezone.utc)

    file_cache: Dict[Tuple[str, str, Optional[str]], str] = {}

    def cached_file(repo: str, path: str, ref: Optional[str] = None) -> str:
        key = (repo, path, ref)
        if key not in file_cache:
            file_cache[key] = fetcher.fetch_file(repo, path, ref=ref)
        return file_cache[key]

    # Collect any embedded dependencies referenced by downstream diamond_invariants
    # so Phase A always inspects them at each upstream's latest released tag.
    referenced_embedded: Dict[str, Set[str]] = {}
    for spec in packages.values():
        for inv in spec.get("diamond_invariants", []):
            referenced_embedded.setdefault(inv["dep"], set()).add(inv["embedded"])

    # Phase A: verify every upstream release (GitHub Release assets + crates.io).
    upstream_state: Dict[str, Dict[str, Any]] = {}
    for pkg in topo_order:
        spec = packages[pkg]
        release_repo = spec.get("release_repo")
        crates = spec.get("crates", [])

        if not release_repo:
            upstream_state[pkg] = {
                "has_release_repo": False,
                "release_repo": None,
                "latest_stable_tag": None,
                "latest_stable_version": None,
                "published_at": None,
                "crates": {},
                "missing_assets": [],
                "missing_crates": [],
                "candidate_version": None,
                "verified_version": None,
                "complete": True,
                "incomplete_reasons": [],
                "embedded_versions": {},
            }
            continue

        releases = fetcher.fetch_releases(release_repo)
        latest_stable = select_latest_stable(releases)
        github_tag = latest_stable["tag_name"] if latest_stable else None
        github_ver = github_tag[1:] if github_tag else None
        published_at = latest_stable.get("published_at") if latest_stable else None
        missing_assets = check_release_assets(spec.get("required_assets", []), latest_stable)

        crate_versions: Dict[str, Optional[str]] = {}
        for crate_name in crates:
            crate_versions[crate_name] = fetcher.fetch_crate_version(crate_name)

        candidate_versions: List[str] = []
        if github_ver and SEMVER_RE.fullmatch(github_ver):
            candidate_versions.append(github_ver)
        for cver in crate_versions.values():
            if cver and SEMVER_RE.fullmatch(cver):
                candidate_versions.append(cver)

        candidate_ver: Optional[str] = None
        if candidate_versions:
            candidate_ver = max(candidate_versions, key=parse_semver)

        incomplete_reasons: List[str] = []
        if latest_stable is None:
            incomplete_reasons.append(f"no stable GitHub release found in {release_repo}")
        else:
            if candidate_ver and github_ver and parse_semver(github_ver) < parse_semver(candidate_ver):
                incomplete_reasons.append(
                    f"GitHub release {github_tag} lags crates.io {candidate_ver}"
                )
            if missing_assets:
                incomplete_reasons.append(
                    f"GitHub release {github_tag} missing required assets/digests: "
                    + ", ".join(missing_assets)
                )

        missing_crates: List[str] = []
        for crate_name, cver in crate_versions.items():
            if cver is None:
                missing_crates.append(f"{crate_name} (not published on crates.io)")
            elif not SEMVER_RE.fullmatch(cver):
                missing_crates.append(f"{crate_name} (non-stable version {cver})")
            elif candidate_ver and cver != candidate_ver:
                missing_crates.append(f"{crate_name} (crates.io {cver} != {candidate_ver})")
        if missing_crates:
            incomplete_reasons.append("crates.io incomplete: " + ", ".join(missing_crates))

        complete = (len(incomplete_reasons) == 0) and (candidate_ver is not None)
        verified_version = candidate_ver if complete else None

        # Extract embedded dependency versions at this package's latest released tag (if configured).
        embedded_versions: Dict[str, Optional[str]] = {}
        embedded_errors: Dict[str, str] = {}
        emb_specs: Dict[str, Any] = dict(spec.get("embedded_deps", {}))
        for ref_emb in referenced_embedded.get(pkg, ()):
            if ref_emb not in emb_specs and ref_emb in spec.get("pins", {}):
                emb_specs[ref_emb] = spec["pins"][ref_emb]
        if emb_specs and github_tag:
            for emb_dep, emb_spec in emb_specs.items():
                try:
                    raw_file = cached_file(spec["repo"], emb_spec["file"], ref=github_tag)
                    embedded_versions[emb_dep] = extract_pin(raw_file, emb_spec)
                except Exception as exc:
                    embedded_versions[emb_dep] = None
                    embedded_errors[emb_dep] = str(exc)

        upstream_state[pkg] = {
            "has_release_repo": True,
            "release_repo": release_repo,
            "latest_stable_tag": github_tag,
            "latest_stable_version": github_ver,
            "published_at": published_at,
            "crates": crate_versions,
            "missing_assets": missing_assets,
            "missing_crates": missing_crates,
            "candidate_version": candidate_ver,
            "verified_version": verified_version,
            "complete": complete,
            "incomplete_reasons": incomplete_reasons,
            "embedded_versions": embedded_versions,
            "embedded_errors": embedded_errors,
        }

    # Phase B: inspect downstream pins, evaluate diamond invariants, and classify readiness.
    nodes: List[Dict[str, Any]] = []
    for pkg in topo_order:
        spec = packages[pkg]
        own_release = upstream_state[pkg]

        # Inspect all declared pins in deterministic order: direct depends_on first,
        # followed by any transitive pins validated via diamond_invariants.
        direct_deps = list(spec["depends_on"])
        transitive_pins = [dep for dep in spec.get("pins", {}) if dep not in direct_deps]
        tracked_deps = direct_deps + transitive_pins

        pins: Dict[str, Optional[str]] = {}
        pin_errors: Dict[str, str] = {}
        for dep in tracked_deps:
            pin_spec = spec["pins"][dep]
            try:
                content = cached_file(spec["repo"], pin_spec["file"], ref=None)
                pins[dep] = extract_pin(content, pin_spec)
            except Exception as exc:
                pins[dep] = None
                pin_errors[dep] = str(exc)

        incomplete_upstreams: List[Dict[str, Any]] = []
        stale_deps: Dict[str, Dict[str, str]] = {}
        ahead_deps: Dict[str, Dict[str, str]] = {}
        target_deps: Dict[str, str] = {}

        for dep in tracked_deps:
            dep_up = upstream_state[dep]
            if not dep_up["complete"]:
                incomplete_upstreams.append(
                    {
                        "dep": dep,
                        "candidate_version": dep_up["candidate_version"],
                        "reasons": dep_up["incomplete_reasons"],
                    }
                )
                continue
            up_ver = dep_up["verified_version"]
            assert up_ver is not None
            target_deps[dep] = up_ver
            pinned = pins.get(dep)
            if pinned is not None:
                if parse_semver(up_ver) > parse_semver(pinned):
                    stale_deps[dep] = {"from": pinned, "to": up_ver}
                elif parse_semver(pinned) > parse_semver(up_ver):
                    ahead_deps[dep] = {"pinned": pinned, "upstream": up_ver}

        diamond_checks: List[Dict[str, Any]] = []
        diamond_blockers: List[str] = []
        for inv in spec.get("diamond_invariants", []):
            dep_name = inv["dep"]
            emb_name = inv["embedded"]
            must_eq = inv["must_equal"]
            dep_up = upstream_state[dep_name]
            target_up = upstream_state[must_eq]

            dep_tag = dep_up["latest_stable_tag"]
            dep_embedded = dep_up["embedded_versions"].get(emb_name)
            expected_ver = target_up["verified_version"] or target_up["candidate_version"]

            passed = (
                dep_up["complete"]
                and target_up["complete"]
                and dep_embedded is not None
                and expected_ver is not None
                and dep_embedded == expected_ver
            )
            if passed:
                message = (
                    f"{dep_name} {dep_tag} embeds {emb_name} {dep_embedded} "
                    f"(matches {must_eq} {expected_ver})"
                )
            else:
                message = (
                    f"waiting for {dep_name} to rebuild against {must_eq} {expected_ver}; "
                    f"{dep_name} {dep_tag or 'unreleased'} embeds "
                    f"{emb_name} {dep_embedded or 'unknown'}"
                )
                diamond_blockers.append(message)

            diamond_checks.append(
                {
                    "dep": dep_name,
                    "embedded": emb_name,
                    "must_equal": must_eq,
                    "dep_tag": dep_tag,
                    "embedded_version": dep_embedded,
                    "expected_version": expected_ver,
                    "passed": passed,
                    "message": message,
                }
            )

        # Deterministic status classification.
        if incomplete_upstreams:
            status = "upstream_incomplete"
            parts = [
                f"{item['dep']}: {'; '.join(item['reasons'])}" for item in incomplete_upstreams
            ]
            reason = "blocked by incomplete upstream release — " + " | ".join(parts)
        elif own_release["has_release_repo"] and not own_release["complete"]:
            status = "upstream_incomplete"
            reason = "latest release incomplete — " + "; ".join(own_release["incomplete_reasons"])
        elif pin_errors:
            status = "pin_error"
            reason = "failed to inspect pins: " + "; ".join(
                f"{d} ({err})" for d, err in sorted(pin_errors.items())
            )
        elif stale_deps:
            if diamond_blockers:
                status = "waiting_on_diamond"
                reason = "; ".join(diamond_blockers)
            else:
                status = "ready_to_upgrade"
                deltas = ", ".join(
                    f"{d} {chg['from']} -> {chg['to']}" for d, chg in stale_deps.items()
                )
                reason = f"ready to upgrade ({deltas})"
        else:
            status = "converged"
            if ahead_deps:
                ahead_str = ", ".join(
                    f"{d} pinned {info['pinned']} > released {info['upstream']}"
                    for d, info in ahead_deps.items()
                )
                reason = f"converged (pins ahead of latest release: {ahead_str})"
            elif spec["depends_on"]:
                reason = "all upstream dependencies match pinned versions"
            else:
                reason = f"root release {own_release['latest_stable_tag']} verified"

        nodes.append(
            {
                "package": pkg,
                "tier": spec["tier"],
                "repo": spec["repo"],
                "depends_on": list(spec["depends_on"]),
                "transitive_pins": transitive_pins,
                "downstream": list(spec.get("downstream", [])),
                "release": own_release,
                "pins": pins,
                "pin_errors": pin_errors,
                "target_deps": target_deps,
                "stale_deps": stale_deps,
                "ahead_deps": ahead_deps,
                "diamond_checks": diamond_checks,
                "incomplete_upstreams": incomplete_upstreams,
                "status": status,
                "reason": reason,
            }
        )

    frontier = {
        "ready_to_upgrade": [n["package"] for n in nodes if n["status"] == "ready_to_upgrade"],
        "waiting_on_diamond": [n["package"] for n in nodes if n["status"] == "waiting_on_diamond"],
        "upstream_incomplete": [n["package"] for n in nodes if n["status"] == "upstream_incomplete"],
        "converged": [n["package"] for n in nodes if n["status"] == "converged"],
        "pin_error": [n["package"] for n in nodes if n["status"] == "pin_error"],
    }

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "graph_schema_version": graph["schema_version"],
        "graph_sha": graph_sha,
        "dispatch_event_type": graph.get("dispatch_event_type", DEFAULT_EVENT_TYPE),
        "checked_at": format_iso8601(checked_at),
        "topological_order": topo_order,
        "frontier": frontier,
        "nodes": nodes,
    }


def build_dispatch_plan(report: Dict[str, Any]) -> Dict[str, Any]:
    """Build deterministic list of repository_dispatch actions for all ready_to_upgrade nodes."""
    event_type = report.get("dispatch_event_type", DEFAULT_EVENT_TYPE)
    graph_sha = report["graph_sha"]
    actions: List[Dict[str, Any]] = []

    for node in report["nodes"]:
        if node["status"] != "ready_to_upgrade":
            continue
        payload = {
            "schema_version": SCHEMA_VERSION,
            "package": node["package"],
            "repo": node["repo"],
            "target_deps": dict(node["target_deps"]),
            "updated_deps": dict(node["stale_deps"]),
            "graph_sha": graph_sha,
        }
        actions.append(
            {
                "package": node["package"],
                "tier": node["tier"],
                "repo": node["repo"],
                "event_type": event_type,
                "reason": node["reason"],
                "client_payload": payload,
            }
        )

    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "checked_at": report["checked_at"],
        "graph_sha": graph_sha,
        "dispatch_event_type": event_type,
        "action_count": len(actions),
        "actions": actions,
        "waiting_on_diamond": [
            {"package": n["package"], "reason": n["reason"]}
            for n in report["nodes"]
            if n["status"] == "waiting_on_diamond"
        ],
        "upstream_incomplete": [
            {"package": n["package"], "reason": n["reason"]}
            for n in report["nodes"]
            if n["status"] == "upstream_incomplete"
        ],
    }


def execute_dispatch(
    plan: Dict[str, Any],
    fetcher: CascadeFetcher,
    apply: bool = False,
    token: Optional[str] = None,
    repo_tokens: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Execute or dry-run a dispatch plan, returning structured per-repo diagnostics."""
    results: List[Dict[str, Any]] = []

    for action in plan["actions"]:
        repo = action["repo"]
        base = {
            "package": action["package"],
            "repo": repo,
            "event_type": action["event_type"],
            "target_deps": action["client_payload"]["target_deps"],
            "updated_deps": action["client_payload"]["updated_deps"],
        }
        if not apply:
            results.append(
                {
                    **base,
                    "status": "dry_run",
                    "http_status": None,
                    "reason": "dry-run mode; repository_dispatch not sent",
                }
            )
            continue

        if repo_tokens is not None and repo in repo_tokens and repo_tokens[repo]:
            action_token = repo_tokens[repo].strip()
        elif token is not None:
            action_token = token.strip()
        else:
            action_token = _resolve_dispatch_token(repo)

        if not action_token:
            env_hint = _repo_token_env_key(repo)
            results.append(
                {
                    **base,
                    "status": "skipped_no_token",
                    "http_status": None,
                    "reason": (
                        f"{env_hint} / CASCADE_TOKEN / GH_TOKEN not set; skipping cross-repo "
                        f"repository_dispatch to {repo}"
                    ),
                }
            )
            continue

        outcome = fetcher.emit_dispatch(
            repo=repo,
            event_type=action["event_type"],
            client_payload=action["client_payload"],
            token=action_token,
        )
        results.append({**base, **outcome})

    return {
        "schema_version": DISPATCH_SCHEMA_VERSION,
        "mode": "apply" if apply else "dry_run",
        "checked_at": plan["checked_at"],
        "graph_sha": plan["graph_sha"],
        "action_count": len(results),
        "dispatched_count": sum(1 for r in results if r["status"] == "dispatched"),
        "skipped_count": sum(1 for r in results if r["status"].startswith("skipped_")),
        "error_count": sum(1 for r in results if r["status"] == "error"),
        "results": results,
    }


# ---------------------------------------------------------------------------
# Markdown formatters
# ---------------------------------------------------------------------------


def _fmt_pins(node: Dict[str, Any]) -> str:
    tracked = list(node["depends_on"]) + [
        dep for dep in node.get("pins", {}) if dep not in node["depends_on"]
    ]
    if not tracked:
        return "—"
    parts = []
    for dep in tracked:
        pinned = node["pins"].get(dep)
        target = node["target_deps"].get(dep)
        if pinned is None:
            parts.append(f"`{dep}=?`")
        elif target and dep in node["stale_deps"]:
            parts.append(f"`{dep}={pinned}`→`{target}`")
        else:
            parts.append(f"`{dep}={pinned}`")
    return ", ".join(parts)


def format_status_markdown(report: Dict[str, Any]) -> str:
    frontier = report["frontier"]
    lines = [
        "## DecapodLabs Release Cascade Status",
        "",
        f"- **Checked at:** `{report['checked_at']}`",
        f"- **Graph SHA:** `{report['graph_sha'][:12]}` (schema v{report['graph_schema_version']})",
        f"- **Topological order:** `{' → '.join(report['topological_order'])}`",
        f"- **Ready to upgrade:** `{', '.join(frontier['ready_to_upgrade']) or 'none'}`",
        f"- **Waiting on diamond:** `{', '.join(frontier['waiting_on_diamond']) or 'none'}`",
        f"- **Upstream incomplete:** `{', '.join(frontier['upstream_incomplete']) or 'none'}`",
        "",
        "| Tier | Package | Latest Release | Crates.io | Pins | Status | Detail |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for node in report["nodes"]:
        rel = node["release"]
        if rel["has_release_repo"]:
            rel_cell = f"`{rel['latest_stable_tag'] or 'none'}`"
            if not rel["complete"]:
                rel_cell += " *(incomplete)*"
        else:
            rel_cell = "*(tap)*"

        if rel["crates"]:
            crates_cell = ", ".join(
                f"`{k}={v or 'missing'}`" for k, v in rel["crates"].items()
            )
        else:
            crates_cell = "—"

        pins_cell = _fmt_pins(node)
        detail = node["reason"].replace("|", "\\|")
        lines.append(
            f"| {node['tier']} | `{node['package']}` | {rel_cell} | {crates_cell} | "
            f"{pins_cell} | `{node['status']}` | {detail} |"
        )

    diamond_lines = []
    for node in report["nodes"]:
        for chk in node["diamond_checks"]:
            icon = "PASS" if chk["passed"] else "HOLD"
            diamond_lines.append(f"- **`{node['package']}` [{icon}]**: {chk['message']}")
    if diamond_lines:
        lines.extend(["", "### Diamond Barriers", ""] + diamond_lines)

    lines.append("")
    return "\n".join(lines)


def format_plan_markdown(plan: Dict[str, Any]) -> str:
    lines = [
        "## Release Cascade Dispatch Plan",
        "",
        f"- **Graph SHA:** `{plan['graph_sha'][:12]}`",
        f"- **Event type:** `{plan['dispatch_event_type']}`",
        f"- **Planned dispatches:** `{plan['action_count']}`",
        "",
    ]
    if not plan["actions"]:
        lines.append("No downstream repositories are currently eligible for dispatch.")
    else:
        lines.extend(
            [
                "| Tier | Package | Target Repo | Updated Deps | Target Deps |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for act in plan["actions"]:
            upd = ", ".join(
                f"`{k}: {v['from']}→{v['to']}`"
                for k, v in act["client_payload"]["updated_deps"].items()
            )
            tgt = ", ".join(
                f"`{k}={v}`" for k, v in act["client_payload"]["target_deps"].items()
            )
            lines.append(
                f"| {act['tier']} | `{act['package']}` | `{act['repo']}` | {upd} | {tgt} |"
            )

    if plan["waiting_on_diamond"]:
        lines.extend(["", "### Held by Diamond Barriers", ""])
        for item in plan["waiting_on_diamond"]:
            lines.append(f"- **`{item['package']}`**: {item['reason']}")

    if plan["upstream_incomplete"]:
        lines.extend(["", "### Blocked by Incomplete Upstreams", ""])
        for item in plan["upstream_incomplete"]:
            lines.append(f"- **`{item['package']}`**: {item['reason']}")

    lines.append("")
    return "\n".join(lines)


def format_dispatch_markdown(result: Dict[str, Any]) -> str:
    lines = [
        f"## Release Cascade Dispatch ({result['mode']})",
        "",
        f"- **Graph SHA:** `{result['graph_sha'][:12]}`",
        f"- **Actions:** `{result['action_count']}` | **Dispatched:** `{result['dispatched_count']}` | "
        f"**Skipped:** `{result['skipped_count']}` | **Errors:** `{result['error_count']}`",
        "",
    ]
    if not result["results"]:
        lines.append("No dispatches emitted (nothing ready to upgrade).")
    else:
        lines.extend(
            [
                "| Package | Target Repo | Status | HTTP | Detail |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in result["results"]:
            http_cell = str(item["http_status"]) if item["http_status"] is not None else "—"
            detail = item["reason"].replace("|", "\\|")
            lines.append(
                f"| `{item['package']}` | `{item['repo']}` | `{item['status']}` | "
                f"`{http_cell}` | {detail} |"
            )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def _append_summary(path: Optional[str], markdown: str) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(markdown)


def _make_live_fetcher(repo_root: Path) -> LiveFetcher:
    return LiveFetcher(local_repos={"DecapodLabs/homebrew-tap": repo_root})


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--graph",
        default=str(DEFAULT_GRAPH_PATH),
        help="Path to release-graph.json (default: release-graph.json)",
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Local checkout path for DecapodLabs/homebrew-tap formula inspection",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    p_val = subparsers.add_parser(
        "validate", aliases=["validate-graph"], help="Validate DAG, tiers, pins, and invariants"
    )
    p_val.add_argument("--json", action="store_true", dest="as_json")

    p_status = subparsers.add_parser("status", help="Evaluate live upstream/downstream readiness")
    p_status.add_argument("--json", action="store_true", dest="as_json")
    p_status.add_argument("--json-out", help="Write full JSON status report to path")
    p_status.add_argument("--summary-file", help="Append Markdown summary to path")

    p_plan = subparsers.add_parser("plan", help="Output deterministic downstream dispatch plan")
    p_plan.add_argument("--json", action="store_true", dest="as_json")
    p_plan.add_argument("--summary-file", help="Append Markdown plan summary to path")

    p_disp = subparsers.add_parser(
        "dispatch", help="Emit repository_dispatch events for ready_to_upgrade packages"
    )
    mode_group = p_disp.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate and print planned dispatches without calling GitHub API (default)",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Emit live repository_dispatch calls using CASCADE_TOKEN or GH_TOKEN",
    )
    p_disp.add_argument("--json", action="store_true", dest="as_json")
    p_disp.add_argument("--summary-file", help="Append Markdown dispatch summary to path")
    p_disp.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any dispatch fails or is skipped due to missing token/scope",
    )

    args = parser.parse_args(argv)
    graph_path = Path(args.graph)
    repo_root = Path(args.repo_root)

    try:
        graph, graph_sha = load_graph(graph_path)
        topo_order = validate_graph(graph)
    except GraphValidationError as exc:
        if getattr(args, "as_json", False):
            print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        else:
            print(f"INVALID GRAPH: {exc}", file=sys.stderr)
        return 1

    if args.command in ("validate", "validate-graph"):
        result = {
            "valid": True,
            "schema_version": graph["schema_version"],
            "graph_sha": graph_sha,
            "package_count": len(topo_order),
            "topological_order": topo_order,
            "tiers": {pkg: graph["packages"][pkg]["tier"] for pkg in topo_order},
        }
        if args.as_json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Valid release graph (schema v{graph['schema_version']}, sha={graph_sha[:12]})")
            print(f"Topological order ({len(topo_order)} packages): {' -> '.join(topo_order)}")
        return 0

    fetcher = _make_live_fetcher(repo_root)
    report = evaluate_cascade(graph, graph_sha, fetcher)

    if args.command == "status":
        md = format_status_markdown(report)
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        _append_summary(args.summary_file, md)
        if args.as_json:
            print(json.dumps(report, indent=2))
        else:
            print(md)
        return 0

    plan = build_dispatch_plan(report)

    if args.command == "plan":
        md = format_plan_markdown(plan)
        _append_summary(args.summary_file, md)
        if args.as_json:
            print(json.dumps(plan, indent=2))
        else:
            print(md)
        return 0

    if args.command == "dispatch":
        apply_mode = bool(args.apply) and not bool(args.dry_run)
        outcome = execute_dispatch(plan, fetcher, apply=apply_mode)
        md = format_dispatch_markdown(outcome)
        _append_summary(args.summary_file, md)
        if args.as_json:
            print(json.dumps(outcome, indent=2))
        else:
            print(md)
        if args.strict and (outcome["error_count"] > 0 or outcome["skipped_count"] > 0):
            return 1
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
