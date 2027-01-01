"""Unit and simulation tests for sync, freshness monitoring, workflows, and formula contracts."""
import hashlib
import re
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import freshness  # noqa: E402
import sync  # noqa: E402


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_release(app: str, ver: str, published_at="2026-12-24T12:00:00Z",
                  prerelease=False, draft=False, omit_assets=(), bad_digest_assets=(),
                  payload_salt="v1"):
    tag = f"v{ver}"
    files = {}
    if app == "memoria":
        sum_lines = []
        for target in sync.TARGETS:
            name = f"memoria-{tag}-{target}.tar.gz"
            blob = f"{app}:{ver}:{target}:{payload_salt}".encode()
            files[name] = blob
            sum_lines.append(f"{_sha256(blob)}  {name}")
        files["SHA256SUMS.txt"] = ("\n".join(sum_lines) + "\n").encode()
    elif app == "decapod":
        for target in sync.TARGETS:
            name = f"decapod-{target}.tar.xz"
            blob = f"{app}:{ver}:{target}:{payload_salt}".encode()
            files[name] = blob
            files[name + ".sha256"] = f"{_sha256(blob)}  {name}\n".encode()
    elif app == "darkmatter":
        name = f"darkmatter_{ver}_darwin_arm64.tar.gz"
        blob = f"{app}:{ver}:{payload_salt}".encode()
        files[name] = blob
        files["SHA256SUMS"] = f"{_sha256(blob)}  {name}\n".encode()
        files["release-manifest.json"] = b'{"version":"' + ver.encode() + b'"}'

    assets = []
    for name, blob in files.items():
        if name in omit_assets:
            continue
        digest = "sha256:" + ("0" * 64 if name in bad_digest_assets else _sha256(blob))
        assets.append({"name": name, "digest": digest})

    release = {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "published_at": published_at,
        "assets": assets,
    }
    return release, files


def _seed_formula(formula_dir: Path, app: str, ver: str):
    src = (REPO_ROOT / "Formula" / f"{app}.rb").read_text()
    old = re.search(r'^  version "([^"]+)"$', src, re.M)[1]
    seeded = src.replace(f'version "{old}"', f'version "{ver}"', 1)
    seeded = re.sub(r'sha256 "[0-9a-f]{64}"', 'sha256 "' + ("a" * 64) + '"', seeded)
    formula_dir.mkdir(parents=True, exist_ok=True)
    (formula_dir / f"{app}.rb").write_text(seeded)


def _write_files(files_by_tag):
    def _download(_app, _repo, tag, destination: Path):
        for name, blob in files_by_tag[tag].items():
            (destination / name).write_bytes(blob)
    return _download


class WorkflowInvariantTests(unittest.TestCase):
    """Verify #10 writer/verifier decoupling and #11 schedule/freshness workflow structure."""

    def test_sync_workflow_decouples_writer_lock_from_verify_matrix(self):
        text = (REPO_ROOT / ".github" / "workflows" / "sync.yml").read_text()
        # No top-level concurrency key (which would hold the lock across verify).
        self.assertIsNone(re.search(r"^concurrency:", text, re.M))
        # Job-level concurrency strictly on sync, serialized with cancel-in-progress: false.
        sync_block = text.split("\n  verify:\n")[0]
        verify_block = text.split("\n  verify:\n")[1]
        self.assertRegex(
            sync_block,
            re.compile(r"^\s{4}concurrency:\n\s{6}group:\s+stable-formulae-sync\n\s{6}cancel-in-progress:\s+false$", re.M),
        )
        self.assertNotIn("concurrency:", verify_block)
        # Credentials remain scoped strictly to sync; verify stays read-only.
        self.assertIn("contents: write", sync_block)
        self.assertNotIn("contents: write", verify_block)
        self.assertIn("contents: read", verify_block)
        # Pinned SHA passed to verify and skipped on unchanged replay.
        self.assertIn("needs.sync.outputs.revision != ''", verify_block)
        self.assertIn("revision: ${{ needs.sync.outputs.revision }}", verify_block)
        # #11 triggers: high-frequency staggered cron + repository_dispatch + workflow_dispatch.
        self.assertIn("cron: '7,22,37,52 * * * *'", text)
        self.assertIn("repository_dispatch:", text)
        self.assertIn("workflow_dispatch:", text)

    def test_freshness_workflow_is_read_only_and_independent(self):
        text = (REPO_ROOT / ".github" / "workflows" / "freshness.yml").read_text()
        self.assertNotIn("contents: write", text)
        self.assertIn("contents: read", text)
        self.assertIn("actions: read", text)
        self.assertIn("schedule:", text)
        self.assertIn("scripts/freshness.py", text)
        self.assertIn("--fail-on-lag", text)
        self.assertIn("--fail-on-missed-schedule", text)

    def test_test_workflow_pins_revision_and_runs_unit_tests(self):
        text = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text()
        self.assertNotIn("contents: write", text)
        self.assertIn("unit-tests:", text)
        self.assertIn("python3 -m unittest discover -s tests -v", text)
        self.assertIn('git checkout --detach "$REVISION"', text)
        self.assertIn("'tests/**'", text)


