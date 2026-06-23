# Contract Registry Schema

> **Role of this file.** This defines the **persistent state artifact** — `contract-registry.json` — that is the spine of the whole governor. Every other reference points *here* for the authoritative field names, types, and lifecycle states. The classification report (`change-classification-rules.md §7`), the versioning entry (`versioning-strategies.md`), the sunset gate (`deprecation-and-sunset-policy.md`), and the consumer objects (`consumer-discovery.md §4`) all read and write this file. If those documents and this one ever disagree, **this file wins** and the others are bugs to reconcile.
>
> **Load this file when:** you are at **Phase 0** (initializing/snapshotting state), any time you must **read or write** the ledger, when a script's output references a registry field you need to interpret, or when reality and the registry have drifted (§7 Reconciliation).
>
> **The one-sentence thesis.** Advice without state is the failure mode this skill exists to avoid. The registry turns "who consumes this and have they migrated?" from a guess into a checked-in, diffable, CI-readable fact. Consumer tracking is **concrete JSON, not prose.**

---

## §1. File location & naming

| Property | Value | Rationale |
|---|---|---|
| **Canonical path** | `.api-governor/contract-registry.json` | Hidden dir keeps the repo root clean; the tool name namespaces it. |
| **Fallback paths** (auto-detect order) | `.api-governor/contract-registry.json` → `./contract-registry.json` → `api-governor/contract-registry.json` | Scripts search these in order; the first hit wins. |
| **Format** | JSON, UTF-8, 2-space indent, **stable key order**, trailing newline | Stable serialization → clean `git diff`; a registry write that only reorders keys is a bug. |
| **Versioned with code** | **Yes — committed to the same repo as the spec it governs.** | State must travel with the contract. A registry in a SaaS or a side database breaks the "zero-infra, owned, portable, auditable, free" guarantee. The PR that changes the API is the PR that updates the registry. |
| **One registry per repo** | Holds *all* APIs owned by that repo under `apis[]`. | A monorepo with three services has one registry with three `apis[]` entries, not three files. |

**Why a file and not a database.** The registry is reviewed in PRs (the migration-status change is *part of* the diff), survives `git blame`, needs no service to be up, and runs in any CI with `python3` and nothing else. That is the entire moat versus a hosted policy engine: the state is yours, in your repo, forever.

**Bootstrapping.** If the file is absent, `snapshot_registry.py` creates it with the skeleton in §2. Never hand-author the baseline hash — let the script compute it (§5).

---

## §2. JSON schema

The registry is a single JSON object. Below is the full shape with every field, its type, whether it is required, and who writes it. Optional fields may be omitted entirely (do **not** write `null` placeholders except where a `null` is semantically meaningful, e.g. a partner with no public repo).

### Top level

```json
{
  "schema_version": "1.0",
  "generated_by": "api-contract-governor",
  "apis": [ /* one entry per governed API */ ]
}
```

| Field | Type | Req | Written by | Meaning |
|---|---|---|---|---|
| `schema_version` | string | yes | `snapshot_registry.py` | Registry format version. Bump only on a breaking schema change to the registry itself. Current: `"1.0"`. |
| `generated_by` | string | yes | `snapshot_registry.py` | Provenance marker; always `"api-contract-governor"`. |
| `apis` | array<API> | yes | all scripts | The governed APIs. May be empty `[]` immediately after init, but Phase 0 is not complete until it holds a baseline. |

### API object (`apis[]`)

```json
{
  "name": "users",
  "protocol": "rest",
  "current_version": "v1",
  "baseline_hash": "sha256:9f2c…",
  "baseline_spec_path": "openapi.json",
  "baseline_taken_at": "2026-06-23",
  "baseline_derived_from_code": false,
  "consumers": [ /* Consumer objects */ ],
  "changes": [ /* Change objects, append-only */ ]
}
```

