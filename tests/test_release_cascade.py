"""Unit and end-to-end simulation tests for the DecapodLabs Release Cascade System."""
import contextlib
import copy
import hashlib
import io
import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import cascade  # noqa: E402
import sync  # noqa: E402


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_asset(name: str, payload: bytes, bad_digest: bool = False):
    digest = "sha256:" + ("0" * 64 if bad_digest else _sha256(payload))
    return {"name": name, "digest": digest}


def _make_package_release(
    pkg: str,
    ver: str,
    graph: dict,
    omit_assets=(),
    bad_digest_assets=(),
    prerelease: bool = False,
    draft: bool = False,
    published_at: str = "2026-12-25T05:00:00Z",
):
    tag = f"v{ver}"
    patterns = graph["packages"][pkg]["required_assets"]
    assets = []
    for name in cascade.expand_required_assets(patterns, tag):
        if name in omit_assets:
            continue
        blob = f"{pkg}:{ver}:{name}".encode()
        assets.append(_make_asset(name, blob, bad_digest=(name in bad_digest_assets)))
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": published_at,
        "assets": assets,
    }


def _make_darkmatter_sync_release(ver: str, payload_salt: str = "v1", bad_manifest_sha: bool = False):
    name = f"darkmatter_{ver}_darwin_arm64.tar.gz"
    blob = f"darkmatter:{ver}:{payload_salt}".encode()
    digest = _sha256(blob)
    sums = f"{digest}  {name}\n".encode()
    manifest_sha = ("f" * 64) if bad_manifest_sha else digest
    manifest = json.dumps(
        {
            "schema_version": "darkmatter.release.v1",
            "version": ver,
            "archive": {"filename": name, "sha256": manifest_sha},
        }
    ).encode()
    files = {
        name: blob,
        "SHA256SUMS": sums,
        "release-manifest.json": manifest,
    }
    release = {
        "tag_name": f"v{ver}",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-25T05:00:00Z",
        "assets": [_make_asset(fname, data) for fname, data in files.items()],
    }
    return release, files


class FakeFetcher(cascade.CascadeFetcher):
    """Deterministic in-memory fetcher for cascade unit tests."""

    def __init__(self, releases=None, crates=None, files=None, dispatch_outcomes=None):
        self.releases = releases or {}
        self.crates = crates or {}
        self.files = files or {}
        self.dispatch_outcomes = dispatch_outcomes or {}
        self.dispatches = []

    def fetch_releases(self, repo: str):
        return list(self.releases.get(repo, []))

    def fetch_crate_version(self, crate_name: str):
        return self.crates.get(crate_name)

    def fetch_file(self, repo: str, path: str, ref=None) -> str:
        key = (repo, path, ref)
        if key not in self.files:
            raise FileNotFoundError(f"Missing fixture file {key}")
        return self.files[key]

    def emit_dispatch(self, repo: str, event_type: str, client_payload: dict, token: str):
        self.dispatches.append(
            {
                "repo": repo,
                "event_type": event_type,
                "client_payload": client_payload,
                "token": token,
            }
        )
        if repo in self.dispatch_outcomes:
            return dict(self.dispatch_outcomes[repo])
        return {
            "status": "dispatched",
            "http_status": 204,
            "reason": f"repository_dispatch '{event_type}' accepted by {repo}",
        }


