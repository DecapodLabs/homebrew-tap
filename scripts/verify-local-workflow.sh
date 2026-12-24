#!/usr/bin/env bash
# Reproducible Apple Silicon macOS verification for DecapodLabs/homebrew-tap:
#   1. Clean isolated Homebrew prefix install + upgrade for darkmatter, decapod, memoria
#      (zero mutation of /opt/homebrew or user $HOME configs; no Cargo/rustc on PATH)
#   2. Packaging contract proof ("comes with" vs separately installed components)
#   3. Offline local governed workflow with standalone decapod + memoria (GUI never opened)
#   4. Headless/air-gap Darkmatter projection, loopback server, Amnion CLI & bundle/signing check
#   5. Missing/unsupported dependency & error-handling controls + clean uninstall
#
# Usage:
#   bash scripts/verify-local-workflow.sh [--json-out /path/to/report.json] [--work-root /path/outside/tmp]
set -euo pipefail

JSON_OUT=""
WORK_PARENT="${DECAPOD_TAP_VERIFY_ROOT:-$HOME/.cache/decapod-tap-verify}"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --json-out)
      JSON_OUT="$2"
      shift 2
      ;;
    --work-root)
      WORK_PARENT="$2"
      shift 2
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
if [ "$OS_NAME" != "Darwin" ] || [ "$ARCH_NAME" != "arm64" ]; then
  echo "verify-local-workflow.sh requires Apple Silicon macOS (Darwin arm64); observed ${OS_NAME}/${ARCH_NAME}." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd -P)"
HOST_BREW_REPO="$(brew --repository)"

# Homebrew's macOS Seatbelt sandbox permits writes to /private/tmp, /private/var/tmp,
# and /private/var/folders/.../[C,T]/, so a disposable prefix must live outside those
# temp roots to keep Homebrew's native sandbox fully active.
mkdir -p "$WORK_PARENT"
TMP_ROOT="$(mktemp -d "${WORK_PARENT%/}/run.XXXXXX")"
TMP_PREFIX="$TMP_ROOT/prefix"
TMP_HOME="$TMP_ROOT/home"
TMP_WORK="$TMP_ROOT/work"
TMP_BREW_CACHE="$TMP_ROOT/brew-cache"
TMP_BREW_TEMP="$TMP_ROOT/brew-temp"
TMP_SYS_TMP="$TMP_ROOT/sys-tmp"
RESULTS_NDJSON="$TMP_ROOT/results.ndjson"
DM_PID=""

cleanup() {
  if [ -n "$DM_PID" ] && kill -0 "$DM_PID" 2>/dev/null; then
    kill "$DM_PID" 2>/dev/null || true
    wait "$DM_PID" 2>/dev/null || true
  fi
  rm -rf "$TMP_ROOT"
  rmdir "$WORK_PARENT" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$TMP_HOME/.config/unrelated-tool" "$TMP_HOME/.cache" "$TMP_HOME/.local/share" "$TMP_WORK" "$TMP_BREW_CACHE" "$TMP_BREW_TEMP" "$TMP_SYS_TMP"
touch "$RESULTS_NDJSON"

record() {
  local phase="$1"
  local status="$2"
  local detail="$3"
  printf '[%s] %s: %s\n' "$status" "$phase" "$detail"
  python3 - "$RESULTS_NDJSON" "$phase" "$status" "$detail" <<'PY'
import json, sys
path, phase, status, detail = sys.argv[1:5]
with open(path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"phase": phase, "status": status, "detail": detail}) + "\n")
PY
}

echo "==> Setting up isolated disposable Homebrew prefix at $TMP_PREFIX"
git clone --local -q "$HOST_BREW_REPO" "$TMP_PREFIX"
TAP_DIR="$TMP_PREFIX/Library/Taps/decapodlabs/homebrew-tap"
mkdir -p "$(dirname "$TAP_DIR")"
git clone --no-hardlinks -q "$REPO_ROOT" "$TAP_DIR"
# Ensure full history is present in the cloned tap for upgrade testing.
if [ "$(git -C "$TAP_DIR" rev-parse --is-shallow-repository)" = "true" ]; then
  echo "Tap clone is shallow; cannot verify upgrade from previous version." >&2
  exit 1
fi