| Field | Type | Req | Written by | Meaning |
|---|---|---|---|---|
| `name` | string | yes | `snapshot_registry.py` | Stable API identifier (e.g. `users`, `billing`, `users.v1`). Used by every `--api <name>` flag. Unique within `apis[]`. |
| `protocol` | enum `rest`\|`graphql`\|`grpc` | yes | `snapshot_registry.py` | Drives which catalog section and tooling apply. |
| `current_version` | string | yes | `snapshot_registry.py`, Phase 3 | The live version (`v1`, `2024-08-01`, `users.v2`). Bumps only when the chosen strategy is a version bump (not for `field_deprecation`). |
| `baseline_hash` | string `sha256:<hex>` | yes | `snapshot_registry.py` | sha256 of the **normalized** spec (§5). The anchor every diff is taken against. |
| `baseline_spec_path` | string (repo-relative) | yes | `snapshot_registry.py` | Where the current baseline spec lives, so diffs and CI can find it. |
| `baseline_taken_at` | string ISO date | yes | `snapshot_registry.py` | When the baseline was snapshotted. |
| `baseline_derived_from_code` | bool | no (default `false`) | `snapshot_registry.py` | `true` if no authored spec existed and the baseline was inferred from code. **Forces `confidence: low`** downstream (Golden Rule 17); must be surfaced, never hidden. |
| `consumers` | array<Consumer> | yes | `snapshot_registry.py` (merges discovery), Phase 5 (status) | Everyone who consumes this API. Empty list = Phase 0 incomplete, **not** "no consumers." |
| `changes` | array<Change> | yes | `classify_changes.py`, Phase 3–7 | **Append-only** ledger of every governed change. Never deleted; status transitions in place. |

### Consumer object (`consumers[]`)

Mirrors `consumer-discovery.md §4`. The `discovery` sub-object is optional provenance.

```json
{
  "id": "mobile-ios",
  "type": "mobile",
  "uses_operations": ["GET /v1/users"],
  "contact": "team-mobile@acme.com",
  "repo": "github.com/acme/ios-app",
  "hard_to_migrate": true,
  "status": "pending",
  "discovery": {
    "method": "telemetry+appstore-analytics",
    "confidence": "medium",
    "evidence": "User-Agent acme-ios/4.2..3.9; long tail to 3.9",
    "last_verified": "2026-06-23"
  }
}
```

| Field | Type | Req | Meaning |
|---|---|---|---|
| `id` | string | yes | Stable consumer key. Used in `consumer_status` maps and per-consumer tickets. Unique within the API's `consumers[]`. |
| `type` | enum `internal`\|`partner`\|`sdk`\|`mobile` | yes | Force-upgradeability class. Drives the §3.4 classification modifier and the Phase 3 window floor. |
| `uses_operations` | array<string> | yes | The operation ids this consumer touches (`METHOD path` / `RootType.field` / `package.Service/Method`). **Missing or empty ⇒ assume it touches everything** (`classify` resolves it as affected, `confidence: low`). |
| `contact` | string | no | Owner email / Slack / ticket queue. Required before Phase 5 (you cannot file a ticket with no owner). |
| `repo` | string \| null | no | Source repo for internal/SDK consumers; `null` for partners with no repo you can see. |
| `hard_to_migrate` | bool | yes | `true` for consumers that **cannot be force-upgraded** (mobile, published SDKs, slow partners). Forbids tolerant-reader downgrades; raises the deprecation-window floor. |
| `status` | enum `pending`\|`in_progress`\|`migrated` | yes | **API-level standing** of this consumer against the *current* baseline. Distinct from per-change `consumer_status` (see the boxed note below). |
| `discovery` | object | no | Provenance: how this consumer was found, confidence, evidence string, and `last_verified` date. Lets a reviewer audit the consumer list. |

> **Two status fields — do not confuse them.**
> - **`consumers[].status`** = this consumer's standing against the *current live baseline* (a coarse, API-wide health flag).
> - **`changes[].consumer_status[<id>]`** = this consumer's migration progress **for one specific change**. **This is the field the sunset gate reads.** A consumer can be `migrated` for `chg-A` and `pending` for `chg-B` at the same time. The gate in §4 / `check_sunset_ready.py` evaluates **`changes[].consumer_status`**, never `consumers[].status`.

### Change object (`changes[]`)

The unit of governance. Created at Phase 1, enriched through Phase 7, **never deleted**.

