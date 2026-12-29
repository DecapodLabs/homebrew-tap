<div align="center">

<img src="./assets/homebrew-tap-hero.png" alt="DecapodLabs Homebrew Tap — Official macOS & Linux Formulae for Decapod, Memoria, and Darkmatter" width="100%" />

<br />
<br />

[![Decapod Release](https://img.shields.io/github/v/release/DecapodLabs/decapod?style=for-the-badge&color=f05b37&labelColor=09090b&label=decapod)](https://github.com/DecapodLabs/decapod/releases/latest)
[![Memoria Release](https://img.shields.io/github/v/release/DecapodLabs/memoria?style=for-the-badge&color=2dd4bf&labelColor=09090b&label=memoria)](https://github.com/DecapodLabs/memoria/releases/latest)
[![Darkmatter Release](https://img.shields.io/github/v/release/DecapodLabs/darkmatter-releases?style=for-the-badge&color=38bdf8&labelColor=09090b&label=darkmatter)](https://github.com/DecapodLabs/darkmatter-releases/releases/latest)
[![Zero Telemetry](https://img.shields.io/badge/Telemetry-Zero-27272a?style=for-the-badge&labelColor=09090b)](#verification--security)
[![Web Observatory](https://img.shields.io/badge/Cloud-decapodlabs.ai%2Fdarkmatter-38bdf8?style=for-the-badge&labelColor=09090b)](https://decapodlabs.ai/darkmatter/)

<br />

**Official Homebrew tap for [DecapodLabs](https://decapodlabs.ai) — verified native binaries for `decapod`, `memoria`, and `darkmatter`.**

[Install](#-quick-install) &nbsp;·&nbsp;
[Formula Catalog](#-formula-catalog) &nbsp;·&nbsp;
[Release Cascade](#-release-cascade-graph) &nbsp;·&nbsp;
[After Install](#-after-install) &nbsp;·&nbsp;
[Upgrade &amp; Verify](#-upgrade--verify) &nbsp;·&nbsp;
[Security](#-verification--security) &nbsp;·&nbsp;
[Ecosystem](#-decapodlabs-ecosystem)

</div>

---

## ⚡ Quick Install

Install the native command you need on Apple Silicon, Intel macOS, or ARM64/x86-64 Linux. No Rust toolchain is required.

```sh
brew install DecapodLabs/tap/decapod
decapod system version
memoria --version
brew test DecapodLabs/tap/decapod

# Or install standalone Memoria independently:
brew install DecapodLabs/tap/memoria
memoria --version
```

Installing `DecapodLabs/tap/decapod` automatically installs `DecapodLabs/tap/memoria` as a tap dependency (with zero link conflicts), so every Homebrew Decapod installation comes with the latest tapped Memoria CLI. Run `brew update` and `brew upgrade decapod` to upgrade, or `brew uninstall decapod` to remove the command. Use `memoria` for the same operations on Memoria.

The tap reconciles the latest stable GitHub releases every 15 minutes (targeting <60-minute unattended propagation) and also accepts verified `release-published` dispatches; an independent read-only freshness monitor (`Monitor tap freshness`) checks schedule cadence and distinguishes unavailable upstream assets from missed triggers. Each formula advances only when all four downloads match GitHub asset digests and the project's published checksums. Writer updates are serialized separately from the four-platform read-only verification matrix so queued macOS runners do not block the next verified formula update. Replaced assets at the same version require investigation.

Install and launch Darkmatter on macOS Apple Silicon in one command:

```bash
brew install decapodlabs/tap/darkmatter && darkmatter
```

Or add the tap first:

```bash
brew tap decapodlabs/tap
brew install decapod
brew install memoria
brew install darkmatter
```

> **Self-contained Darkmatter bundle:** Installing `darkmatter` automatically includes verified, version-pinned **Pincher**, **Amnion**, and **Decapod** runtimes inside the distribution (`darkmatter components --json`). No separate runtime/toolchain installation, `PATH` setup, or Cloud account is required. Installing the `darkmatter` formula adds only `darkmatter` (plus `Darkmatter.app` and `THIRD_PARTY_NOTICES.md`); it never installs or overwrites standalone `decapod`, `memoria`, `pincher`, or `amnion` commands on your `PATH`. **Memoria** is distributed separately (`brew install decapodlabs/tap/memoria`) and is not bundled inside `darkmatter`.

---

## 📦 Formula Catalog

| Formula | Version | Platforms | Description | Source |
| :--- | :--- | :--- | :--- | :--- |
| [**`decapod`**](./Formula/decapod.rb) | `0.206.0` *(stable)* | macOS (`arm64`, `x86_64`), Linux (`arm64`, `x86_64`) | Local-first governance kernel for coding agents (automatically installs `decapodlabs/tap/memoria`) — Intent, Custody, Trajectory, and Proof | [`DecapodLabs/decapod`](https://github.com/DecapodLabs/decapod/releases) |
| [**`memoria`**](./Formula/memoria.rb) | `0.5.5` *(stable)* | macOS (`arm64`, `x86_64`), Linux (`arm64`, `x86_64`) | Git-native, agent-operated personal knowledge graph | [`DecapodLabs/memoria`](https://github.com/DecapodLabs/memoria/releases) |
| [**`darkmatter`**](./Formula/darkmatter.rb) | `5.3.0` *(stable)* | macOS 14+ Apple Silicon (`arm64`) | Spatial Computational Intelligence Workspace bundling verified `pincher`, `amnion`, and `decapod` runtimes | [`DecapodLabs/darkmatter-releases`](https://github.com/DecapodLabs/darkmatter-releases/releases) |

### Platform Availability & Signing

| Formula / Target | Status | Notes |
| :--- | :--- | :--- |
| **`decapod` & `memoria`** — macOS (`arm64`, `x86_64`) & Linux (`arm64`, `x86_64`) | **Published & verified** | Prebuilt release binaries checked against GitHub release asset digests and published `SHA256SUMS` / `.sha256` manifests. |
| **`darkmatter`** — macOS 14 (Sonoma)+ Apple Silicon (`darwin/arm64`) | **Published & verified** | Official baseline release (`darkmatter` + `Darkmatter.app` + `THIRD_PARTY_NOTICES.md`). Currently **ad-hoc signed** (not yet Developer ID signed or Apple notarized). |
| **`darkmatter`** — macOS Intel (`darwin/amd64`) | **Not yet published** | `Formula/darkmatter.rb` requires `arch: :arm64` and `macos: :sonoma`. Blocked on dedicated Intel macOS CI/release qualification; no placeholder checksums or architecture substitution. |
| **`darkmatter`** — Linux (`linux/amd64`, `linux/arm64`) | **Not yet published** | `Formula/darkmatter.rb` requires macOS Apple Silicon. Blocked on dedicated Linux CI/release qualification; no placeholder checksums. |

> Check the [**Decapod**](https://github.com/DecapodLabs/decapod/releases), [**Memoria**](https://github.com/DecapodLabs/memoria/releases), and [**Darkmatter**](https://github.com/DecapodLabs/darkmatter-releases/releases) release pages for release archives, checksums, and manifests.

---

## 🌳 Release Cascade Graph

[`release-graph.json`](./release-graph.json) defines the canonical public DecapodLabs dependency DAG evaluated by [`scripts/cascade.py`](./scripts/cascade.py) and `.github/workflows/cascade.yml`:

```text
Tier 0:  dactyl ──────────────────────┐
         amnion ──────────────────────┼───────────────────────┐
Tier 1:  memoria (pins dactyl-db) ◄───┴─┬───────────────┬─────┼────────┐
Tier 2:  decapod (diamond: memoria embeds == dactyl) ◄──┼─┬───┼────────┤
Tier 3:  pincher (pins decapod) ◄───────────────────────┴─┼───┤        │
Tier 4:  darkmatter (diamonds: pincher==decapod, decapod==memoria) ◄───┼─┐
Tier 5:  homebrew-tap (Formula/{memoria,decapod,darkmatter}.rb) ◄──────┴─┘
```

- **Strict upstream verification:** Every release must be complete on both `crates.io` (when published as crates) and GitHub Releases with all required assets and `sha256:` digests before becoming eligible to cascade.
- **Diamond barriers:** `decapod` stays in `waiting_on_diamond` until `memoria`'s latest verified release embeds the exact latest `dactyl` version (preventing direct `dactyl -> decapod` skew), and `darkmatter` stays in `waiting_on_diamond` until both `decapod` embeds the latest `memoria` and `pincher` embeds the latest `decapod`.
- **Local CLI inspection:**

```bash
python3 scripts/cascade.py validate
python3 scripts/cascade.py status
python3 scripts/cascade.py plan --json
python3 scripts/cascade.py dispatch --dry-run
```

---

## 🚀 After Install

Check Decapod or initialize a repository:

```bash
decapod system version
```

Initialize a local-only Memoria store:

```bash
memoria init ~/my-memoria --local-only
```

Launch the unified local Darkmatter spatial observatory:

```bash
darkmatter
```

Launch the bundled Amnion terminal client against any governed repository:

```bash
darkmatter amnion --repo /path/to/repo
```

Inspect the exact versions and SHA-256 digests of every bundled Darkmatter component:

```bash
darkmatter --version
darkmatter components --json
```

---

## 🔄 Upgrade & Verify

Upgrade to the latest published releases:

```bash
brew update && brew upgrade decapodlabs/tap/decapod decapodlabs/tap/memoria decapodlabs/tap/darkmatter
```

Run a formula's built-in verification test:

```bash
brew test decapodlabs/tap/decapod
brew test decapodlabs/tap/memoria
brew test decapodlabs/tap/darkmatter
```

Reinstall cleanly (preserves your local repositories and any separately installed standalone `decapod`, `memoria`, `pincher`, or `amnion` binaries):

```bash
brew reinstall decapodlabs/tap/darkmatter
```

Uninstall cleanly:

```bash
brew uninstall decapod memoria darkmatter
brew untap decapodlabs/tap
```

---

## 🔐 Verification & Security

Every formula in this tap enforces strict distribution integrity:

- **Pinned SHA-256 archives:** [`Formula/decapod.rb`](./Formula/decapod.rb), [`Formula/memoria.rb`](./Formula/memoria.rb), and [`Formula/darkmatter.rb`](./Formula/darkmatter.rb) each verify exact release archive SHA-256 digests before extraction.
- **Verified bundled runtimes:** `darkmatter components --json` validates the embedded `darkmatter.bundle.v1` manifest and SHA-256 hashes for `pincher`, `amnion`, and `decapod` in a version-keyed user cache — never overwriting global CLI binaries or silently falling back to untrusted ambient binaries on `PATH`.
- **Local-first & zero telemetry:** Decapod, Memoria, and Darkmatter run locally without a mandatory Cloud account and send zero telemetry. Darkmatter binds strictly to `127.0.0.1` loopback and leaves local repositories untouched in read-only observation mode. Hosted Cloud observability at [**decapodlabs.ai/darkmatter/**](https://decapodlabs.ai/darkmatter/) and any external provider/agent CLIs are strictly opt-in and qualified separately from local installation.
- **Humans decide · Agents execute · Decapod adjudicates:** Only [Decapod](https://github.com/DecapodLabs/decapod) adjudicates governance and proof; repository-owned state stays with your repositories.

---

## 🦀 DecapodLabs Ecosystem

| Repository | Role |
| :--- | :--- |
| [**`DecapodLabs/decapod`**](https://github.com/DecapodLabs/decapod) | Open-source single-kernel governance engine — Intent, Custody, Trajectory, Proof |
| [**`DecapodLabs/memoria`**](https://github.com/DecapodLabs/memoria) | Git-native, agent-operated personal knowledge graph |
| [**Darkmatter**](https://decapodlabs.ai/darkmatter/) | Spatial engineering workspace for repository topology, agent metacognition, and commit-bound proof |
| [**`DecapodLabs/darkmatter-releases`**](https://github.com/DecapodLabs/darkmatter-releases) | Binary-only release archives, `SHA256SUMS`, and runtime manifests for Darkmatter |
| [**`DecapodLabs/pincher`**](https://github.com/DecapodLabs/pincher) | Governed agent execution host (`pincher.host.v1`) |
| [**`DecapodLabs/amnion`**](https://github.com/DecapodLabs/amnion) | Calm terminal projection & receipt-backed interaction client |
| [**`DecapodLabs/dactyl`**](https://github.com/DecapodLabs/dactyl) | Deterministic local & hosted storage transport connector |
| [**`decapodlabs.ai/darkmatter/`**](https://decapodlabs.ai/darkmatter/) | Hosted Darkmatter Cloud web observatory |

---

<div align="center">
  <sub>Maintained by <strong>DecapodLabs</strong>. Formula definitions are provided for official installation of verified DecapodLabs releases; bundled third-party licenses for Darkmatter are included in <code>THIRD_PARTY_NOTICES.md</code>.</sub>
</div>