class SyncReconciliationTests(unittest.TestCase):
    """Verify #11 Criterion 3: delayed/duplicate triggers, prereleases, consecutive releases, and safety guards."""

    def test_delayed_and_duplicate_triggers_converge_without_duplicate_writes(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "decapod", "0.199.0")
            rel, files = _make_release("decapod", "0.200.0", published_at="2026-12-23T00:08:00Z")
            dl_calls = []

            def download(app, repo, tag, dest):
                dl_calls.append(tag)
                _write_files({tag: files})(app, repo, tag, dest)

            changed1 = sync.sync("decapod", formula_dir=fdir, fetch_releases=lambda _: [rel], download_release=download)
            self.assertTrue(changed1)
            self.assertEqual(sync.formula_version("decapod", fdir), "0.200.0")
            self.assertEqual(dl_calls, ["v0.200.0"])
            content_after_first = (fdir / "decapod.rb").read_text()

            # Duplicate trigger must be a clean no-op without re-downloading or rewriting.
            changed2 = sync.sync("decapod", formula_dir=fdir, fetch_releases=lambda _: [rel], download_release=download)
            self.assertFalse(changed2)
            self.assertEqual(dl_calls, ["v0.200.0"])
            self.assertEqual((fdir / "decapod.rb").read_text(), content_after_first)

    def test_prerelease_and_draft_ignored(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "memoria", "0.1.0")
            stable, files_stable = _make_release("memoria", "0.1.1")
            pre, _ = _make_release("memoria", "0.2.0", prerelease=True)
            pre["tag_name"] = "v0.2.0-rc.1"
            draft, _ = _make_release("memoria", "0.3.0", draft=True)

            changed = sync.sync(
                "memoria",
                formula_dir=fdir,
                fetch_releases=lambda _: [draft, pre, stable],
                download_release=_write_files({"v0.1.1": files_stable}),
            )
            self.assertTrue(changed)
            self.assertEqual(sync.formula_version("memoria", fdir), "0.1.1")

    def test_two_consecutive_stable_releases_converge_to_newest_complete(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "decapod", "0.200.0")
            r1, f1 = _make_release("decapod", "0.201.0")
            r2, f2 = _make_release("decapod", "0.201.1")

            changed = sync.sync(
                "decapod",
                formula_dir=fdir,
                fetch_releases=lambda _: [r2, r1],
                download_release=_write_files({"v0.201.0": f1, "v0.201.1": f2}),
            )
            self.assertTrue(changed)
            self.assertEqual(sync.formula_version("decapod", fdir), "0.201.1")

    def test_incomplete_newer_release_advances_to_newest_complete_then_reports_unavailable(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "memoria", "0.1.0")
            r1, f1 = _make_release("memoria", "0.1.1")
            r2_incomplete, _ = _make_release(
                "memoria", "0.2.0", omit_assets=("memoria-v0.2.0-aarch64-apple-darwin.tar.gz",)
            )
            with self.assertRaises(RuntimeError) as ctx:
                sync.sync(
                    "memoria",
                    formula_dir=fdir,
                    fetch_releases=lambda _: [r2_incomplete, r1],
                    download_release=_write_files({"v0.1.1": f1}),
                )
            self.assertIn("assets_unavailable", str(ctx.exception))
            self.assertIn("memoria-v0.2.0-aarch64-apple-darwin.tar.gz", str(ctx.exception))
            # Intermediate complete release still converged!
            self.assertEqual(sync.formula_version("memoria", fdir), "0.1.1")

            # Once v0.2.0 assets finish uploading, subsequent sync converges cleanly.
            r2_complete, f2 = _make_release("memoria", "0.2.0")
            changed = sync.sync(
                "memoria",
                formula_dir=fdir,
                fetch_releases=lambda _: [r2_complete, r1],
                download_release=_write_files({"v0.2.0": f2}),
            )
            self.assertTrue(changed)
            self.assertEqual(sync.formula_version("memoria", fdir), "0.2.0")

    def test_refuses_downgrade_and_same_version_tamper_and_bad_digest(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "decapod", "0.201.2")
            older, f_old = _make_release("decapod", "0.201.1")
            with self.assertRaisesRegex(ValueError, "Refusing downgrade"):
                sync.sync("decapod", formula_dir=fdir, fetch_releases=lambda _: [older],
                          download_release=_write_files({"v0.201.1": f_old}))

            # Reconcile 0.201.3 legitimately first, then verify tampered 0.201.3 is rejected.
            good, f_good = _make_release("decapod", "0.201.3", payload_salt="orig")
            sync.sync("decapod", formula_dir=fdir, fetch_releases=lambda _: [good],
                      download_release=_write_files({"v0.201.3": f_good}))

            tampered, f_tampered = _make_release("decapod", "0.201.3", payload_salt="replaced")
            with self.assertRaisesRegex(ValueError, "Same-version artifact changed"):
                sync.sync("decapod", verify=True, formula_dir=fdir, fetch_releases=lambda _: [tampered],
                          download_release=_write_files({"v0.201.3": f_tampered}))

            # Mismatched GitHub asset digest must be rejected during download verification.
            bad, f_bad = _make_release("decapod", "0.201.4", bad_digest_assets=("decapod-aarch64-apple-darwin.tar.xz",))
            with self.assertRaisesRegex(ValueError, "decapod-aarch64-apple-darwin.tar.xz"):
                sync.sync("decapod", formula_dir=fdir, fetch_releases=lambda _: [bad],
                          download_release=_write_files({"v0.201.4": f_bad}))


