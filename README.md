<div align="center">

<img src="./assets/homebrew-tap-hero.svg" alt="DecapodLabs Homebrew Tap — Official macOS Distribution for Darkmatter" width="100%" />

<br />
<br />

[![Darkmatter Release](https://img.shields.io/github/v/release/DecapodLabs/darkmatter-releases?style=for-the-badge&color=f05b37&labelColor=130e1c&label=darkmatter)](https://github.com/DecapodLabs/darkmatter-releases/releases/latest)
[![Formula](https://img.shields.io/badge/Formula-Formula%2Fdarkmatter.rb-ffc65b?style=for-the-badge&labelColor=130e1c)](./Formula/darkmatter.rb)
[![Platform](https://img.shields.io/badge/macOS-Apple%20Silicon%20(arm64)-38bdf8?style=for-the-badge&labelColor=130e1c)](#formula-catalog)
[![Zero Telemetry](https://img.shields.io/badge/Telemetry-Zero-a78bfa?style=for-the-badge&labelColor=130e1c)](#verification--security)
[![Web Observatory](https://img.shields.io/badge/Cloud-decapodlabs.ai%2Fdarkmatter-f05b37?style=for-the-badge&labelColor=130e1c)](https://decapodlabs.ai/darkmatter/)

<br />

**Official Homebrew tap for [DecapodLabs](https://decapodlabs.ai).**

[Install](#-quick-install) &nbsp;·&nbsp;
[Formula Catalog](#-formula-catalog) &nbsp;·&nbsp;
[After Install](#-after-install) &nbsp;·&nbsp;
[Upgrade &amp; Verify](#-upgrade--verify) &nbsp;·&nbsp;
[Security](#-verification--security) &nbsp;·&nbsp;
[Ecosystem](#-decapodlabs-ecosystem)

</div>

---

## ⚡ Quick Install

Install the native command you need on Apple Silicon, Intel macOS or ARM64/x86-64 Linux. No Rust toolchain is required.

```sh
brew install DecapodLabs/tap/decapod
decapod system version
brew test DecapodLabs/tap/decapod

brew install DecapodLabs/tap/memoria
memoria --version
```

Run `brew update` and `brew upgrade decapod` to upgrade, or `brew uninstall decapod` to remove the command. Use `memoria` for the same operations on Memoria.

The tap checks the latest stable GitHub releases hourly. Each formula advances only when all four downloads match GitHub asset digests and the project's published checksums. A failed sync retries on the next schedule or via **Sync stable formulae** on main. Replaced assets at the same version require investigation.

Install and launch Darkmatter in one command:

```bash
brew install decapodlabs/tap/darkmatter && darkmatter
```

Or add the tap first:

```bash
brew tap decapodlabs/tap
brew install darkmatter
```

> **Self-contained bundle:** Installing `darkmatter` automatically includes verified, version-pinned **Pincher**, **Amnion**, and **Decapod** runtimes inside the distribution. No separate runtime/toolchain installation, `PATH` setup, or Cloud account is required. Installing the formula adds only `darkmatter` (plus `Darkmatter.app` and `THIRD_PARTY_NOTICES.md`); it never installs or overwrites standalone `decapod`, `pincher`, or `amnion` commands on your `PATH`.

---

## 📦 Formula Catalog

| Formula | Version | Platform | Description | Source |
| :--- | :--- | :--- | :--- | :--- |
| [**`darkmatter`**](./Formula/darkmatter.rb) | `5.2.6` *(stable)* | macOS 14+ Apple Silicon (`arm64`) | Spatial Computational Intelligence Workspace bundling verified `pincher`, `amnion`, and `decapod` runtimes | [`DecapodLabs/darkmatter-releases`](https://github.com/DecapodLabs/darkmatter-releases/releases) |

### Platform Availability & Signing

| Target | Status | Notes |
| :--- | :--- | :--- |
| **macOS 14 (Sonoma)+ Apple Silicon (`darwin/arm64`)** | **Published & verified** | Official baseline release (`darkmatter` + `Darkmatter.app` + `THIRD_PARTY_NOTICES.md`). Currently **ad-hoc signed** (not yet Developer ID signed or Apple notarized). |
| **macOS Intel (`darwin/amd64`)** | **Not yet published** | `Formula/darkmatter.rb` intentionally fails fast with an unavailable-build error. Blocked on dedicated Intel macOS CI/release qualification; no placeholder checksums or architecture substitution. |
| **Linux (`linux/amd64`, `linux/arm64`)** | **Not yet published** | `Formula/darkmatter.rb` intentionally fails fast with an unavailable-build error. Blocked on dedicated Linux CI/release qualification; no placeholder checksums. |

> Check the [**Releases**](https://github.com/DecapodLabs/darkmatter-releases/releases) page for release archives, `SHA256SUMS`, `release-manifest.json`, and pre-release candidates (`vX.Y.Z-rc.N`).

---

## 🚀 After Install

Launch the unified local spatial observatory:

```bash
darkmatter
```

Launch the bundled Amnion terminal client against any governed repository:

```bash
darkmatter amnion --repo /path/to/repo
```

Inspect the exact versions and SHA-256 digests of every bundled component:

```bash
darkmatter --version
darkmatter components --json
```

---

## 🔄 Upgrade & Verify

Upgrade to the latest published release:

```bash
brew update && brew upgrade decapodlabs/tap/darkmatter
```

Run the formula's built-in provenance verification test:

```bash
brew test decapodlabs/tap/darkmatter
```

Reinstall cleanly (preserves your local repositories and any separately installed standalone `decapod`, `pincher`, or `amnion` binaries):

```bash
brew reinstall decapodlabs/tap/darkmatter
```

Uninstall cleanly:

```bash
brew uninstall darkmatter
brew untap decapodlabs/tap
```

---

## 🔐 Verification & Security

Every formula in this tap enforces strict distribution integrity:

- **Pinned SHA-256 archives:** [`Formula/darkmatter.rb`](./Formula/darkmatter.rb) verifies the exact tarball SHA-256 from [`DecapodLabs/darkmatter-releases`](https://github.com/DecapodLabs/darkmatter-releases) before extraction.
- **Verified bundled runtimes:** `darkmatter components --json` validates the embedded `darkmatter.bundle.v1` manifest and SHA-256 hashes for `pincher`, `amnion`, and `decapod` in a version-keyed user cache — never overwriting global CLI binaries or silently falling back to untrusted ambient binaries on `PATH`.
- **Local-first & zero telemetry:** Darkmatter binds strictly to `127.0.0.1` loopback, leaves local repositories untouched in read-only observation mode, requires no mandatory Cloud account, and sends zero telemetry. Hosted Cloud observability at [**decapodlabs.ai/darkmatter/**](https://decapodlabs.ai/darkmatter/) and any external provider/agent CLIs are strictly opt-in and qualified separately from local installation.
- **Humans decide · Agents execute · Decapod adjudicates:** Only [Decapod](https://github.com/DecapodLabs/decapod) adjudicates governance and proof; repository-owned state stays with your repositories.

---

## 🦀 DecapodLabs Ecosystem

| Repository | Role |
| :--- | :--- |
| [**`DecapodLabs/darkmatter`**](https://github.com/DecapodLabs/darkmatter) | MIT client source, build instructions and issue tracker |
| [**`DecapodLabs/darkmatter-releases`**](https://github.com/DecapodLabs/darkmatter-releases) | Binary-only release archives, `SHA256SUMS`, and runtime manifests for Darkmatter |
| [**`DecapodLabs/decapod`**](https://github.com/DecapodLabs/decapod) | Open-source single-kernel governance engine — Intent, Custody, Trajectory, Proof |
| [**`DecapodLabs/pincher`**](https://github.com/DecapodLabs/pincher) | Governed agent execution host (`pincher.host.v1`) |
| [**`DecapodLabs/amnion`**](https://github.com/DecapodLabs/amnion) | Calm terminal projection & receipt-backed interaction client |
| [**`DecapodLabs/dactyl`**](https://github.com/DecapodLabs/dactyl) | Deterministic local & hosted storage transport connector |
| [**`decapodlabs.ai/darkmatter/`**](https://decapodlabs.ai/darkmatter/) | Hosted Darkmatter Cloud web observatory |

---

<div align="center">
  <sub>Maintained by <strong>DecapodLabs</strong>. Formula definitions are provided for official installation of verified DecapodLabs releases; bundled third-party licenses are included in <code>THIRD_PARTY_NOTICES.md</code>.</sub>
</div>