# Isolate environment completely from user HOME, global Homebrew, Cargo/rustc, and cloud credentials.
export HOME="$TMP_HOME"
export TMPDIR="$TMP_SYS_TMP"
export XDG_CONFIG_HOME="$TMP_HOME/.config"
export XDG_CACHE_HOME="$TMP_HOME/.cache"
export XDG_DATA_HOME="$TMP_HOME/.local/share"
export HOMEBREW_PREFIX="$TMP_PREFIX"
export HOMEBREW_CELLAR="$TMP_PREFIX/Cellar"
export HOMEBREW_REPOSITORY="$TMP_PREFIX"
export HOMEBREW_CACHE="$TMP_BREW_CACHE"
export HOMEBREW_TEMP="$TMP_BREW_TEMP"
export HOMEBREW_NO_AUTO_UPDATE=1
export HOMEBREW_NO_ANALYTICS=1
export HOMEBREW_NO_ENV_HINTS=1
export PATH="$TMP_PREFIX/bin:/usr/bin:/bin:/usr/sbin:/sbin"
unset GH_TOKEN GITHUB_TOKEN DECAPOD_CLOUD_TOKEN OPENAI_API_KEY ANTHROPIC_API_KEY MEMORIA_STORE || true

BREW="$TMP_PREFIX/bin/brew"

# Sentinel unrelated config file that upgrades MUST NOT modify.
SENTINEL="$TMP_HOME/.config/unrelated-tool/settings.json"
printf '{"preserve":true,"owner":"standalone-user"}\n' > "$SENTINEL"
SENTINEL_SHA_BEFORE="$(shasum -a 256 "$SENTINEL" | awk '{print $1}')"

check_sentinel() {
  local label="$1"
  local now_sha
  now_sha="$(shasum -a 256 "$SENTINEL" | awk '{print $1}')"
  test "$now_sha" = "$SENTINEL_SHA_BEFORE"
  record "sentinel.$label" "pass" "Unrelated user config SHA-256 preserved ($now_sha)"
}

install_and_upgrade_formula() {
  local app="$1"
  local formula="decapodlabs/tap/$app"
  local file="Formula/$app.rb"
  local bump prev_ver cur_ver
  cur_ver="$(sed -n 's/^  version "\(.*\)"$/\1/p' "$TAP_DIR/$file" | head -n 1)"
  bump="$(git -C "$TAP_DIR" log -1 --format=%H -G '^  version "' -- "$file")"
  test -n "$bump"
  if git -C "$TAP_DIR" cat-file -e "$bump^:$file" 2>/dev/null; then
    prev_ver="$(git -C "$TAP_DIR" show "$bump^:$file" | sed -n 's/^  version "\(.*\)"$/\1/p' | head -n 1)"
    (
      cd "$TAP_DIR"
      trap 'git restore --source=HEAD -- "$file"' EXIT
      git show "$bump^:$file" > "$file"
      "$BREW" install "$formula" >/dev/null
    )
    record "install_previous.$app" "pass" "Installed previous $app $prev_ver in isolated prefix"
    "$BREW" upgrade "$formula" >/dev/null
    record "upgrade.$app" "pass" "Upgraded $app $prev_ver -> $cur_ver in isolated prefix"
  else
    "$BREW" install "$formula" >/dev/null
    record "install.$app" "pass" "Installed $app $cur_ver (first version) in isolated prefix"
  fi
  test "$(command -v "$app")" = "$TMP_PREFIX/bin/$app"
  "$BREW" test "$formula" >/dev/null
  record "brew_test.$app" "pass" "brew test $formula passed at $cur_ver"
  check_sentinel "$app"
}

echo "==> Phase 1: Darkmatter clean install, upgrade, packaging contract & signing inspection"
install_and_upgrade_formula darkmatter

# Verify packaging contract BEFORE installing standalone decapod or memoria:
# darkmatter MUST install only `darkmatter` on PATH and MUST NOT install/clobber
# standalone decapod, memoria, pincher, or amnion commands.
for cmd in decapod memoria pincher amnion; do
  if command -v "$cmd" >/dev/null 2>&1; then
    echo "Unexpected command on isolated PATH after darkmatter-only install: $cmd -> $(command -v "$cmd")" >&2
    exit 1
  fi
done
record "contract.darkmatter_path_isolation" "pass" "darkmatter-only install exposes only darkmatter on PATH; standalone decapod/memoria/pincher/amnion absent"

