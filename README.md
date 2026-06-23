<a name="top"></a>

<div align="center">

<img src="assets/banner.svg" alt="API Contract Governor - Claude Code Skill" width="100%" />

<br/>
<br/>

[![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-Skill-6366f1?style=for-the-badge&logo=anthropic&logoColor=white)](https://github.com/satishTheLegend/api-contract-governor)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/blob/main/LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-a855f7?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/pulls)
[![API Governance](https://img.shields.io/badge/API-Governance-38bdf8?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor)

[![Stars](https://img.shields.io/github/stars/satishTheLegend/api-contract-governor?style=flat-square)](https://github.com/satishTheLegend/api-contract-governor/stargazers)
[![Forks](https://img.shields.io/github/forks/satishTheLegend/api-contract-governor?style=flat-square)](https://github.com/satishTheLegend/api-contract-governor/network/members)
[![Issues](https://img.shields.io/github/issues/satishTheLegend/api-contract-governor?style=flat-square)](https://github.com/satishTheLegend/api-contract-governor/issues)
[![Last Commit](https://img.shields.io/github/last-commit/satishTheLegend/api-contract-governor?style=flat-square)](https://github.com/satishTheLegend/api-contract-governor/commits)

<br/>

[![⭐ Star this repo](https://img.shields.io/badge/⭐%20Star%20this%20repo-1c1233?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/stargazers)
[![🍴 Fork](https://img.shields.io/badge/🍴%20Fork-13233f?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/fork)
[![🐛 Report a bug](https://img.shields.io/badge/🐛%20Report%20a%20bug-0b1220?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/issues/new)

<br/>

**[🎯 Purpose](#-purpose) · [✨ What it does](#-what-it-does) · [📦 Installation](#-installation) · [🚀 How it works](#-how-it-works) · [💡 Usage](#-usage-examples) · [🗂️ Structure](#️-skill-structure)**

</div>

---

## 🎯 Purpose

APIs break consumers silently. A field is renamed, an enum value added, a response type narrowed, a `200` turned into a `204` — and three downstream services or a mobile app shatter in production.

Existing tools (oasdiff, openapi-diff, Pact) **detect** a diff or wire up contract tests, but they are point tools. They do not govern the full lifecycle, they do not hold state across releases, and they do not enforce a gate that *blocks* a breaking change from merging.

**API Contract Governor** is the missing governance layer. It is a stateful orchestrator that turns a proposed contract change into a governed, versioned, consumer-safe rollout — across **REST/OpenAPI, GraphQL SDL, and protobuf/gRPC** — holding committed state in a checked-in `contract-registry.json` and enforcing deterministic, CI-runnable merge and sunset gates. It **composes with** existing detectors instead of duplicating them.

> Stop shipping breaking API changes: classify severity, block the merge until consumers are accounted for, and run an enforced deprecation-to-sunset lifecycle.

---

## ✨ What it does

- **Classifies every delta by policy, not vibe** — additive / behavioral / breaking, with affected operations and **named** consumers, so identical changes always classify identically.
- **Enforces a merge-blocking compatibility gate** — `classify_changes.py` exits non-zero on an unregistered breaking change, so it cannot merge until a migration path exists.
- **Holds a persistent contract registry** — baselines (sha256 + version), consumers, deprecation windows, sunset dates, and per-consumer migration status, tracked as concrete JSON across releases.
- **Discovers the real blast radius** — internal consumers via ripgrep, plus partners, SDKs, and mobile clients, instead of reporting breakage in the abstract.
- **Runs a versioned deprecation lifecycle** — picks a versioning strategy, sets an **absolute** sunset date, emits `Deprecation`/`Sunset` headers, `@deprecated`, or proto `reserved`, and generates changelogs and migration guides.
- **Orchestrates consumer migration** — per-consumer tickets and status tracking (`pending` → `in_progress` → `migrated`).
- **Enforces a sunset gate** — `check_sunset_ready.py` refuses retirement until **all** consumers are migrated **and** the deprecation window has elapsed.
- **Spans REST, GraphQL, and gRPC** as first-class citizens, and stays **zero-infra**: everything lives in the repo it governs.

---

## 📋 Metadata

| Field | Value |
|---|---|
| **Skill name** | `api-contract-governor` |
| **Command** | `/api-contract-governor` |
| **Type** | Stateful API-contract governance orchestrator |
| **Format** | Claude Code Skill (`SKILL.md` + references + scripts) |
| **License** | MIT |

---

## 📦 Installation

Clone the skill into your Claude Code skills directory.

**User-level (available in every project):**

```bash
git clone https://github.com/satishTheLegend/api-contract-governor.git \
  ~/.claude/skills/api-contract-governor
```

**Project-level (scoped to one repo):**

```bash
git clone https://github.com/satishTheLegend/api-contract-governor.git \
  .claude/skills/api-contract-governor
```

**As a git submodule (to track upstream updates):**

```bash
git submodule add https://github.com/satishTheLegend/api-contract-governor.git \
  .claude/skills/api-contract-governor
git submodule update --init --recursive
```

Once installed, Claude Code discovers the skill automatically. Invoke it explicitly with `/api-contract-governor`, or let it auto-activate (see below).

---

## 🚀 How it works

The governor **auto-activates** whenever it detects an API surface change — even without the word "governance." On activation its first action is always to locate or initialize the registry: it never reasons about breakage without a baseline.

**Auto-activates on edits to or questions touching:**

- `openapi.{yaml,json}`, `*.openapi.{yaml,json}`, `swagger.*`
- `*.graphql` / `*.gql` schema files
- `*.proto` files
- any diff touching a `paths:` block, a `type Query`/`type Mutation`/SDL field, or a protobuf `service`/`message`
- text containing `break`, `consumer`, `deprecat`, `sunset`, "version the API", "backward compat"

**Trigger phrases:**

- "Is this a breaking change?" / "Will this break consumers?" / "Is it safe?"
- Renaming, removing, or retyping a field; changing a response type, status code, or nullability
- "openapi diff", "contract test", "consumer-driven contract", "Pact"
- "deprecate an endpoint", "sunset policy", "deprecation window"
- "GraphQL schema change", "protobuf/gRPC backward compatibility"
- "we broke a downstream service / mobile app after an API change"

It then runs a **strictly dependency-ordered, phase-gated lifecycle**, where each gate's verdict is a script's exit code — not prose:

```text
Inventory & Baseline → snapshot registry
→ Detect & Classify (additive / behavioral / breaking)
→ Compatibility Gate   [BLOCKS breaking w/o migration path]
→ Versioning & Deprecation Strategy (+ absolute sunset date)
→ Producer Implementation (versioned spec, deprecation headers, changelog, migration guide)
→ Consumer Migration Orchestration (per-consumer tickets + registry tracking)
→ Contract Test Wiring (CI enforcement)
→ Sunset Gate         [BLOCKS retirement until all consumers migrated AND window elapsed]
```

A **scope guard** keeps it from over-triggering on purely internal helpers or non-API code with no consumers.

---

## 💡 Usage examples

### Catching a breaking rename before it merges

> I renamed `customerId` to `customer_id` in `openapi.yaml` — is this safe to merge?

The governor snapshots the baseline, classifies the rename as **breaking**, names the affected operations and **which consumers** depend on the field, and fails the compatibility gate (`classify_changes.py` exit non-zero). It then proposes a versioning + deprecation strategy with a concrete absolute sunset date and generates a consumer migration guide — instead of letting the merge through.

### Greenlighting an additive change

> I'm adding an optional `nickname` field to the user response. Can this ship?

The delta is classified as **additive**, passes the gate with only a changelog note, and the new optional field is recorded against the baseline — nothing ships invisibly, but nothing is needlessly blocked.

### Refusing a premature sunset

> The old `/v1/orders` endpoint has been deprecated for a while — can we delete it now?

The governor runs the **sunset gate** (`check_sunset_ready.py`). Because two tracked consumers are still `pending` and the deprecation window has not elapsed, it **refuses retirement**, reports exactly which consumers are blocking and the remaining time, and keeps the registry audit trail intact until every consumer is migrated.

---

## 🗂️ Skill structure

```text
api-contract-governor/
├── SKILL.md                          # Core governance contract, phases, golden rules
├── assets/
│   └── banner.svg                    # Repo banner
├── references/                       # Loaded on demand per lifecycle step
│   ├── change-classification-rules.md
│   ├── breaking-vs-additive-catalog.md
│   ├── versioning-strategies.md
│   ├── deprecation-and-sunset-policy.md
│   ├── consumer-discovery.md
│   ├── graphql-grpc-specifics.md
│   ├── contract-testing-integration.md
│   ├── changelog-and-migration-guides.md
│   └── contract-registry-schema.md
├── scripts/                          # Deterministic, CI-runnable gates & tooling
│   ├── diff_contract.py
│   ├── classify_changes.py           # Compatibility gate (exit 1 = merge blocked)
│   ├── discover_internal_consumers.sh
│   ├── snapshot_registry.py
│   └── check_sunset_ready.py         # Sunset gate (exit 1 = retirement refused)
└── evals/
    └── evals.json
```

---

## 🤝 Contributing

Contributions are welcome! Whether it is a new entry in the breaking-vs-additive catalog, an additional versioning strategy, better consumer-discovery recipes, or broader GraphQL/gRPC coverage:

1. Fork the repo
2. Create a feature branch (`git checkout -b feature/improvement`)
3. Commit your changes
4. Push the branch and open a Pull Request

Found a gap or a misclassification? [Open an issue](https://github.com/satishTheLegend/api-contract-governor/issues/new).

---

## ⭐ Show your support

If this skill saved you from a breaking-change-in-prod incident, consider giving it a star — it helps others discover it.

[![⭐ Star this repo](https://img.shields.io/badge/⭐%20Star%20this%20repo-1c1233?style=for-the-badge)](https://github.com/satishTheLegend/api-contract-governor/stargazers)

---

## 📄 License

Released under the **MIT License**. See [LICENSE](https://github.com/satishTheLegend/api-contract-governor/blob/main/LICENSE) for details.

---

<div align="center">

Made with 💜 for the Claude Code community

[⬆ Back to top](#top)

</div>