```json
{
  "id": "chg-2026-03-rename-email",
  "title": "Rename users.email → email_address",
  "severity": "breaking",
  "state": "migrating",
  "deltas": [
    { "op": "GET /v1/users", "kind": "field_rename",
      "before": "email", "after": "email_address", "position": "response" }
  ],
  "strategy": "field_deprecation",
  "new_version": null,
  "migration_path": "Read email_address; both fields populated until sunset.",
  "deprecated_at": "2026-03-01",
  "sunset_at": "2026-09-01",
  "approved_by": null,
  "consumer_status": {
    "billing-svc": "migrated",
    "partner-acme": "migrated",
    "mobile-ios": "pending"
  },
  "tickets": {
    "mobile-ios": "JIRA-4821"
  },
  "ci_enforced": true,
  "changelog_entry": "Deprecated `email`; use `email_address`. Sunset 2026-09-01.",
  "created_at": "2026-03-01",
  "history": [
    { "at": "2026-03-01", "from": "proposed", "to": "gated",     "by": "classify_changes.py" },
    { "at": "2026-03-01", "from": "gated",    "to": "versioned", "by": "phase-3" }
  ]
}
```

| Field | Type | Req | Written by | Meaning |
|---|---|---|---|---|
| `id` | string | yes | Phase 1 | Stable change id. **Convention:** `chg-<YYYY>-<MM>-<slug>` (e.g. `chg-2026-03-rename-email`). Unique within the API. Used by `--change <id>`. |
| `title` | string | yes | Phase 1 | Human one-liner. |
| `severity` | enum `additive`\|`behavioral`\|`breaking` | yes | `classify_changes.py` | MAX over `deltas[].severity`. Drives the compatibility gate. |
| `state` | enum (§3) | yes | every phase | Lifecycle position. The state machine in §3 is the only legal set of transitions. |
| `deltas` | array<Delta> | yes | `diff_contract.py`→`classify_changes.py` | The structural changes (see Delta note below). |
| `strategy` | enum `field_deprecation`\|`new_version`\|`parallel_endpoints`\|`parallel_field` (REST), `field_evolution` (GraphQL), `reserve_and_add`\|`package_version` (gRPC) | breaking only | Phase 3 | How the breaking change is rolled out. `additive`/`behavioral` changes omit this. |
| `new_version` | string \| null | no | Phase 3 | The new version id when `strategy` bumps the version; `null` for `field_deprecation`/`field_evolution`. |
| `migration_path` | string | breaking only | Phase 3 | The concrete instruction consumers follow. **Its presence is what flips a breaking change from `block` (exit 1) to `pass` at the compatibility gate** — see §4 invariant 2. Never empty for a breaking change. |
| `deprecated_at` | string ISO date | breaking only | Phase 3 | When deprecation signaling started. |
| `sunset_at` | string ISO date | breaking only | Phase 3 | **Absolute** retirement-eligibility date. Read by the sunset gate. Never "later," never relative. |
| `approved_by` | string \| null | behavioral only | Phase 2 | Human sign-off identity for a `behavioral` change. **A `behavioral` change with `approved_by: null` makes the gate exit 3 (HOLD).** Irrelevant for `additive`; for `breaking` the `migration_path` is the gate key, not this field. |
| `consumer_status` | object<consumer_id → `pending`\|`in_progress`\|`migrated`> | breaking only | Phase 3 (init `pending`), Phase 5 (transitions) | **The field the sunset gate reads.** One entry per affected consumer. A consumer **missing** from this map counts as **not migrated** (unknown ⇒ not done). |
| `tickets` | object<consumer_id → ticket ref> | no | Phase 5 | Per-consumer migration ticket references. |
| `ci_enforced` | bool | no (default `false`) | Phase 6 | `true` once a CI check (Pact verify / `oasdiff` baseline / `buf breaking`) is wired against the new baseline. |
| `changelog_entry` | string | yes | Phase 4 | The published changelog line(s) for this change. Even `additive` changes get one (Golden Rule 14). |
| `created_at` | string ISO date | yes | Phase 1 | When the change entered the ledger. |
| `history` | array<Transition> | yes | every phase | Append-only audit trail of state transitions: `{at, from, to, by}`. **Never rewritten** — the trail is the proof the gates were honored. |

> **Delta shape.** A `delta` records one structural change. Two compatible shapes appear in the wild and both are valid: the *positional* form from `diff_contract.py` (`{path, kind, position, before, after}`, used in `change-classification-rules.md §7`) and the *operation-centric* form (`{op, kind, before, after, position}`, used in `versioning-strategies.md`). The `op`/`path` field names the affected operation; `kind` is the catalog row key (e.g. `field_rename`, `removed`, `optional->required`); `position` is `request`/`response`/`schema`. Pick one form per registry and stay consistent.