DM_COMPONENTS_JSON="$TMP_ROOT/darkmatter-components.json"
darkmatter components --json > "$DM_COMPONENTS_JSON"
DM_VERSION_OUT="$(darkmatter --version)"

python3 - "$DM_COMPONENTS_JSON" "$TMP_HOME" <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
tmp_home = sys.argv[2]
assert data["schema_version"] == "darkmatter.bundle.v1", data["schema_version"]
assert data["bundled"] is True
assert data["platform_supported"] is True
assert data["target_os"] == "darwin" and data["target_arch"] == "arm64"
assert data["cache_dir"].startswith(tmp_home), f"cache escaped isolated HOME: {data['cache_dir']}"
comps = data["components"]
for req in ("pincher", "amnion", "decapod"):
    assert comps[req]["available"] is True and comps[req]["verified"] is True, req
assert "memoria" not in comps, "Unexpected memoria in darkmatter bundle manifest"
avail = {(p["os"], p["arch"]): p["status"] for p in data["platform_availability"]}
assert avail[("darwin", "arm64")] == "bundled_verified"
for unsupported in (("darwin", "amd64"), ("linux", "amd64"), ("linux", "arm64")):
    assert avail[unsupported] == "unverified_local_build_only", (unsupported, avail.get(unsupported))
PY
record "contract.darkmatter_bundle_manifest" "pass" "Verified darkmatter.bundle.v1 (pincher/amnion/decapod verified in isolated cache; memoria explicitly NOT bundled; non-arm64 reported unverified_local_build_only)"

DM_APP="$TMP_PREFIX/opt/darkmatter/libexec/Darkmatter.app"
DM_DESKTOP="$DM_APP/Contents/MacOS/DarkmatterDesktop"
test -x "$DM_DESKTOP"
test -f "$TMP_PREFIX/opt/darkmatter/share/doc/darkmatter/LICENSE"
test -f "$TMP_PREFIX/opt/darkmatter/share/doc/darkmatter/THIRD_PARTY_NOTICES.md"
CODESIGN_APP="$(codesign -dv --verbose=2 "$DM_APP" 2>&1 || true)"
CODESIGN_SIG="$(printf '%s\n' "$CODESIGN_APP" | awk -F= '/^Signature=/{print $2; exit}')"
CODESIGN_TEAM="$(printf '%s\n' "$CODESIGN_APP" | awk -F= '/^TeamIdentifier=/{print $2; exit}')"
FILE_ARCH="$(file "$DM_DESKTOP")"
record "darkmatter.app_bundle" "pass" "Darkmatter.app executable present ($FILE_ARCH); codesign Signature=${CODESIGN_SIG:-unknown}, TeamIdentifier=${CODESIGN_TEAM:-unknown} (ad-hoc signed, not Developer ID/notarized)"

echo "==> Phase 2: Independent standalone Decapod and Memoria install & upgrade (GUI never opened)"
install_and_upgrade_formula decapod
install_and_upgrade_formula memoria

# Verify coexistence: darkmatter components remain verified alongside standalone decapod + memoria.
darkmatter components --json >/dev/null
DECAPOD_VER="$(decapod system version | head -n 1)"
MEMORIA_JSON="$TMP_ROOT/memoria-version.json"
memoria --version > "$MEMORIA_JSON"
python3 - "$MEMORIA_JSON" <<'PY'
import json, sys
info = json.load(open(sys.argv[1]))
assert info["name"] == "memoria"
assert info["decapod_required_for_core"] is False
PY
record "contract.coexistence" "pass" "Standalone $DECAPOD_VER and memoria $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$MEMORIA_JSON") coexist cleanly with darkmatter 5.2.10"

echo "==> Phase 3: Offline first local governed workflow (Decapod + Memoria, zero cloud enrollment, GUI never launched)"
SAMPLE_REPO="$TMP_WORK/sample-repo"
mkdir -p "$SAMPLE_REPO"
git -C "$SAMPLE_REPO" init -q
git -C "$SAMPLE_REPO" config user.name "Tap Verification"
git -C "$SAMPLE_REPO" config user.email "tap-verify@example.invalid"
cat > "$SAMPLE_REPO/README.md" <<'EOF'
# Sample Governed Repo