class DecoupledWriterSimulationTests(unittest.TestCase):
    """Simulate #10 acceptance: delayed first verification matrix + concurrent second product update + retry."""

    def test_second_release_lands_while_first_matrix_waits_and_retry_preserves_both_blobs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin = root / "origin.git"
            subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True)

            seed = root / "seed"
            subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(seed), "checkout", "-q", "-b", "main"], check=True)
            _seed_formula(seed / "Formula", "decapod", "0.199.0")
            _seed_formula(seed / "Formula", "memoria", "0.1.0")
            subprocess.run(["git", "-C", str(seed), "add", "Formula"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "Seed formulae"], check=True)
            subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True)

            def run_serialized_writer(name, decapod_rels, decapod_files, memoria_rels, memoria_files):
                wt = root / f"writer-{name}"
                subprocess.run(["git", "clone", "-q", "-b", "main", str(origin), str(wt)], check=True)
                subprocess.run(["git", "-C", str(wt), "config", "user.name", "bot"], check=True)
                subprocess.run(["git", "-C", str(wt), "config", "user.email", "bot@example.invalid"], check=True)
                sync.sync("decapod", formula_dir=wt / "Formula",
                          fetch_releases=lambda _: decapod_rels,
                          download_release=_write_files(decapod_files))
                sync.sync("memoria", formula_dir=wt / "Formula",
                          fetch_releases=lambda _: memoria_rels,
                          download_release=_write_files(memoria_files))
                subprocess.run(["git", "-C", str(wt), "add", "Formula/decapod.rb", "Formula/memoria.rb"], check=True)
                diff = subprocess.run(["git", "-C", str(wt), "diff", "--cached", "--quiet"])
                if diff.returncode == 0:
                    return None  # Unchanged replay skips verification
                subprocess.run(["git", "-C", str(wt), "commit", "-q", "-m", f"Sync {name}"], check=True)
                subprocess.run(["git", "-C", str(wt), "push", "-q", "origin", "HEAD:main"], check=True)
                return subprocess.check_output(["git", "-C", str(wt), "rev-parse", "HEAD"]).decode().strip()

            dec_0, dec_0_f = _make_release("decapod", "0.199.0")
            mem_0, mem_0_f = _make_release("memoria", "0.1.0")
            dec_1, dec_1_f = _make_release("decapod", "0.200.0")
            mem_1, mem_1_f = _make_release("memoria", "0.1.1")

            # 1) First writer publishes Decapod 0.200.0 -> C1 and immediately releases writer lock.
            c1 = run_serialized_writer("decapod", [dec_1, dec_0], {"v0.200.0": dec_1_f}, [mem_0], {"v0.1.0": mem_0_f})
            self.assertIsNotNone(c1)

            # First read-only matrix begins and waits on macOS runner (pinned to C1).
            # 2) Before C1 verification finishes, second writer runs against latest main (C1) and publishes Memoria 0.1.1 -> C2.
            c2 = run_serialized_writer("memoria", [dec_1, dec_0], {"v0.200.0": dec_1_f}, [mem_1, mem_0], {"v0.1.1": mem_1_f})
            self.assertIsNotNone(c2)
            self.assertNotEqual(c1, c2)

            # Verify origin/main at C2 preserved BOTH updates in order (C1 is parent of C2).
            parent_of_c2 = subprocess.check_output(["git", "--git-dir", str(origin), "rev-parse", f"{c2}^"]).decode().strip()
            self.assertEqual(parent_of_c2, c1)
            dec_blob_before = subprocess.check_output(["git", "--git-dir", str(origin), "rev-parse", f"main:Formula/decapod.rb"]).decode().strip()
            mem_blob_before = subprocess.check_output(["git", "--git-dir", str(origin), "rev-parse", f"main:Formula/memoria.rb"]).decode().strip()

            # 3) Delayed retry of C1 read-only verification checks out exact C1 without touching main.
            verifier = root / "verify-c1-retry"
            subprocess.run(["git", "clone", "-q", str(origin), str(verifier)], check=True)
            subprocess.run(["git", "-C", str(verifier), "checkout", "-q", "--detach", c1], check=True)
            self.assertEqual(sync.formula_version("decapod", verifier / "Formula"), "0.200.0")
            self.assertEqual(sync.formula_version("memoria", verifier / "Formula"), "0.1.0")

            # Verify C2 verifier sees both updates.
            verifier2 = root / "verify-c2"
            subprocess.run(["git", "clone", "-q", str(origin), str(verifier2)], check=True)
            subprocess.run(["git", "-C", str(verifier2), "checkout", "-q", "--detach", c2], check=True)
            self.assertEqual(sync.formula_version("decapod", verifier2 / "Formula"), "0.200.0")
            self.assertEqual(sync.formula_version("memoria", verifier2 / "Formula"), "0.1.1")

            # Both blobs on main are completely unchanged after retrying C1.
            self.assertEqual(
                subprocess.check_output(["git", "--git-dir", str(origin), "rev-parse", "main:Formula/decapod.rb"]).decode().strip(),
                dec_blob_before,
            )
            self.assertEqual(
                subprocess.check_output(["git", "--git-dir", str(origin), "rev-parse", "main:Formula/memoria.rb"]).decode().strip(),
                mem_blob_before,
            )

            # 4) Unchanged replay produces no revision -> verification skipped.
            c3 = run_serialized_writer("replay", [dec_1, dec_0], {"v0.200.0": dec_1_f}, [mem_1, mem_0], {"v0.1.1": mem_1_f})
            self.assertIsNone(c3)