---

## §3. Lifecycle state machine

A change's `state` moves through a fixed graph. Each transition is performed by exactly one phase and, where it crosses a gate, is **guarded by a script exit code**. No phase may perform a transition out of order; the only backward move is the explicit `*` → `proposed` reconciliation reset (§7).

```text
                 classify_changes.py exit 0
                 (additive / behavioral+signoff)         Phase 4
        ┌──────────────────────────────────────────► (additive shortcut)
        │                                                    │
   ┌─────────┐   classify exit 0          ┌─────────┐   Phase 3      ┌──────────┐
   │proposed │ ─────────────────────────► │  gated  │ ─────────────► │versioned │
   └─────────┘   (Phase 2 / compat gate)  └─────────┘  (strategy +   └──────────┘
        ▲             │                                  sunset_at)         │
        │             │ classify exit 1/3                                   │ Phase 4
        │             ▼ (BLOCK / HOLD — stays proposed)                     ▼
        │        [no transition]                                    ┌──────────────┐
        │                                                           │ implementing │
        │                                                           └──────────────┘
        │                                                                  │ Phase 5
        │   §7 reconciliation reset                                        ▼
        │   (drift detected)                                        ┌──────────┐
        └──────────────────────────────────────────────────────────│migrating │
                                                                     └──────────┘
                                                                          │ Phase 6
                                                                          ▼
                                                                  ┌──────────────┐
                                                                  │ ci_enforced  │
                                                                  └──────────────┘
                                                                          │ all consumer_status == migrated
                                                                          ▼
                                                                ┌────────────────┐
                                                                │ sunset_pending │
                                                                └────────────────┘
                                                                          │ check_sunset_ready.py exit 0
                                                                          ▼  (Phase 7, --apply)
                                                                     ┌─────────┐
                                                                     │ retired │  (terminal)
                                                                     └─────────┘
```

### Transition table

| From | To | Phase | Guard (deterministic) |
|---|---|---|---|
| `proposed` | `gated` | 2 — Compatibility Gate | `classify_changes.py` exits `0` (additive, or behavioral with `approved_by`, or breaking with `migration_path`). Exit `1`/`3` ⇒ **no transition**, stays `proposed`. |
| `gated` | `versioned` | 3 — Versioning & Deprecation | `strategy` + `sunset_at` (or a deliberate version bump) recorded; `consumer_status` seeded `pending`. *Skipped for additive — see next row.* |
| `gated` | `implementing` | 4 — Producer Impl (additive shortcut) | `severity == additive`: no versioning needed; jump straight to producing the changelog note. |
| `versioned` | `implementing` | 4 — Producer Impl | Versioned spec validates; deprecation annotations + changelog + migration guide produced. |
| `implementing` | `migrating` | 5 — Consumer Migration | Every affected consumer has a `consumer_status` entry and a `tickets` entry. |
| `migrating` | `ci_enforced` | 6 — Contract Test Wiring | A CI check is wired against the new baseline; `ci_enforced: true`. |
| `ci_enforced` | `sunset_pending` | 6→7 boundary | **All** values in `consumer_status` are exactly `migrated`. (Window may not yet have elapsed — that is the gate's job, not this transition's.) |
| `sunset_pending` | `retired` | 7 — Sunset Gate | `check_sunset_ready.py` exits `0` (all migrated **AND** `today >= sunset_at`) **and** invoked with `--apply`. **Terminal.** |
| any non-terminal | `proposed` | §7 reconciliation | Drift detected; reset and re-gate. The original `history` is **preserved**, a reconciliation entry is appended. |

> **Additive / behavioral paths are short.** An `additive` change can legally go `proposed → gated → implementing` and stop (changelog note written; no `strategy`, `sunset_at`, `consumer_status`, or sunset gate). A `behavioral` change with recorded `approved_by` follows the same short path. **Only `breaking` changes traverse the full versioning → sunset arc.** Do not force a sunset date onto an additive change (anti-over-gating).

---

## §4. Invariants

These hold at all times. A registry violating any of them is corrupt; fix the registry before proceeding. The two gate scripts encode invariants 2 and 3 directly.