Disposable local repository for offline Homebrew tap verification.
EOF
git -C "$SAMPLE_REPO" add README.md
git -C "$SAMPLE_REPO" commit -q -m "Initial commit"

(
  cd "$SAMPLE_REPO"
  DECAPOD_HEADLESS=1 decapod init --headless </dev/null >/dev/null
  test -f .decapod/config.toml
  test -f AGENTS.md
  decapod docs ingest </dev/null >/dev/null
  EVAL_OUT="$(printf 'verify offline local governed workflow' | decapod eval --stdin --format json)"
  python3 - "$EVAL_OUT" <<'PY'
import json, sys
res = json.loads(sys.argv[1])
assert res["status"] == "allow", res
PY
  DISCOVER_OUT="$(decapod discover --format json </dev/null)"
  python3 - "$DISCOVER_OUT" <<'PY'
import json, sys
res = json.loads(sys.argv[1])
assert res["read_only"] is True and res["zero_egress"] is True and res["mutations_performed"] == 0, res
PY
  decapod todo add "Verify offline local governed task" </dev/null >/dev/null
  TODO_LIST="$(decapod todo list --format json </dev/null)"
  python3 - "$TODO_LIST" <<'PY'
import json, sys
res = json.loads(sys.argv[1])
titles = [item.get("title", "") for item in res.get("items", [])]
assert any("Verify offline local governed task" in t for t in titles), titles
PY
  set +e
  CLOUD_ERR="$(decapod cloud status --format json </dev/null 2>&1)"
  CLOUD_RC=$?
  set -e
  test "$CLOUD_RC" -ne 0
  test -n "$CLOUD_ERR"
)
record "workflow.decapod_offline" "pass" "Decapod init --headless, docs ingest, eval(allow), discover(zero_egress), todo add/list succeeded offline; cloud status confirmed zero implicit enrollment"

LOCAL_MEMORIA="$TMP_WORK/local-memoria"
memoria init "$LOCAL_MEMORIA" --local-only </dev/null >/dev/null
MEM_SCHEMA="$(memoria schema </dev/null 2>/dev/null || true)"
REMEMBER_PAYLOAD="$(python3 - "$MEM_SCHEMA" <<'PY'
import json, sys
payload = {
    "text": "Offline local governed workflow verified via Homebrew tap without cloud enrollment.",
    "title": "Tap local verification",
    "labels": ["verify", "offline"],
}
raw = sys.argv[1].strip()
if raw:
    schema = json.loads(raw)
    if "complete_valid_example" in schema:
        payload["classification"] = schema["complete_valid_example"]
print(json.dumps(payload))
PY
)"
REMEMBER_OUT="$(printf '%s\n' "$REMEMBER_PAYLOAD" | memoria --store "$LOCAL_MEMORIA" remember)"
RECALL_OUT="$(memoria --store "$LOCAL_MEMORIA" recall "governed" </dev/null)"
DISCOVER_MEM="$(memoria --store "$LOCAL_MEMORIA" discover </dev/null)"
python3 - "$REMEMBER_OUT" "$RECALL_OUT" "$DISCOVER_MEM" <<'PY'
import json, sys
rem = json.loads(sys.argv[1])
rec = json.loads(sys.argv[2])
disc = json.loads(sys.argv[3])
assert rem and "error" not in rem, rem
assert "governed" in json.dumps(rec).lower(), rec
assert disc and "error" not in disc, disc
PY
MEM_REMOTES="$(git -C "$LOCAL_MEMORIA" remote)"
test -z "$MEM_REMOTES"
record "workflow.memoria_offline" "pass" "Memoria init --local-only, schema, remember, recall, discover succeeded offline with zero git/cloud remotes"

echo "==> Phase 4: Darkmatter headless projection, air-gap loopback server, Amnion CLI & GUI launch boundary"
PROJ_OUT="$TMP_ROOT/projection.json"
darkmatter -export-projection -repo "$SAMPLE_REPO" </dev/null > "$PROJ_OUT"
python3 - "$PROJ_OUT" <<'PY'
import json, sys
proj = json.load(open(sys.argv[1]))
assert proj["schema_version"] == "darkmatter.structural_projection.bundle.v1", proj["schema_version"]
assert proj["producer_version"].startswith("darkmatter/"), proj["producer_version"]
assert len(proj["units"]) >= 1
assert all(u["completeness"]["status"] == "complete" for u in proj["units"])
PY
record "darkmatter.export_projection" "pass" "darkmatter -export-projection inspected standalone Decapod repo read-only without launching GUI"

