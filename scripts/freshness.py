"""Inspect tap formula freshness, asset completeness, and scheduled sync cadence.

Read-only tool designed for both local inspection and GitHub Actions monitoring.
Distinguishes unavailable upstream release assets from missed triggers or failed syncs.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import sync as sync_mod  # noqa: E402

SCHEMA_VERSION = "homebrew-tap.freshness.v1"
DEFAULT_TAP_REPO = "DecapodLabs/homebrew-tap"
DEFAULT_SYNC_WORKFLOW = "sync.yml"
DEFAULT_LAG_TARGET_MINUTES = 60
DEFAULT_MAX_SCHEDULE_GAP_MINUTES = 90

TRACKED_FORMULAE = (
    {"app": "decapod", "repo": "DecapodLabs/decapod", "auto_sync": True},
    {"app": "memoria", "repo": "DecapodLabs/memoria", "auto_sync": True},
    {"app": "darkmatter", "repo": "DecapodLabs/darkmatter-releases", "auto_sync": False},
)


def parse_iso8601(value):
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_iso8601(dt):
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def required_assets_for(app, tag):
    if app in sync_mod.APPS:
        return sync_mod.required_assets(app, tag)
    if app == "darkmatter":
        ver = tag.removeprefix("v")
        return (f"darkmatter_{ver}_darwin_arm64.tar.gz", "SHA256SUMS", "release-manifest.json")
    raise ValueError(f"Unknown formula: {app}")


def missing_assets_for(app, release):
    if app in sync_mod.APPS:
        return sync_mod.missing_release_assets(app, release)
    tag = release.get("tag_name", "")
    if not tag.startswith("v") or not sync_mod.SEMVER_RE.fullmatch(tag[1:]):
        return [f"invalid-tag:{tag}"]
    assets = {a.get("name"): a.get("digest") for a in release.get("assets", [])}
    missing = []
    for name in required_assets_for(app, tag):
        digest = assets.get(name)
        if not isinstance(digest, str) or not sync_mod.SHA256_DIGEST_RE.fullmatch(digest):
            missing.append(name)
    return missing


def select_formula_releases(app, releases):
    if app in sync_mod.APPS:
        return sync_mod.select_releases(app, releases)
    stable = []
    prereleases = []
    for release in releases:
        if release.get("draft", False):
            continue
        tag = release.get("tag_name", "")
        if sync_mod.is_stable_release(release):
            stable.append(release)
        elif release.get("prerelease", False) or tag.startswith("v"):
            prereleases.append(tag)
    stable.sort(key=lambda r: sync_mod.version(r["tag_name"][1:]), reverse=True)
    newest_stable = stable[0] if stable else None
    newest_complete = next((r for r in stable if not missing_assets_for(app, r)), None)
    return newest_stable, newest_complete, prereleases


def evaluate_schedule(sync_runs, now, max_gap_minutes=DEFAULT_MAX_SCHEDULE_GAP_MINUTES):
    parsed_all = []
    for run in sync_runs:
        created = parse_iso8601(run.get("created_at"))
        if created is None:
            continue
        parsed_all.append((created, run))
    parsed_all.sort(key=lambda item: item[0], reverse=True)

    scheduled = [item for item in parsed_all if item[1].get("event") == "schedule"]
    last_any = parsed_all[0] if parsed_all else None
    last_sched = scheduled[0] if scheduled else None

    since_last_min = None
    if last_sched is not None:
        since_last_min = round(max(0.0, (now - last_sched[0]).total_seconds()) / 60.0, 2)

    recent_gaps = []
    for i in range(len(scheduled) - 1):
        gap_min = round((scheduled[i][0] - scheduled[i + 1][0]).total_seconds() / 60.0, 2)
        recent_gaps.append(gap_min)
    max_recent_gap = max(recent_gaps) if recent_gaps else None

    if last_sched is None:
        status = "no_scheduled_runs"
        reason = "No schedule-triggered Sync stable formulae runs found in recent workflow history."
    elif since_last_min > max_gap_minutes:
        status = "missed_schedule"
        reason = (
            f"Last scheduled sync ran {since_last_min:.1f} min ago "
            f"(exceeds {max_gap_minutes} min cadence threshold)."
        )
    else:
        status = "healthy"
        reason = (
            f"Last scheduled sync ran {since_last_min:.1f} min ago "
            f"(within {max_gap_minutes} min cadence threshold)."
        )
        if max_recent_gap is not None and max_recent_gap > max_gap_minutes:
            reason += f" Note: historical max gap in recent window was {max_recent_gap:.1f} min."

    return {
        "status": status,
        "reason": reason,
        "max_gap_minutes": max_gap_minutes,
        "recent_scheduled_count": len(scheduled),
        "since_last_scheduled_minutes": since_last_min,
        "max_recent_gap_minutes": max_recent_gap,
        "last_scheduled_run_at": format_iso8601(last_sched[0]) if last_sched else None,
        "last_scheduled_run_id": last_sched[1].get("id") if last_sched else None,
        "last_scheduled_run_url": last_sched[1].get("html_url") if last_sched else None,
        "last_any_run_at": format_iso8601(last_any[0]) if last_any else None,
        "last_any_run_event": last_any[1].get("event") if last_any else None,
        "last_any_run_url": last_any[1].get("html_url") if last_any else None,
    }


def _find_matching_sync_run(sync_runs, published_at, commit_at):
    if published_at is None or commit_at is None:
        return None
    candidates = []
    for run in sync_runs:
        created = parse_iso8601(run.get("created_at"))
        updated = parse_iso8601(run.get("updated_at")) or created
        if created is None:
            continue
        # Match a sync run whose execution window brackets the formula commit.
        if created <= commit_at and (updated is None or updated >= commit_at):
            candidates.append((abs((commit_at - created).total_seconds()), run))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    run = candidates[0][1]
    return {
        "id": run.get("id"),
        "event": run.get("event"),
        "created_at": run.get("created_at"),
        "conclusion": run.get("conclusion"),
        "url": run.get("html_url"),
    }


def evaluate_formula(
    spec,
    formula_ver,
    releases,
    sync_runs,
    now,
    lag_target_minutes=DEFAULT_LAG_TARGET_MINUTES,
    formula_commit=None,
):
    app = spec["app"]
    repo = spec["repo"]
    auto_sync = spec["auto_sync"]
    newest_stable, newest_complete, prereleases = select_formula_releases(app, releases)

    current_tuple = sync_mod.version(formula_ver)
    newest_tag = newest_stable["tag_name"] if newest_stable else None
    newest_ver = newest_tag[1:] if newest_tag else None
    complete_ver = newest_complete["tag_name"][1:] if newest_complete else None
    published_at = parse_iso8601(newest_stable.get("published_at")) if newest_stable else None
    missing = missing_assets_for(app, newest_stable) if newest_stable else []
    elapsed_min = None
    if published_at is not None:
        elapsed_min = round(max(0.0, (now - published_at).total_seconds()) / 60.0, 2)

    last_propagation = None
    if newest_stable is None:
        status = "no_upstream_stable_release"
        reason = f"No stable release found on {repo}."
    else:
        newest_tuple = sync_mod.version(newest_ver)
        if current_tuple == newest_tuple:
            status = "up_to_date"
            reason = f"Formula {formula_ver} matches latest stable release {newest_tag}."
            if formula_commit and published_at is not None:
                commit_at = parse_iso8601(formula_commit.get("committed_at"))
                prop_min = None
                if commit_at is not None:
                    prop_min = round((commit_at - published_at).total_seconds() / 60.0, 2)
                last_propagation = {
                    "release_published_at": format_iso8601(published_at),
                    "commit_sha": formula_commit.get("sha"),
                    "committed_at": format_iso8601(commit_at),
                    "elapsed_minutes": prop_min,
                    "sync_run": _find_matching_sync_run(sync_runs, published_at, commit_at),
                }
        elif current_tuple > newest_tuple:
            status = "formula_ahead_of_upstream"
            reason = (
                f"Formula {formula_ver} is ahead of latest upstream stable {newest_ver}; "
                "downgrade protection holds formula steady."
            )
        elif missing:
            status = "assets_unavailable"
            reason = (
                f"Upstream {newest_tag} is ahead of Formula {formula_ver}, but required release "
                f"assets/digests are unavailable: {', '.join(missing)}. Not a missed trigger."
            )
        elif not auto_sync:
            status = "manual_release_behind"
            reason = (
                f"Upstream {newest_tag} has complete assets and is ahead of manually published "
                f"Formula {formula_ver}."
            )
        elif elapsed_min is not None and elapsed_min <= lag_target_minutes:
            status = "pending_within_target"
            reason = (
                f"Upstream {newest_tag} is complete and {elapsed_min:.1f} min old "
                f"(within {lag_target_minutes} min publication lag target)."
            )
        else:
            # Complete stable release has exceeded the publication lag target.
            # Distinguish whether a sync run attempted after published_at vs no trigger ran.
            runs_after_publish = []
            for run in sync_runs:
                created = parse_iso8601(run.get("created_at"))
                if created is not None and published_at is not None and created >= published_at:
                    runs_after_publish.append(run)
            if runs_after_publish:
                status = "lag_exceeded_sync_failed"
                latest_attempt = runs_after_publish[0]
                reason = (
                    f"Complete release {newest_tag} has lagged {elapsed_min:.1f} min "
                    f"(target {lag_target_minutes} min) despite sync run "
                    f"{latest_attempt.get('id')} ({latest_attempt.get('event')}, "
                    f"conclusion={latest_attempt.get('conclusion')})."
                )
            else:
                status = "lag_exceeded_missed_trigger"
                reason = (
                    f"Complete release {newest_tag} has lagged {elapsed_min:.1f} min "
                    f"(target {lag_target_minutes} min) with zero sync runs triggered since publication."
                )

    return {
        "app": app,
        "repo": repo,
        "auto_sync": auto_sync,
        "formula_version": formula_ver,
        "latest_stable_version": newest_ver,
        "latest_complete_version": complete_ver,
        "latest_stable_published_at": format_iso8601(published_at),
        "elapsed_since_published_minutes": elapsed_min,
        "lag_target_minutes": lag_target_minutes if auto_sync else None,
        "missing_assets": missing,
        "ignored_prereleases": prereleases,
        "status": status,
        "reason": reason,
        "last_propagation": last_propagation,
    }


def evaluate_tap(
    formula_versions,
    releases_by_app,
    sync_runs,
    now,
    lag_target_minutes=DEFAULT_LAG_TARGET_MINUTES,
    max_schedule_gap_minutes=DEFAULT_MAX_SCHEDULE_GAP_MINUTES,
    formula_commits=None,
    specs=TRACKED_FORMULAE,
):
    formula_commits = formula_commits or {}
    schedule = evaluate_schedule(sync_runs, now, max_gap_minutes=max_schedule_gap_minutes)
    formulae = []
    for spec in specs:
        app = spec["app"]
        if app not in formula_versions:
            continue
        formulae.append(
            evaluate_formula(
                spec=spec,
                formula_ver=formula_versions[app],
                releases=releases_by_app.get(app, []),
                sync_runs=sync_runs,
                now=now,
                lag_target_minutes=lag_target_minutes,
                formula_commit=formula_commits.get(app),
            )
        )

    lag_breaches = [
        f["app"]
        for f in formulae
        if f["auto_sync"]
        and f["status"] in ("lag_exceeded_missed_trigger", "lag_exceeded_sync_failed", "formula_ahead_of_upstream")
    ]
    incomplete_breaches = [
        f["app"]
        for f in formulae
        if f["auto_sync"]
        and f["status"] == "assets_unavailable"
        and (f["elapsed_since_published_minutes"] or 0) > lag_target_minutes
    ]
    schedule_breached = schedule["status"] != "healthy"

    if lag_breaches or schedule_breached:
        overall = "breached"
    elif incomplete_breaches or any(f["status"] in ("assets_unavailable", "manual_release_behind") for f in formulae):
        overall = "degraded"
    else:
        overall = "ok"

    return {
        "schema_version": SCHEMA_VERSION,
        "checked_at": format_iso8601(now),
        "lag_target_minutes": lag_target_minutes,
        "max_schedule_gap_minutes": max_schedule_gap_minutes,
        "overall_status": overall,
        "lag_breaches": lag_breaches,
        "incomplete_asset_breaches": incomplete_breaches,
        "schedule_breached": schedule_breached,
        "schedule": schedule,
        "formulae": formulae,
    }


def format_markdown_summary(report):
    lines = [
        "## Homebrew Tap Freshness & Schedule Report",
        "",
        f"- **Checked at:** `{report['checked_at']}`",
        f"- **Overall status:** `{report['overall_status']}`",
        f"- **Publication lag target:** `{report['lag_target_minutes']} min` | "
        f"**Schedule cadence threshold:** `{report['max_schedule_gap_minutes']} min`",
        "",
        "### Sync Schedule Cadence",
        "",
    ]
    sched = report["schedule"]
    lines.append(f"- **Status:** `{sched['status']}` — {sched['reason']}")
    if sched["last_scheduled_run_at"]:
        lines.append(
            f"- **Last scheduled run:** `{sched['last_scheduled_run_at']}` "
            f"({sched['since_last_scheduled_minutes']} min ago; "
            f"max recent gap: `{sched['max_recent_gap_minutes']}` min across "
            f"{sched['recent_scheduled_count']} scheduled runs)"
        )
    if sched["last_any_run_at"]:
        lines.append(
            f"- **Latest sync run (any trigger):** `{sched['last_any_run_at']}` "
            f"via `{sched['last_any_run_event']}`"
        )

    lines.extend([
        "",
        "### Formula Freshness",
        "",
        "| Formula | Mode | Formula Ver | Upstream Stable | Published | Status | Detail |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for item in report["formulae"]:
        mode = "auto-sync" if item["auto_sync"] else "manual"
        pub = item["latest_stable_published_at"] or "—"
        detail = item["reason"].replace("|", "\\|")
        lines.append(
            f"| `{item['app']}` | {mode} | `{item['formula_version']}` | "
            f"`{item['latest_stable_version'] or '—'}` | `{pub}` | `{item['status']}` | {detail} |"
        )

    prop_lines = []
    for item in report["formulae"]:
        prop = item.get("last_propagation")
        if prop and prop.get("commit_sha"):
            run = prop.get("sync_run") or {}
            trigger = run.get("event") or ("manual" if not item["auto_sync"] else "unknown")
            prop_lines.append(
                f"- **`{item['app']}` {item['formula_version']}**: published `{prop['release_published_at']}`, "
                f"committed `{prop['commit_sha'][:7]}` at `{prop['committed_at']}` "
                f"(elapsed `{prop['elapsed_minutes']}` min, trigger `{trigger}`)"
            )
    if prop_lines:
        lines.extend(["", "### Latest Recorded Propagation", ""] + prop_lines)

    lines.append("")
    return "\n".join(lines)


def _gh_json(endpoint):
    out = subprocess.check_output(["gh", "api", endpoint])
    return json.loads(out)


def _git_formula_version_commit(app, formula_dir=Path("Formula")):
    path = Path(formula_dir) / f"{app}.rb"
    try:
        out = subprocess.check_output(
            ["git", "log", "-1", "--format=%H %cI", "-G", '^  version "', "--", str(path)],
            stderr=subprocess.DEVNULL,
        ).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    if not out:
        return None
    parts = out.split(None, 1)
    if len(parts) != 2:
        return None
    return {"sha": parts[0], "committed_at": parts[1]}


def collect_live_report(
    formula_dir=Path("Formula"),
    tap_repo=DEFAULT_TAP_REPO,
    sync_workflow=DEFAULT_SYNC_WORKFLOW,
    lag_target_minutes=DEFAULT_LAG_TARGET_MINUTES,
    max_schedule_gap_minutes=DEFAULT_MAX_SCHEDULE_GAP_MINUTES,
):
    formula_versions = {}
    releases_by_app = {}
    formula_commits = {}
    for spec in TRACKED_FORMULAE:
        app = spec["app"]
        path = Path(formula_dir) / f"{app}.rb"
        if not path.exists():
            continue
        formula_versions[app] = sync_mod.formula_version(app, formula_dir=formula_dir)
        releases_by_app[app] = _gh_json(f"repos/{spec['repo']}/releases?per_page=10")
        commit = _git_formula_version_commit(app, formula_dir=formula_dir)
        if commit:
            formula_commits[app] = commit

    runs_payload = _gh_json(
        f"repos/{tap_repo}/actions/workflows/{sync_workflow}/runs?per_page=30"
    )
    sync_runs = runs_payload.get("workflow_runs", [])
    now = datetime.now(timezone.utc)
    return evaluate_tap(
        formula_versions=formula_versions,
        releases_by_app=releases_by_app,
        sync_runs=sync_runs,
        now=now,
        lag_target_minutes=lag_target_minutes,
        max_schedule_gap_minutes=max_schedule_gap_minutes,
        formula_commits=formula_commits,
    )


def _emit_github_annotations(report):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if report["schedule_breached"]:
        print(f"::warning title=Sync schedule delayed::{report['schedule']['reason']}")
    for item in report["formulae"]:
        if item["status"] in ("lag_exceeded_missed_trigger", "lag_exceeded_sync_failed", "formula_ahead_of_upstream"):
            print(f"::error title=Formula lag breach ({item['app']})::{item['reason']}")
        elif item["status"] == "assets_unavailable":
            print(f"::warning title=Upstream assets unavailable ({item['app']})::{item['reason']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formula-dir", default="Formula")
    parser.add_argument("--tap-repo", default=DEFAULT_TAP_REPO)
    parser.add_argument("--sync-workflow", default=DEFAULT_SYNC_WORKFLOW)
    parser.add_argument("--lag-target-minutes", type=int, default=DEFAULT_LAG_TARGET_MINUTES)
    parser.add_argument("--max-schedule-gap-minutes", type=int, default=DEFAULT_MAX_SCHEDULE_GAP_MINUTES)
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON report to stdout")
    parser.add_argument("--json-out", help="Write JSON report to path")
    parser.add_argument("--summary-file", help="Append Markdown summary to path (e.g. $GITHUB_STEP_SUMMARY)")
    parser.add_argument("--fail-on-lag", action="store_true", help="Exit 2 if an auto-synced formula breached lag target")
    parser.add_argument("--fail-on-missed-schedule", action="store_true", help="Exit 3 if scheduled sync cadence breached threshold")
    parser.add_argument("--fail-on-incomplete-assets", action="store_true", help="Exit 4 if upstream assets are unavailable past lag target")
    args = parser.parse_args(argv)

    report = collect_live_report(
        formula_dir=Path(args.formula_dir),
        tap_repo=args.tap_repo,
        sync_workflow=args.sync_workflow,
        lag_target_minutes=args.lag_target_minutes,
        max_schedule_gap_minutes=args.max_schedule_gap_minutes,
    )
    summary = format_markdown_summary(report)

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n")
    if args.summary_file:
        with open(args.summary_file, "a", encoding="utf-8") as fh:
            fh.write(summary)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(summary)

    _emit_github_annotations(report)

    if args.fail_on_lag and report["lag_breaches"]:
        return 2
    if args.fail_on_missed_schedule and report["schedule_breached"]:
        return 3
    if args.fail_on_incomplete_assets and report["incomplete_asset_breaches"]:
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