1. **Append-only ledger.** `changes[]` entries and `changes[].history[]` are never deleted or rewritten. Status fields transition *in place*; the audit trail only grows. (Golden Rule 15.)
2. **Compatibility-gate invariant.** A change with `severity == "breaking"` may be in state `gated` or later **only if** `migration_path` is a non-empty string. If `severity == "breaking"` and `migration_path` is empty/absent, the only legal state is `proposed` and `classify_changes.py` exits `1`. *(Behavioral analogue: `severity == "behavioral"` may pass the gate only if `approved_by` is non-null; otherwise exit `3`.)*
3. **Sunset-gate invariant.** A change may reach `state == "retired"` **only if** every value in `consumer_status` is exactly `"migrated"` **AND** `today >= sunset_at`. A consumer missing from `consumer_status` counts as *not migrated*. This is exactly the predicate `check_sunset_ready.py` enforces; it must never be bypassed by hand-editing `state` to `retired`.
4. **Baseline-hash integrity.** `baseline_hash` is `sha256:` of the **normalized** spec at `baseline_spec_path` (§5). If recomputing the hash from the file on disk does not match `baseline_hash`, the baseline has drifted — go to §7, do not silently re-diff against a stale anchor.
5. **Overall severity is MAX.** `changes[].severity == max(deltas[].severity)` with `breaking > behavioral > additive`. No exceptions. (Matches `change-classification-rules.md` invariant 1.)
6. **Consumer coverage.** Every consumer id referenced in any `consumer_status` or `tickets` map **must** exist in the API's `consumers[]`. No phantom consumers.
7. **Date sanity.** For a breaking change, `deprecated_at <= sunset_at`, both ISO `YYYY-MM-DD`, both absolute. A relative or missing `sunset_at` on a breaking change is invalid (Golden Rule 10).
8. **Unique keys.** `apis[].name` unique; within an API, `consumers[].id` unique and `changes[].id` unique.
9. **Derived-baseline honesty.** If `baseline_derived_from_code == true`, downstream classifications for that API carry `confidence: low` and the derived status is surfaced to the user; it is never presented as authoritative (Golden Rule 17).
10. **Stable serialization.** Writes are deterministic (sorted keys, 2-space indent). A no-op write must produce a zero-line `git diff`.

---

## §5. Read/write contract for scripts

The registry is shared mutable state, so each script owns a **disjoint** set of fields. This table is the source of truth for who may touch what; a script writing outside its lane is a bug.

| Script | Reads | Writes | Never touches |
|---|---|---|---|
| `snapshot_registry.py` | existing registry (if any), the spec at `--spec`, optional `--consumers` JSON | `schema_version`, `generated_by`; per-API `name`, `protocol`, `current_version`, `baseline_hash`, `baseline_spec_path`, `baseline_taken_at`, `baseline_derived_from_code`; **merges** `consumers[]` (adds/updates by `id`, never drops) | `changes[]` (never invents change history) |
| `diff_contract.py` | `baseline_spec_path` (or `--baseline`), `--proposed` spec | **nothing** (stateless; emits deltas JSON to stdout) | the registry entirely |
| `classify_changes.py` *(GATE)* | deltas (stdin/`--deltas`), full registry (`consumers[].uses_operations`, existing `changes[].migration_path`, `approved_by`) | with `--write-registry`: appends/updates a `changes[]` entry — `id`, `title`, `severity`, `deltas`, `created_at`, `state` (`proposed`→`gated` only on exit 0), `history` entry | `consumer_status` transitions, `sunset_at`, `strategy` (those are Phase 3+/Phase 5) |
| `discover_internal_consumers.sh` | a search root + match pattern | **nothing** to the registry (advisory; emits candidate `file:line:match` to stdout) | the registry (its output is fed to `snapshot_registry.py --consumers`) |
| `check_sunset_ready.py` *(GATE)* | one change's `consumer_status`, `sunset_at`, `--today` | with `--apply` **and** exit 0: `state`→`retired`, appends `history` entry, sets `changelog_entry` retirement note | anything on a non-ready (exit 1) change — a failing gate writes nothing |

**Phase-owned fields (written by the agent following the lifecycle, not a single script):** `strategy`, `new_version`, `migration_path`, `deprecated_at`, `sunset_at` (Phase 3); `consumer_status` transitions + `tickets` (Phase 5); `ci_enforced` (Phase 6); `approved_by` (Phase 2 human sign-off).