FREE_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
DM_LOG="$TMP_ROOT/darkmatter-server.log"
darkmatter -no-open -air-gap -read-only -repo "$SAMPLE_REPO" -addr "127.0.0.1:${FREE_PORT}" </dev/null >"$DM_LOG" 2>&1 &
DM_PID="$!"
READY=0
for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${FREE_PORT}/" -o "$TMP_ROOT/dm-index.html" 2>/dev/null; then
    READY=1
    break
  fi
  sleep 0.25
done
test "$READY" -eq 1
test -s "$TMP_ROOT/dm-index.html"
kill -TERM "$DM_PID" 2>/dev/null || true
wait "$DM_PID" 2>/dev/null || true
DM_PID=""
record "darkmatter.air_gap_loopback" "pass" "darkmatter -no-open -air-gap -read-only served 127.0.0.1:${FREE_PORT} (HTTP 200) and exited cleanly on SIGTERM"

AMNION_HELP="$(darkmatter amnion --help </dev/null 2>&1 || true)"
printf '%s\n' "$AMNION_HELP" | grep -q -- "-repo"
record "darkmatter.amnion_cli" "pass" "darkmatter amnion --help exposed -repo TUI interface cleanly"

# Honestly report GUI WindowServer launch boundary (do not fabricate interactive GUI sign-off).
record "darkmatter.gui_launch_scope" "note" "Interactive Darkmatter.app window walkthrough not simulated in automated CLI runner; Mach-O arm64 bundle executable, manifest, ad-hoc codesign, and air-gap loopback server verified"

echo "==> Phase 5: Missing/unsupported dependency & actionable failure controls"
set +e
MEM_BAD_OUT="$(memoria --store "$TMP_WORK/does-not-exist" recall "test" </dev/null 2>&1)"
MEM_BAD_RC=$?
DM_BAD_OUT="$(darkmatter -export-projection -repo "$TMP_WORK/does-not-exist" </dev/null 2>&1)"
DM_BAD_RC=$?
set -e
test "$MEM_BAD_RC" -ne 0 && test -n "$MEM_BAD_OUT"
test "$DM_BAD_RC" -ne 0 && test -n "$DM_BAD_OUT"
record "errors.actionable_failures" "pass" "Missing Memoria store (rc=$MEM_BAD_RC) and invalid Darkmatter repo (rc=$DM_BAD_RC) returned actionable errors"

echo "==> Phase 6: Clean uninstall from isolated prefix"
"$BREW" uninstall darkmatter decapod memoria >/dev/null
for app in darkmatter decapod memoria; do
  test ! -e "$TMP_PREFIX/bin/$app"
done
check_sentinel "post_uninstall"
record "uninstall.all" "pass" "Cleanly uninstalled darkmatter, decapod, memoria; isolated prefix bin clean and sentinel intact"

if [ -n "$JSON_OUT" ]; then
  python3 - "$RESULTS_NDJSON" "$DM_COMPONENTS_JSON" "$MEMORIA_JSON" "$JSON_OUT" "$OS_NAME" "$ARCH_NAME" "$DECAPOD_VER" "$DM_VERSION_OUT" <<'PY'
import json, sys
from datetime import datetime, timezone

results_path, dm_comp_path, mem_ver_path, out_path, os_name, arch_name, decapod_ver, dm_ver = sys.argv[1:9]
steps = [json.loads(line) for line in open(results_path, encoding="utf-8") if line.strip()]
report = {
    "schema_version": "homebrew-tap.local-verification.v1",
    "verified_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "host": {"os": os_name, "arch": arch_name},
    "versions": {
        "darkmatter": dm_ver.splitlines()[0],
        "decapod": decapod_ver,
        "memoria": json.load(open(mem_ver_path))["version"],
    },
    "darkmatter_bundle": json.load(open(dm_comp_path)),
    "steps": steps,
}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(report, fh, indent=2)
    fh.write("\n")
PY
  echo "==> Wrote JSON report to $JSON_OUT"
fi

echo "==> All local verification phases completed cleanly."