def _build_converged_fixture(graph: dict):
    """Build a fully converged ecosystem snapshot across all 6 public repos."""
    versions = {
        "memoria": "0.2.0",
        "amnion": "0.5.0",
        "decapod": "0.203.0",
        "pincher": "0.6.0",
        "darkmatter": "5.4.0",
    }
    releases = {
        graph["packages"][pkg]["release_repo"]: [_make_package_release(pkg, ver, graph)]
        for pkg, ver in versions.items()
    }
    crates = {
        "memoria-core": versions["memoria"],
        "memoria-ai": versions["memoria"],
        "amnion-ai": versions["amnion"],
        "decapod": versions["decapod"],
        "pincher": versions["pincher"],
    }
    files = {
        ("DecapodLabs/decapod", "Cargo.toml", None): (
            f'[package]\nname = "decapod"\nversion = "{versions["decapod"]}"\n'
            f'[dependencies]\nmemoria-core = "={versions["memoria"]}"\n'
        ),
        ("DecapodLabs/pincher", "Cargo.toml", None): (
            f'[package]\nname = "pincher"\nversion = "{versions["pincher"]}"\n'
            f'[dependencies]\ndecapod_kernel = {{ package = "decapod", version = "={versions["decapod"]}", default-features = false }}\n'
        ),
        ("DecapodLabs/pincher", "Cargo.toml", f"v{versions['pincher']}"): (
            f'[package]\nname = "pincher"\nversion = "{versions["pincher"]}"\n'
            f'[dependencies]\ndecapod_kernel = {{ package = "decapod", version = "={versions["decapod"]}", default-features = false }}\n'
        ),
        ("DecapodLabs/darkmatter", "scripts/build-release.sh", None): (
            f'PINCHER_VERSION="${{PINCHER_VERSION:-{versions["pincher"]}}}"\n'
            f'AMNION_VERSION="${{AMNION_VERSION:-{versions["amnion"]}}}"\n'
            f'DECAPOD_VERSION="${{DECAPOD_VERSION:-{versions["decapod"]}}}"\n'
            f'MEMORIA_VERSION="${{MEMORIA_VERSION:-{versions["memoria"]}}}"\n'
        ),
        ("DecapodLabs/homebrew-tap", "Formula/memoria.rb", None): (
            f'class Memoria < Formula\n  version "{versions["memoria"]}"\nend\n'
        ),
        ("DecapodLabs/homebrew-tap", "Formula/decapod.rb", None): (
            f'class Decapod < Formula\n  version "{versions["decapod"]}"\nend\n'
        ),
        ("DecapodLabs/homebrew-tap", "Formula/darkmatter.rb", None): (
            f'class Darkmatter < Formula\n  version "{versions["darkmatter"]}"\nend\n'
        ),
    }
    return versions, FakeFetcher(releases=releases, crates=crates, files=files)