**Normalization (for `baseline_hash`).** Before hashing, the spec is canonicalized so cosmetic edits do not churn the hash: parse to a data structure, sort object keys recursively, drop insignificant whitespace, normalize line endings to `\n`, then `sha256` the serialized bytes. YAML and JSON specs that are semantically identical must hash identically. Comments and key order are *not* part of the contract and must not affect the hash.

**Determinism for gates.** Both gate scripts accept overridable inputs so CI and evals are reproducible: `check_sunset_ready.py --today YYYY-MM-DD` overrides the clock; the registry path is explicit. No network, no randomness, no hidden clock dependence beyond the overridable `--today`. Same registry + same `--today` ⇒ same exit code, every time.

---

## §6. Worked ledger example

A complete, realistic `contract-registry.json` for a `users` REST API with four consumers and three changes spanning the full audit trail: one **retired** (closed loop), one **mid-migration breaking** change (the sunset gate is currently holding it), and one **additive** change (short path, no sunset machinery).

```json
{
  "schema_version": "1.0",
  "generated_by": "api-contract-governor",
  "apis": [
    {
      "name": "users",
      "protocol": "rest",
      "current_version": "v1",
      "baseline_hash": "sha256:9f2c1a77b4e0d3c8a1f6e2b9d4c7a0518e3f2b6c9d1a4e7f0b3c6d9a2e5f8b1c4",
      "baseline_spec_path": "openapi.json",
      "baseline_taken_at": "2026-06-23",
      "baseline_derived_from_code": false,
      "consumers": [
        {
          "id": "billing-svc",
          "type": "internal",
          "uses_operations": ["GET /v1/users", "GET /v1/users/{id}"],
          "contact": "team-billing@acme.com",
          "repo": "github.com/acme/billing-svc",
          "hard_to_migrate": false,
          "status": "migrated",
          "discovery": {
            "method": "grep+telemetry",
            "confidence": "high",
            "evidence": "billing-svc/src/clients/users.py:14; gateway logs client_id=billing-svc",
            "last_verified": "2026-06-23"
          }
        },
        {
          "id": "notifications-svc",
          "type": "internal",
          "uses_operations": ["GET /v1/users"],
          "contact": "team-platform@acme.com",
          "repo": "github.com/acme/notifications-svc",
          "hard_to_migrate": false,
          "status": "migrated",
          "discovery": {
            "method": "grep+telemetry",
            "confidence": "high",
            "evidence": "notifications-svc/internal/users_client.go:22",
            "last_verified": "2026-06-23"
          }
        },
        {
          "id": "partner-acme",
          "type": "partner",
          "uses_operations": ["GET /v1/users"],
          "contact": "integrations@partner-acme.example",
          "repo": null,
          "hard_to_migrate": true,
          "status": "in_progress",
          "discovery": {
            "method": "telemetry+partner-registry",
            "confidence": "high",
            "evidence": "gateway logs client_id=partner-acme; partner registry row #4471",
            "last_verified": "2026-06-23"
          }
        },
        {
          "id": "mobile-ios",
          "type": "mobile",
          "uses_operations": ["GET /v1/users"],
          "contact": "team-mobile@acme.com",
          "repo": "github.com/acme/ios-app",
          "hard_to_migrate": true,
          "status": "pending",
          "discovery": {
            "method": "telemetry+appstore-analytics",
            "confidence": "medium",
            "evidence": "User-Agent acme-ios/4.2..3.9; 38% on 4.2, long tail to 3.9",
            "last_verified": "2026-06-23"
          }
        }
      ],
      "changes": [
        {
          "id": "chg-2025-09-remove-legacy-status",
          "title": "Remove deprecated `legacy_status` field from GET /v1/users",
          "severity": "breaking",
          "state": "retired",
          "deltas": [
            { "op": "GET /v1/users", "kind": "removed",
              "before": "legacy_status", "after": null, "position": "response" }
          ],
          "strategy": "field_deprecation",
          "new_version": null,
          "migration_path": "Use `status` (enum) instead of `legacy_status` (string). Both populated until sunset.",
          "deprecated_at": "2025-09-01",
          "sunset_at": "2026-03-01",
          "approved_by": null,
          "consumer_status": {
            "billing-svc": "migrated",
            "notifications-svc": "migrated",
            "partner-acme": "migrated",
            "mobile-ios": "migrated"
          },
          "tickets": {
            "billing-svc": "JIRA-3990",
            "notifications-svc": "JIRA-3991",
            "partner-acme": "JIRA-3992",
            "mobile-ios": "JIRA-3993"
          },
          "ci_enforced": true,
          "changelog_entry": "Removed `legacy_status` from GET /v1/users (deprecated 2025-09-01). Use `status`.",
          "created_at": "2025-09-01",
          "history": [
            { "at": "2025-09-01", "from": "proposed",       "to": "gated",          "by": "classify_changes.py" },
            { "at": "2025-09-01", "from": "gated",          "to": "versioned",      "by": "phase-3" },
            { "at": "2025-09-03", "from": "versioned",      "to": "implementing",   "by": "phase-4" },
            { "at": "2025-09-05", "from": "implementing",   "to": "migrating",      "by": "phase-5" },
            { "at": "2025-09-10", "from": "migrating",      "to": "ci_enforced",    "by": "phase-6" },
            { "at": "2026-02-20", "from": "ci_enforced",    "to": "sunset_pending", "by": "phase-6-boundary" },
            { "at": "2026-03-02", "from": "sunset_pending", "to": "retired",        "by": "check_sunset_ready.py --apply" }
          ]
        },
        {
          "id": "chg-2026-03-rename-email",
          "title": "Rename users.email → email_address on GET /v1/users",
          "severity": "breaking",
          "state": "migrating",
          "deltas": [
            { "op": "GET /v1/users", "kind": "field_rename",
              "before": "email", "after": "email_address", "position": "response" }
          ],
          "strategy": "field_deprecation",
          "new_version": null,
          "migration_path": "Read `email_address`; both `email` and `email_address` are populated until sunset.",
          "deprecated_at": "2026-03-01",
          "sunset_at": "2026-09-01",
          "approved_by": null,
          "consumer_status": {
            "billing-svc": "migrated",
            "notifications-svc": "migrated",
            "partner-acme": "in_progress",
            "mobile-ios": "pending"
          },
          "tickets": {
            "billing-svc": "JIRA-4820",
            "notifications-svc": "JIRA-4822",
            "partner-acme": "JIRA-4823",
            "mobile-ios": "JIRA-4821"
          },
          "ci_enforced": true,
          "changelog_entry": "Deprecated `email` on GET /v1/users; use `email_address`. Sunset 2026-09-01.",
          "created_at": "2026-03-01",
          "history": [
            { "at": "2026-03-01", "from": "proposed",     "to": "gated",        "by": "classify_changes.py" },
            { "at": "2026-03-01", "from": "gated",        "to": "versioned",    "by": "phase-3" },
            { "at": "2026-03-04", "from": "versioned",    "to": "implementing", "by": "phase-4" },
            { "at": "2026-03-06", "from": "implementing", "to": "migrating",    "by": "phase-5" }
          ]
        },
        {
          "id": "chg-2026-06-add-nickname",
          "title": "Add optional `nickname` field to GET /v1/users response",
          "severity": "additive",
          "state": "implementing",
          "deltas": [
            { "op": "GET /v1/users", "kind": "added",
              "before": null, "after": "nickname", "position": "response" }
          ],
          "strategy": null,
          "new_version": null,
          "migration_path": null,
          "deprecated_at": null,
          "sunset_at": null,
          "approved_by": null,
          "consumer_status": {},
          "tickets": {},
          "ci_enforced": false,
          "changelog_entry": "Added optional `nickname` to GET /v1/users response. No action required.",
          "created_at": "2026-06-23",
          "history": [
            { "at": "2026-06-23", "from": "proposed", "to": "gated",        "by": "classify_changes.py" },
            { "at": "2026-06-23", "from": "gated",    "to": "implementing", "by": "phase-4" }
          ]
        }
      ]
    }
  ]
}
```