class FreshnessMonitorTests(unittest.TestCase):
    """Verify #11 Criterion 1: lag targets, missed schedules, and unavailable assets vs missed triggers."""

    def setUp(self):
        self.now = datetime(2026, 12, 24, 20, 0, 0, tzinfo=timezone.utc)

    def _run(self, rid, minutes_ago, event="schedule", conclusion="success"):
        ts = (self.now - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"id": rid, "event": event, "created_at": ts, "updated_at": ts, "conclusion": conclusion,
                "html_url": f"https://example.invalid/runs/{rid}"}

    def test_healthy_schedule_and_up_to_date_formulae(self):
        dec, _ = _make_release("decapod", "0.201.2", published_at="2026-12-24T18:00:00Z")
        mem, _ = _make_release("memoria", "0.2.0", published_at="2026-12-23T08:52:42Z")
        dm, _ = _make_release("darkmatter", "5.2.10", published_at="2026-12-22T02:07:26Z")
        runs = [self._run(3, 12), self._run(2, 27), self._run(1, 42)]

        report = freshness.evaluate_tap(
            formula_versions={"decapod": "0.201.2", "memoria": "0.2.0", "darkmatter": "5.2.10"},
            releases_by_app={"decapod": [dec], "memoria": [mem], "darkmatter": [dm]},
            sync_runs=runs,
            now=self.now,
            formula_commits={"decapod": {"sha": "abc1234567", "committed_at": "2026-12-24T18:10:00Z"}},
        )
        self.assertEqual(report["overall_status"], "ok")
        self.assertEqual(report["schedule"]["status"], "healthy")
        self.assertFalse(report["schedule_breached"])
        self.assertEqual(report["lag_breaches"], [])
        dec_entry = next(f for f in report["formulae"] if f["app"] == "decapod")
        self.assertEqual(dec_entry["last_propagation"]["elapsed_minutes"], 10.0)
        summary = freshness.format_markdown_summary(report)
        self.assertIn("Homebrew Tap Freshness & Schedule Report", summary)

    def test_distinguishes_unavailable_assets_from_missed_trigger_and_sync_failure(self):
        # 1) Decapod: complete stable release published 95 min ago, NO sync runs after publish -> missed trigger!
        dec_complete, _ = _make_release("decapod", "0.202.0", published_at="2026-12-24T18:25:00Z")
        # 2) Memoria: stable release published 120 min ago, MISSING asset -> assets_unavailable (NOT missed trigger!)
        mem_incomplete, _ = _make_release(
            "memoria", "0.2.1", published_at="2026-12-24T18:00:00Z",
            omit_assets=("SHA256SUMS.txt",),
        )
        # 3) Darkmatter: manual formula behind -> manual_release_behind (NOT auto-sync lag breach!)
        dm_new, _ = _make_release("darkmatter", "5.2.11", published_at="2026-12-24T10:00:00Z")
        # Last scheduled run was 180 min ago -> missed_schedule!
        runs = [self._run(10, 180)]

        report = freshness.evaluate_tap(
            formula_versions={"decapod": "0.201.2", "memoria": "0.2.0", "darkmatter": "5.2.10"},
            releases_by_app={"decapod": [dec_complete], "memoria": [mem_incomplete], "darkmatter": [dm_new]},
            sync_runs=runs,
            now=self.now,
        )
        by_app = {f["app"]: f for f in report["formulae"]}
        self.assertEqual(by_app["decapod"]["status"], "lag_exceeded_missed_trigger")
        self.assertEqual(by_app["memoria"]["status"], "assets_unavailable")
        self.assertEqual(by_app["memoria"]["missing_assets"], ["SHA256SUMS.txt"])
        self.assertEqual(by_app["darkmatter"]["status"], "manual_release_behind")
        self.assertEqual(report["lag_breaches"], ["decapod"])
        self.assertEqual(report["incomplete_asset_breaches"], ["memoria"])
        self.assertTrue(report["schedule_breached"])

        # Now add a sync run that ran AFTER decapod published (30 min ago), yet formula still behind -> sync_failed!
        runs_with_attempt = [self._run(11, 30, event="schedule", conclusion="failure"), self._run(10, 180)]
        report2 = freshness.evaluate_tap(
            formula_versions={"decapod": "0.201.2"},
            releases_by_app={"decapod": [dec_complete]},
            sync_runs=runs_with_attempt,
            now=self.now,
        )
        self.assertEqual(report2["formulae"][0]["status"], "lag_exceeded_sync_failed")

    def test_pending_within_target_and_ignored_prerelease(self):
        dec_new, _ = _make_release("decapod", "0.202.0", published_at="2026-12-24T19:40:00Z")
        mem_cur, _ = _make_release("memoria", "0.2.0", published_at="2026-12-23T08:52:42Z")
        mem_pre, _ = _make_release("memoria", "0.3.0", published_at="2026-12-24T19:00:00Z", prerelease=True)
        mem_pre["tag_name"] = "v0.3.0-rc.1"
        runs = [self._run(1, 10)]

        report = freshness.evaluate_tap(
            formula_versions={"decapod": "0.201.2", "memoria": "0.2.0"},
            releases_by_app={"decapod": [dec_new], "memoria": [mem_pre, mem_cur]},
            sync_runs=runs,
            now=self.now,
        )
        by_app = {f["app"]: f for f in report["formulae"]}
        self.assertEqual(by_app["decapod"]["status"], "pending_within_target")
        self.assertEqual(by_app["memoria"]["status"], "up_to_date")
        self.assertEqual(by_app["memoria"]["ignored_prereleases"], ["v0.3.0-rc.1"])
        self.assertEqual(report["overall_status"], "ok")