class GraphValidationTests(unittest.TestCase):
    """Verify DAG validation, Kahn's topological sort, cycle rejection, and invariants."""

    def setUp(self):
        self.graph, self.graph_sha = cascade.load_graph(REPO_ROOT / "release-graph.json")

    def test_canonical_graph_is_valid_strict_dag(self):
        topo = cascade.validate_graph(self.graph)
        self.assertEqual(
            topo,
            ["amnion", "memoria", "decapod", "pincher", "darkmatter", "homebrew-tap"],
        )
        # Verify topological order respects every dependency edge.
        index = {pkg: i for i, pkg in enumerate(topo)}
        for pkg, spec in self.graph["packages"].items():
            for dep in spec["depends_on"]:
                self.assertLess(index[dep], index[pkg])
                self.assertLess(self.graph["packages"][dep]["tier"], spec["tier"])

    def test_rejects_cycles_via_kahn_topological_sort(self):
        cyclic = copy.deepcopy(self.graph)
        # Introduce cycle: memoria -> decapod -> pincher -> memoria
        cyclic["packages"]["memoria"]["depends_on"].append("pincher")
        cyclic["packages"]["pincher"]["downstream"].append("memoria")
        cyclic["packages"]["memoria"]["pins"]["pincher"] = {
            "file": "Cargo.toml",
            "kind": "cargo_dep",
            "key": "pincher",
        }
        with self.assertRaisesRegex(cascade.GraphValidationError, "cycle"):
            cascade.validate_graph(cyclic)

    def test_rejects_self_dependency_and_unknown_dependency(self):
        self_dep = copy.deepcopy(self.graph)
        self_dep["packages"]["decapod"]["depends_on"].append("decapod")
        with self.assertRaisesRegex(cascade.GraphValidationError, "cannot depend on itself"):
            cascade.validate_graph(self_dep)

        unknown = copy.deepcopy(self.graph)
        unknown["packages"]["decapod"]["depends_on"].append("nonexistent-pkg")
        with self.assertRaisesRegex(cascade.GraphValidationError, "unknown package"):
            cascade.validate_graph(unknown)

    def test_rejects_tier_monotonicity_violation(self):
        bad_tier = copy.deepcopy(self.graph)
        bad_tier["packages"]["pincher"]["tier"] = 1  # Same as decapod (tier 1)
        with self.assertRaisesRegex(cascade.GraphValidationError, "Tier monotonicity violated"):
            cascade.validate_graph(bad_tier)

    def test_rejects_asymmetric_downstream_edge(self):
        asym = copy.deepcopy(self.graph)
        asym["packages"]["decapod"]["downstream"].remove("pincher")
        with self.assertRaisesRegex(cascade.GraphValidationError, "Asymmetric edge"):
            cascade.validate_graph(asym)

    def test_rejects_invalid_schema_version(self):
        bad = copy.deepcopy(self.graph)
        bad["schema_version"] = 99
        with self.assertRaisesRegex(cascade.GraphValidationError, "schema_version"):
            cascade.validate_graph(bad)

    def test_cli_validate_command_succeeds(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cascade.main(["--graph", str(REPO_ROOT / "release-graph.json"), "validate", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertTrue(parsed["valid"])
        self.assertEqual(parsed["schema_version"], 1)
        self.assertEqual(parsed["package_count"], 6)
        self.assertEqual(
            parsed["topological_order"],
            ["amnion", "memoria", "decapod", "pincher", "darkmatter", "homebrew-tap"],
        )


class UpstreamCompletenessTests(unittest.TestCase):
    """Verify half-published releases (missing assets, bad digests, missing crates) are blocked."""

    def setUp(self):
        self.graph, self.graph_sha = cascade.load_graph(REPO_ROOT / "release-graph.json")
        self.now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=timezone.utc)

    def test_missing_sha256_asset_blocks_release_and_dependents(self):
        _, fetcher = _build_converged_fixture(self.graph)
        # Publish decapod v0.204.0 missing one required .sha256 asset.
        incomplete_dec = _make_package_release(
            "decapod",
            "0.204.0",
            self.graph,
            omit_assets=("decapod-aarch64-apple-darwin.tar.xz.sha256",),
        )
        fetcher.releases["DecapodLabs/decapod"] = [incomplete_dec]
        fetcher.crates["decapod"] = "0.204.0"

        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg = {n["package"]: n for n in report["nodes"]}

        self.assertEqual(by_pkg["decapod"]["status"], "upstream_incomplete")
        self.assertIn(
            "decapod-aarch64-apple-darwin.tar.xz.sha256",
            by_pkg["decapod"]["release"]["missing_assets"],
        )
        self.assertEqual(by_pkg["pincher"]["status"], "upstream_incomplete")
        self.assertEqual(by_pkg["darkmatter"]["status"], "upstream_incomplete")
        self.assertEqual(by_pkg["homebrew-tap"]["status"], "upstream_incomplete")

        plan = cascade.build_dispatch_plan(report)
        self.assertEqual(plan["actions"], [])

    def test_missing_crates_io_publication_blocks_half_published_release(self):
        _, fetcher = _build_converged_fixture(self.graph)
        # GitHub Release v0.204.0 has all assets, but crates.io is still at 0.203.0!
        complete_gh_dec = _make_package_release("decapod", "0.204.0", self.graph)
        fetcher.releases["DecapodLabs/decapod"] = [complete_gh_dec]
        fetcher.crates["decapod"] = "0.203.0"

        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg = {n["package"]: n for n in report["nodes"]}

        self.assertEqual(by_pkg["decapod"]["status"], "upstream_incomplete")
        self.assertIn("crates.io incomplete", by_pkg["decapod"]["reason"])
        self.assertEqual(by_pkg["pincher"]["status"], "upstream_incomplete")
        self.assertEqual(cascade.build_dispatch_plan(report)["actions"], [])

    def test_unrelated_branch_incomplete_does_not_block_independent_ready_node(self):
        _, fetcher = _build_converged_fixture(self.graph)
        # amnion v0.6.0 is missing amnion.sha256 -> blocks amnion and darkmatter ONLY.
        fetcher.releases["DecapodLabs/amnion"] = [
            _make_package_release("amnion", "0.6.0", self.graph, omit_assets=("amnion.sha256",))
        ]
        fetcher.crates["amnion-ai"] = "0.6.0"
        # Meanwhile decapod v0.204.0 is completely published on GitHub + crates.io!
        fetcher.releases["DecapodLabs/decapod"] = [
            _make_package_release("decapod", "0.204.0", self.graph)
        ]
        fetcher.crates["decapod"] = "0.204.0"

        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg = {n["package"]: n for n in report["nodes"]}

        self.assertEqual(by_pkg["amnion"]["status"], "upstream_incomplete")
        self.assertEqual(by_pkg["darkmatter"]["status"], "upstream_incomplete")
        # pincher does NOT depend on amnion, so it is ready to upgrade!
        self.assertEqual(by_pkg["pincher"]["status"], "ready_to_upgrade")
        self.assertEqual(by_pkg["pincher"]["stale_deps"], {"decapod": {"from": "0.203.0", "to": "0.204.0"}})


class DiamondBarrierTests(unittest.TestCase):
    """Verify diamond barrier hold when decapod advances and release once pincher rebuilds."""

    def setUp(self):
        self.graph, self.graph_sha = cascade.load_graph(REPO_ROOT / "release-graph.json")
        self.now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=timezone.utc)

    def test_diamond_barrier_holds_darkmatter_until_pincher_embeds_new_decapod(self):
        _, fetcher = _build_converged_fixture(self.graph)

        # Step 1: Decapod publishes verified v0.204.0 (GitHub + crates.io).
        # Pincher v0.6.0 still embeds decapod 0.203.0!
        fetcher.releases["DecapodLabs/decapod"] = [
            _make_package_release("decapod", "0.204.0", self.graph)
        ]
        fetcher.crates["decapod"] = "0.204.0"

        report_hold = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg = {n["package"]: n for n in report_hold["nodes"]}

        # Pincher is ready to upgrade to decapod 0.204.0.
        self.assertEqual(by_pkg["pincher"]["status"], "ready_to_upgrade")
        self.assertEqual(by_pkg["pincher"]["target_deps"], {"decapod": "0.204.0"})

        # Darkmatter MUST hold at the diamond barrier!
        self.assertEqual(by_pkg["darkmatter"]["status"], "waiting_on_diamond")
        self.assertIn("waiting for pincher to rebuild against decapod 0.204.0", by_pkg["darkmatter"]["reason"])
        self.assertIn("pincher v0.6.0 embeds decapod 0.203.0", by_pkg["darkmatter"]["reason"])
        self.assertFalse(by_pkg["darkmatter"]["diamond_checks"][0]["passed"])

        # Dispatch plan includes pincher and homebrew-tap (for decapod), NEVER darkmatter!
        plan_hold = cascade.build_dispatch_plan(report_hold)
        planned_pkgs = [a["package"] for a in plan_hold["actions"]]
        self.assertIn("pincher", planned_pkgs)
        self.assertNotIn("darkmatter", planned_pkgs)

        # Step 2: Pincher upgrades its pin, rebuilds, and publishes verified v0.7.0 embedding decapod 0.204.0!
        fetcher.releases["DecapodLabs/pincher"] = [
            _make_package_release("pincher", "0.7.0", self.graph)
        ]
        fetcher.crates["pincher"] = "0.7.0"
        pincher_cargo_070 = (
            '[package]\nname = "pincher"\nversion = "0.7.0"\n'
            '[dependencies]\ndecapod_kernel = { package = "decapod", version = "=0.204.0", default-features = false }\n'
        )
        fetcher.files[("DecapodLabs/pincher", "Cargo.toml", None)] = pincher_cargo_070
        fetcher.files[("DecapodLabs/pincher", "Cargo.toml", "v0.7.0")] = pincher_cargo_070

        report_release = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg2 = {n["package"]: n for n in report_release["nodes"]}

        self.assertEqual(by_pkg2["pincher"]["status"], "converged")
        # Diamond barrier releases immediately — darkmatter is now ready_to_upgrade!
        self.assertEqual(by_pkg2["darkmatter"]["status"], "ready_to_upgrade")
        self.assertTrue(by_pkg2["darkmatter"]["diamond_checks"][0]["passed"])
        self.assertEqual(
            by_pkg2["darkmatter"]["stale_deps"],
            {
                "decapod": {"from": "0.203.0", "to": "0.204.0"},
                "pincher": {"from": "0.6.0", "to": "0.7.0"},
            },
        )
        self.assertEqual(
            by_pkg2["darkmatter"]["target_deps"],
            {
                "decapod": "0.204.0",
                "pincher": "0.7.0",
                "amnion": "0.5.0",
                "memoria": "0.2.0",
            },
        )

        plan_release = cascade.build_dispatch_plan(report_release)
        dm_actions = [a for a in plan_release["actions"] if a["package"] == "darkmatter"]
        self.assertEqual(len(dm_actions), 1)
        self.assertEqual(dm_actions[0]["repo"], "DecapodLabs/darkmatter")
        self.assertEqual(dm_actions[0]["event_type"], "upstream-release-published")
        self.assertEqual(dm_actions[0]["client_payload"]["graph_sha"], self.graph_sha)


class IdempotencyAndDispatchTests(unittest.TestCase):
    """Verify converged no-op, dry-run, apply payloads, and token scope diagnostics."""

    def setUp(self):
        self.graph, self.graph_sha = cascade.load_graph(REPO_ROOT / "release-graph.json")
        self.now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=timezone.utc)

    def test_converged_graph_is_idempotent_noop(self):
        _, fetcher = _build_converged_fixture(self.graph)
        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        for node in report["nodes"]:
            self.assertEqual(node["status"], "converged", node["package"])

        plan = cascade.build_dispatch_plan(report)
        self.assertEqual(plan["action_count"], 0)
        self.assertEqual(plan["actions"], [])

        outcome = cascade.execute_dispatch(plan, fetcher, apply=True, token="tok_test")
        self.assertEqual(outcome["action_count"], 0)
        self.assertEqual(fetcher.dispatches, [])

        # Markdown formatters render cleanly.
        self.assertIn("DecapodLabs Release Cascade Status", cascade.format_status_markdown(report))
        self.assertIn("No downstream repositories", cascade.format_plan_markdown(plan))
        self.assertIn("No dispatches emitted", cascade.format_dispatch_markdown(outcome))

    def test_dispatch_dry_run_apply_missing_token_and_insufficient_scope(self):
        _, fetcher = _build_converged_fixture(self.graph)
        # Advance memoria to 0.3.0 so decapod is ready_to_upgrade.
        fetcher.releases["DecapodLabs/memoria"] = [
            _make_package_release("memoria", "0.3.0", self.graph)
        ]
        fetcher.crates["memoria-core"] = "0.3.0"
        fetcher.crates["memoria-ai"] = "0.3.0"

        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        plan = cascade.build_dispatch_plan(report)
        self.assertIn("decapod", [a["package"] for a in plan["actions"]])

        # 1) Dry-run emits zero API calls.
        dry = cascade.execute_dispatch(plan, fetcher, apply=False, token="tok_test")
        self.assertEqual(dry["mode"], "dry_run")
        self.assertEqual(fetcher.dispatches, [])
        self.assertTrue(all(r["status"] == "dry_run" for r in dry["results"]))

        # 2) Apply with empty token returns structured skipped_no_token diagnostics.
        no_tok = cascade.execute_dispatch(plan, fetcher, apply=True, token="")
        self.assertEqual(no_tok["mode"], "apply")
        self.assertEqual(no_tok["dispatched_count"], 0)
        self.assertEqual(no_tok["skipped_count"], plan["action_count"])
        self.assertTrue(all(r["status"] == "skipped_no_token" for r in no_tok["results"]))
        self.assertEqual(fetcher.dispatches, [])

        # 3) Apply with token lacking cross-repo scope returns structured skipped_insufficient_scope.
        fetcher.dispatch_outcomes["DecapodLabs/decapod"] = {
            "status": "skipped_insufficient_scope",
            "http_status": 403,
            "reason": "Token lacks cross-repo dispatch permission for DecapodLabs/decapod (HTTP 403)",
        }
        applied = cascade.execute_dispatch(plan, fetcher, apply=True, token="tok_limited")
        by_repo = {r["repo"]: r for r in applied["results"]}
        self.assertEqual(by_repo["DecapodLabs/decapod"]["status"], "skipped_insufficient_scope")
        self.assertEqual(by_repo["DecapodLabs/decapod"]["http_status"], 403)
        self.assertEqual(by_repo["DecapodLabs/darkmatter"]["status"], "dispatched")
        self.assertGreaterEqual(len(fetcher.dispatches), 2)
        sent_dec = next(d for d in fetcher.dispatches if d["repo"] == "DecapodLabs/decapod")
        self.assertEqual(sent_dec["event_type"], "upstream-release-published")
        self.assertEqual(sent_dec["client_payload"]["package"], "decapod")
        self.assertEqual(sent_dec["client_payload"]["target_deps"], {"memoria": "0.3.0"})
        self.assertEqual(sent_dec["client_payload"]["graph_sha"], self.graph_sha)

    def test_downstream_pin_ahead_of_upstream_never_downgrades(self):
        _, fetcher = _build_converged_fixture(self.graph)
        # Pincher main already bumps decapod_kernel to 0.204.0 before decapod releases 0.204.0.
        fetcher.files[("DecapodLabs/pincher", "Cargo.toml", None)] = (
            '[package]\nname = "pincher"\nversion = "0.7.0"\n'
            '[dependencies]\ndecapod_kernel = { package = "decapod", version = "=0.204.0", default-features = false }\n'
        )
        report = cascade.evaluate_cascade(self.graph, self.graph_sha, fetcher, now=self.now)
        by_pkg = {n["package"]: n for n in report["nodes"]}
        self.assertEqual(by_pkg["pincher"]["status"], "converged")
        self.assertIn("decapod", by_pkg["pincher"]["ahead_deps"])
        self.assertEqual(cascade.build_dispatch_plan(report)["actions"], [])