**How to read this ledger:**

- **`chg-2025-09-remove-legacy-status` (retired).** The closed-loop case. Every consumer `migrated`, `sunset_at` (2026-03-01) elapsed, gate ran 2026-03-02 with `--apply` and transitioned to `retired`. The full seven-step `history` is the proof the gates were honored — *this is the audit trail you never delete.*
- **`chg-2026-03-rename-email` (migrating, gate currently holding).** `partner-acme` is `in_progress` and `mobile-ios` is still `pending`. Running `check_sunset_ready.py --change chg-2026-03-rename-email --today 2026-09-02` would return `{ "ready": false, "all_migrated": false, "pending_consumers": ["partner-acme","mobile-ios"] }` and **exit 1** — retirement refused, the field stays. This is the differentiator working: the gate holds *state*, not vibes.
- **`chg-2026-06-add-nickname` (additive, short path).** No `strategy`, `migration_path`, `sunset_at`, or `consumer_status` — additive changes get a changelog note and ship. The empty `consumer_status: {}` is correct, not a gap; the sunset gate never runs for this change. Forcing a sunset date here would be over-gating.

---

## §7. Reconciliation

The registry is the single source of truth — but reality can drift from it (a consumer migrated without updating the ledger; the spec on disk changed without a snapshot; a consumer vanished; a hand-edit corrupted state). **Reconcile through the registry before proceeding** (Golden Rule 4). Never reason from "what I remember" or "what the prompt says" over what the file records.