class FormulaPackagingContractTests(unittest.TestCase):
    """Verify #3 static formula packaging contracts."""

    def test_darkmatter_formula_platform_and_isolation_contract(self):
        text = (REPO_ROOT / "Formula" / "darkmatter.rb").read_text()
        self.assertIn("depends_on arch: :arm64", text)
        self.assertIn("depends_on macos: :sonoma", text)
        self.assertIn('bin.install "darkmatter"', text)
        self.assertIn('libexec.install "Darkmatter.app"', text)
        # Must not install standalone decapod or memoria onto PATH or declare false deps.
        self.assertNotIn('bin.install "decapod"', text)
        self.assertNotIn('bin.install "memoria"', text)
        self.assertNotIn('depends_on "memoria"', text)

    def test_decapod_and_memoria_have_four_target_sha256_pins(self):
        for app in ("decapod", "memoria"):
            text = (REPO_ROOT / "Formula" / f"{app}.rb").read_text()
            hashes = re.findall(r'sha256 "[0-9a-f]{64}"', text)
            self.assertEqual(len(hashes), 4, app)
            self.assertIn("test do", text)

    def test_native_formula_selection(self):
        script = REPO_ROOT / "scripts" / "test-native.sh"
        for system, arch in (("Darwin", "arm64"), ("Darwin", "x86_64"),
                             ("Linux", "aarch64"), ("Linux", "x86_64")):
            with self.subTest(system=system, arch=arch):
                expected = ["decapod", "memoria"]
                if (system, arch) == ("Darwin", "arm64"):
                    expected.append("darkmatter")
                command = """
                    uname() { if [[ "$1" == -s ]]; then echo "$system"; else echo "$arch"; fi; }
                    system=$1 arch=$2
                    source "$3" --list
                """
                result = subprocess.check_output(
                    ["bash", "-c", command, "test", system, arch, str(script)], text=True)
                self.assertEqual(result.splitlines(), expected)

    def test_decapod_formula_depends_on_memoria_without_link_conflicts(self):
        text = (REPO_ROOT / "Formula" / "decapod.rb").read_text()
        self.assertIn(sync.DECAPOD_MEMORIA_DEP, text)
        self.assertIn('bin.install "decapod"', text)
        self.assertNotIn('bin.install "memoria"', text)
        self.assertIn('Formula["decapodlabs/tap/memoria"].opt_bin', text)

        native_test = (REPO_ROOT / "scripts" / "test-native.sh").read_text()
        self.assertIn('test "$(command -v memoria)" = "$(brew --prefix)/bin/memoria"', native_test)
        self.assertIn('brew uninstall --force "$formula"', native_test)
        self.assertNotIn('brew uninstall "$formula"', native_test)

    def test_sync_preserves_and_enforces_decapod_memoria_dependency(self):
        with TemporaryDirectory() as tmp:
            fdir = Path(tmp) / "Formula"
            _seed_formula(fdir, "decapod", "0.200.0")
            rel, files = _make_release("decapod", "0.201.0")
            changed = sync.sync(
                "decapod",
                formula_dir=fdir,
                fetch_releases=lambda _: [rel],
                download_release=_write_files({"v0.201.0": files}),
            )
            self.assertTrue(changed)
            updated = (fdir / "decapod.rb").read_text()
            self.assertIn(sync.DECAPOD_MEMORIA_DEP, updated)

            # Removing the dependency causes reconciliation to fail closed.
            (fdir / "decapod.rb").write_text(updated.replace(f"  {sync.DECAPOD_MEMORIA_DEP}\n", ""))
            rel2, files2 = _make_release("decapod", "0.202.0")
            with self.assertRaisesRegex(ValueError, "must declare"):
                sync.sync(
                    "decapod",
                    formula_dir=fdir,
                    fetch_releases=lambda _: [rel2],
                    download_release=_write_files({"v0.202.0": files2}),
                )


if __name__ == "__main__":
    unittest.main()