class DarkmatterSyncAndWorkflowTests(unittest.TestCase):
    """Verify scripts/sync.py darkmatter reconciliation and workflow contracts."""

    def _seed_darkmatter_formula(self, fdir: Path, ver: str):
        src = (REPO_ROOT / "Formula" / "darkmatter.rb").read_text()
        old = re.search(r'^  version "([^"]+)"$', src, re.M)[1]
        seeded = src.replace(f'version "{old}"', f'version "{ver}"', 1)
        seeded = re.sub(r'sha256 "[0-9a-f]{64}"', 'sha256 "' + ("b" * 64) + '"', seeded)
        fdir.mkdir(parents=True, exist_ok=True)
        (fdir / "darkmatter.rb").write_text(seeded)

    def test_sync_darkmatter_reconciles_formula_and_is_idempotent(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            self._seed_darkmatter_formula(fdir, "5.3.0")
            rel, files = _make_darkmatter_sync_release("5.4.0")
            expected_sha = _sha256(files["darkmatter_5.4.0_darwin_arm64.tar.gz"])
            seen_repos = []

            def fetch_rels(repo):
                seen_repos.append(repo)
                return [rel]

            def download(_app, _repo, _tag, dest: Path):
                for name, data in files.items():
                    (dest / name).write_bytes(data)

            changed = sync.sync(
                "darkmatter",
                formula_dir=fdir,
                fetch_releases=fetch_rels,
                download_release=download,
            )
            self.assertTrue(changed)
            self.assertEqual(seen_repos, ["DecapodLabs/darkmatter-releases"])
            self.assertEqual(sync.formula_version("darkmatter", fdir), "5.4.0")
            rendered = (fdir / "darkmatter.rb").read_text()
            self.assertIn(f'sha256 "{expected_sha}"', rendered)
            self.assertIn("depends_on arch: :arm64", rendered)
            self.assertIn("depends_on macos: :sonoma", rendered)
            self.assertIn('bin.install "darkmatter"', rendered)
            self.assertIn('libexec.install "Darkmatter.app"', rendered)

            # Second identical run is a clean no-op.
            changed2 = sync.sync(
                "darkmatter",
                formula_dir=fdir,
                fetch_releases=fetch_rels,
                download_release=download,
            )
            self.assertFalse(changed2)

    def test_sync_darkmatter_rejects_manifest_mismatch_downgrade_and_contract_violation(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            self._seed_darkmatter_formula(fdir, "5.3.0")

            # Mismatched release-manifest.json archive sha256 fails closed.
            bad_rel, bad_files = _make_darkmatter_sync_release("5.4.0", bad_manifest_sha=True)

            def dl_bad(_app, _repo, _tag, dest: Path):
                for name, data in bad_files.items():
                    (dest / name).write_bytes(data)

            with self.assertRaisesRegex(ValueError, "archive sha256 mismatch"):
                sync.sync(
                    "darkmatter",
                    formula_dir=fdir,
                    fetch_releases=lambda _: [bad_rel],
                    download_release=dl_bad,
                )

            # Downgrade fails closed.
            old_rel, old_files = _make_darkmatter_sync_release("5.2.9")
            with self.assertRaisesRegex(ValueError, "Refusing downgrade"):
                sync.sync(
                    "darkmatter",
                    formula_dir=fdir,
                    fetch_releases=lambda _: [old_rel],
                    download_release=lambda _a, _r, _t, d: [
                        (d / n).write_bytes(b) for n, b in old_files.items()
                    ],
                )

            # Violating formula isolation contract (removing arch pin) fails closed.
            broken = (fdir / "darkmatter.rb").read_text().replace("  depends_on arch: :arm64\n", "")
            (fdir / "darkmatter.rb").write_text(broken)
            good_rel, good_files = _make_darkmatter_sync_release("5.4.0")
            with self.assertRaisesRegex(ValueError, "must declare depends_on arch: :arm64"):
                sync.sync(
                    "darkmatter",
                    formula_dir=fdir,
                    fetch_releases=lambda _: [good_rel],
                    download_release=lambda _a, _r, _t, d: [
                        (d / n).write_bytes(b) for n, b in good_files.items()
                    ],
                )

    def test_sync_and_cascade_workflow_contracts(self):
        sync_yml = (REPO_ROOT / ".github" / "workflows" / "sync.yml").read_text()
        self.assertIn("Verify Darkmatter", sync_yml)
        self.assertIn("python3 scripts/sync.py darkmatter", sync_yml)
        self.assertIn("git add Formula/darkmatter.rb", sync_yml)
        self.assertIn("upstream-release-published", sync_yml)

        cascade_yml = (REPO_ROOT / ".github" / "workflows" / "cascade.yml").read_text()
        self.assertIn("repository_dispatch:", cascade_yml)
        self.assertIn("types: [upstream-release-published]", cascade_yml)
        self.assertIn("workflow_dispatch:", cascade_yml)
        self.assertIn("cron: '11,26,41,56 * * * *'", cascade_yml)
        self.assertIn("python3 scripts/cascade.py validate", cascade_yml)
        self.assertIn("python3 scripts/cascade.py status", cascade_yml)
        self.assertIn("python3 scripts/cascade.py plan --json", cascade_yml)
        self.assertIn("python3 scripts/cascade.py dispatch --apply", cascade_yml)
        self.assertIn("python3 scripts/cascade.py dispatch --dry-run", cascade_yml)
        # Ensure secrets are never referenced directly inside a step `if:` expression.
        for line in cascade_yml.splitlines():
            if re.match(r"^\s+if:", line):
                self.assertNotIn("secrets.", line, f"Invalid secrets usage in if: {line}")


if __name__ == "__main__":
    unittest.main()