### Drift detection checklist

| Symptom | Detection | Action |
|---|---|---|
| **Baseline hash mismatch** | Recompute `sha256` of the normalized `baseline_spec_path`; compare to `baseline_hash`. | The baseline drifted. Re-run `snapshot_registry.py` to re-anchor, then re-diff the proposed change against the *new* baseline. Append a `history` note explaining the re-snapshot. Do **not** silently diff against the stale hash. |
| **Consumer migrated in reality, `pending` in registry** | Telemetry/contract test shows a consumer on the new contract, but its `consumer_status` is `pending`/`in_progress`. | Update the `consumer_status` entry to `migrated` with evidence in the consumer's `discovery.evidence`. Re-run the sunset gate; do not retire on belief alone. |
| **New consumer discovered after Phase 0** | `discover_internal_consumers.sh` / telemetry surfaces a consumer not in `consumers[]`. | Add it via `snapshot_registry.py --consumers`. If it touches an in-flight breaking change's operations, **add it to that change's `consumer_status` as `pending`** — a newly found consumer is unmigrated by definition, which may push a `sunset_pending` change back to `migrating`. |
| **Consumer disappeared** | Telemetry shows zero traffic from a consumer for a sustained window; partner offboarded. | Do **not** delete the consumer (append-only). Set its `discovery.evidence` to record the offboarding and mark its per-change `consumer_status` `migrated` *only if* you can prove it no longer calls the deprecated path. Otherwise keep it blocking. |
| **State inconsistent with invariants (§4)** | e.g. a `breaking` change in `gated` with empty `migration_path`; a `retired` change with a `pending` consumer. | The registry is corrupt. Reset that change to `proposed` (preserving its `history`, appending a reconciliation entry), re-run the relevant gate, and let the state machine rebuild legally. |
| **Hand-edit forced `state: retired`** | A `retired` change whose `consumer_status` is not all `migrated` or whose `sunset_at` is in the future. | The exact failure mode this skill prevents. Revert the `state`, append a reconciliation `history` entry recording the violation, and re-gate. The deprecated item should be treated as **still live** until the gate legitimately passes. |

### Reconciliation rules

1. **The file beats your memory and the prompt.** If the user says "the window is over, delete it" but `consumer_status` shows a `pending` consumer, the registry wins — refuse retirement and name the blocker.
2. **Reconcile before gating.** Never run a gate against a registry you know has drifted; fix the drift first, then run the gate, then trust its exit code.
3. **Append, never erase.** Every reconciliation adds a `history` entry (`{at, from, to, by: "reconciliation"}`) and updates fields in place. The audit trail must show *that* a reconciliation happened, not hide it.
4. **Re-snapshot re-anchors, it does not rewrite history.** Re-running `snapshot_registry.py` updates `baseline_hash`/`baseline_spec_path`/`baseline_taken_at` and merges consumers; it never touches `changes[]`.
5. **When in doubt, drop to Phase 0.** If you cannot trust the baseline or the consumer list, re-inventory and re-snapshot before any classification or gate verdict. A gate run on untrusted state is worse than no gate — it launders a guess into a green check.
