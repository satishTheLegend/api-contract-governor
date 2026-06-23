# Contract Testing & CI Integration

> **Role of this file.** This is the **Phase 6 (Contract Test Wiring)** operating manual. It tells you how to make the governor's verdicts *run automatically* in CI so the contract is enforced on every PR going forward — not just the moment you happen to ask. A gate that only fires when a human remembers to invoke it is not a gate; it is a suggestion. This file turns the two governor gate scripts (`classify_changes.py`, `check_sunset_ready.py`) plus the external detectors (`oasdiff`, `buf breaking`, `graphql-inspector`, Pact) into CI merge-blockers.
>
> **Load this file when:** you have passed Phase 5 (consumers enumerated and tracked) and need to wire enforcement, OR the user asks about "contract tests", "consumer-driven contracts", "Pact", "oasdiff in CI", "buf breaking in CI", "can-i-deploy", "how do I block breaking changes in my pipeline", or "wire the diff into CI".
>
> **Composition principle (restated, because it is the whole point).** You **compose, you do not duplicate.** `oasdiff` / `buf` / `graphql-inspector` / Pact are excellent *detectors and verifiers*. They answer "did the bytes change?" and "does the provider still satisfy the consumer's expectations?". They do **not** answer "is this change allowed by policy, who does it affect, and may it merge given our deprecation state?" — that is the governor's layer. Phase 6 wires **both layers** into CI: the detector catches the diff, the governor classifies and gates it.

---

## §1. Why CI enforcement closes the loop

The governor's phases 0–5 produce *artifacts*: a registry baseline, a classification report, a versioning strategy, deprecation annotations, per-consumer tickets. Every one of those is worthless if the next engineer can open a PR that renames a field and merge it because nobody ran the gate. Phase 6 makes the gate **structural**: it lives in CI, it runs on every PR that touches the contract, and a non-zero exit blocks the merge.

The exit-code contract is the spine here. It is identical to what the gate scripts emit elsewhere in this skill — CI just reads the exit code:

| Script | Exit `0` | Exit `1` | Exit `3` |
|---|---|---|---|
| `classify_changes.py` | additive, OR behavioral-with-recorded-signoff, OR breaking-with-registered-migration-path → **merge allowed** | breaking, no migration path → **MERGE BLOCKED** | behavioral, no recorded sign-off → **HOLD** (needs human approval recorded in registry) |
| `check_sunset_ready.py` | all consumers `migrated` AND `today >= sunset_at` → **retirement allowed** | not all migrated, OR window not elapsed → **RETIREMENT REFUSED** | — |

> **CI must not "soft-fail" a gate.** Do not wrap a gate in `|| true`, `continue-on-error: true`, or `set +e`. The whole value proposition is that the verdict is immovable. If a team wants to merge a breaking change, the only legitimate path is to *register a migration path* (turning exit `1` into exit `0`), not to neuter the check. The exit-3 (behavioral hold) case is the one place a deliberate "approve" step is correct — and even then the approval is **recorded in the registry**, not granted by re-running the job.

**Definition of done for Phase 6** (the exit gate from `SKILL.md` §3): a CI-runnable check exists that (a) runs a detector against the new baseline and (b) runs the governor's `classify_changes.py` gate, and the registry's change record has `ci_enforced: true`. For deprecated-but-not-yet-retired items, a scheduled or pre-retirement job also runs `check_sunset_ready.py`.

---

## §2. `oasdiff` baseline check (REST / OpenAPI)

`oasdiff` is the recommended REST detector. It computes a structural + breaking-change diff between two OpenAPI documents and can itself exit non-zero on breaking changes. The governor uses it as the **detector** feeding `classify_changes.py`, and/or as a standalone fail-fast.

### 2.1 The baseline-spec pattern

Store the **baseline spec** so CI has something to diff against. Two common strategies:

1. **Git-ref baseline (recommended).** Diff the PR's spec against the spec on the default branch. No extra file to maintain; the baseline *is* the merged history.
   ```bash
   git show "origin/main:openapi.yaml" > /tmp/base.yaml
   oasdiff breaking /tmp/base.yaml openapi.yaml
   ```
2. **Pinned baseline file.** Keep `.api-governor/baselines/users.v1.yaml` checked in and bump it deliberately on every approved release. This matches the registry's `baseline_spec_path` and `baseline_hash`, so the file the gate diffs against is the file the registry vouches for.
   ```bash
   oasdiff breaking .api-governor/baselines/users.v1.yaml openapi.yaml
   ```

> Prefer the **pinned baseline** when the registry is in play: it keeps `baseline_hash` (sha256 of the normalized spec written by `snapshot_registry.py`) and the diff target in lockstep. The git-ref baseline is fine for repos not yet using the registry, but it cannot be hash-verified against registry state.

### 2.2 Standalone fail-fast

`oasdiff breaking` exits non-zero when it finds breaking changes. As a first, cheap gate:

```bash
# Fails the job immediately if oasdiff alone detects a breaking change.
oasdiff breaking .api-governor/baselines/users.v1.yaml openapi.yaml \
  --fail-on ERR
```

This is a *coarse* check — it does not know your consumers, your deprecation windows, or whether a migration path is registered. It will block a breaking change even when one is legitimately in flight (migration path registered, window set). That is why it is a **detector**, not the final gate.

### 2.3 Feeding the governor (the real Phase 6 wiring)

The governor's own structural diff (`diff_contract.py`) already prefers `oasdiff` on `PATH` and falls back to a stdlib structural diff. The canonical pipeline:

```bash
python3 scripts/diff_contract.py \
    --baseline .api-governor/baselines/users.v1.yaml \
    --proposed openapi.yaml \
    --protocol rest \
  | python3 scripts/classify_changes.py \
    --registry .api-governor/contract-registry.json \
    --api users
# classify_changes.py exit code is the gate verdict: 0 pass, 1 block, 3 hold.
```

This is strictly better than raw `oasdiff` because the *same diff* is now run through policy (the breaking-vs-additive catalog), resolved to **named consumers**, and checked against the registry for a registered migration path. A breaking change that is legitimately mid-migration exits `0`; a breaking change with no migration path exits `1`.

### 2.4 How `oasdiff` complements the governor

| `oasdiff` answers | The governor answers |
|---|---|
| Did the OpenAPI document change structurally? | Is each delta `additive` / `behavioral` / `breaking` **by policy**? |
| Is any change in its built-in breaking ruleset? | *Which named consumers* (from the registry) does it affect? |
| (exits non-zero on breaking) | Is there a **registered migration path** that makes a breaking change *allowed right now*? |
| — | Is the deprecation window set, and is the item retirable yet (`check_sunset_ready.py`)? |

`oasdiff` detects. The governor governs. Use both.

---

## §3. Consumer-driven contract testing (Pact)

`oasdiff`/`buf` diff the *provider's* spec. Pact comes at enforcement from the other side: each **consumer** records the requests it makes and the responses it expects as a **pact** (a contract), and the **provider** verifies it can satisfy every consumer's pact. This is the strongest possible signal because it is grounded in *actual consumer expectations*, not a guess about who reads what.

### 3.1 The Pact flow and how it maps to the registry

```text
Consumer test suite  ──generates──▶  pact file (consumer's expectations)
        │                                   │
        │                              published to
        ▼                                   ▼
   Pact Broker  ◀──────────────────  pact-broker publish
        │
   Provider CI  ──pact-provider-verifier──▶  runs each consumer pact against the real provider
        │
   can-i-deploy  ──▶  may this version deploy without breaking any consumer it has a pact with?
```

Mapping to the governor's registry:

| Pact concept | Registry field | Meaning |
|---|---|---|
| A consumer that has published a pact | `consumers[].id` with `type` (`internal`/`partner`/`sdk`) | A *known, verified* consumer — strongest discovery signal (see `consumer-discovery.md`). |
| Provider verification **passes** for a consumer | `changes[].consumer_status[id] = migrated` (when verifying the *new* contract) | The consumer's expectations are satisfied by the new provider — that consumer is effectively migrated. |
| Provider verification **fails** for a consumer | `consumer_status[id] = pending` / `in_progress` | The consumer still expects the old contract; not yet migrated. |
| `can-i-deploy` returns OK | Strong evidence the compatibility gate (Phase 2) should pass *for pacted consumers* | But the governor still gates on **all** registered consumers, including un-pacted mobile/partners. |

> **Pact verification is evidence, not the whole gate.** Pact only covers consumers that publish pacts. Mobile apps, partners using your published SDK, and unknown integrators usually do **not** publish pacts. So a green `can-i-deploy` proves the *pacted* consumers are safe; it does **not** discharge the governor's obligation toward `hard_to_migrate: true` consumers you cannot get a pact from. Treat Pact as a powerful input to `consumer_status`, and keep the governor's registry-wide gate above it.

### 3.2 Provider verification in CI

```bash
# Provider CI: verify the running provider against every consumer's pact in the broker.
pact-provider-verifier \
    --provider "users-api" \
    --provider-base-url "http://localhost:8080" \
    --pact-broker-base-url "$PACT_BROKER_URL" \
    --consumer-version-selectors '{"mainBranch": true}' \
    --provider-app-version "$GIT_SHA" \
    --publish-verification-results
```

`PACT_BROKER_URL` and any broker token are **environment/CI secrets** — never hardcode them, never commit them. Use the CI platform's secret store; this file uses placeholders only.

### 3.3 `can-i-deploy` as a release gate

```bash
# Before deploying the provider: would this version break any consumer it has a pact with?
pact-broker can-i-deploy \
    --pacticipant "users-api" \
    --version "$GIT_SHA" \
    --to-environment production
# Exits non-zero if any consumer in 'production' would be broken. Block the deploy on that.
```

This is the deploy-time analogue of the merge-time compatibility gate. Wire it as a required step before promotion to each environment.

### 3.4 Driving `consumer_status` from verification results

When you verify the **new** (post-change) contract against the broker, the per-consumer pass/fail maps directly onto registry migration status:

- Verification **passes** for consumer `C` against the new contract → `C` already tolerates the new shape → you may set `consumer_status[C] = migrated` (Phase 5 progress).
- Verification **fails** for `C` → `C` still depends on the old shape → keep `pending`/`in_progress`.

This is the cleanest, least-manual way to advance Phase 5 status for pacted internal consumers. Update the registry from verification output rather than by hand where you can — but **never** mark an *un-pacted* consumer `migrated` just because the broker is green; absence of a pact is not evidence of migration.

---

## §4. GraphQL & gRPC CI

REST is not the only protocol; Phase 6 wiring exists for all three. See `graphql-grpc-specifics.md` for the *classification* rules; this section is the *CI wiring*.

### 4.1 GraphQL — `graphql-inspector`

`graphql-inspector diff` compares two SDL documents and can fail on breaking changes. It understands the **nullability asymmetry** (output non-null→nullable is breaking; input nullable→non-null is breaking) that a naive text diff misses.

```bash
# Detector: fail the job on a breaking SDL change.
graphql-inspector diff "git:origin/main:schema.graphql" "schema.graphql" \
  --fail-on-breaking

# Governor pipeline: classify by policy and gate against the registry.
python3 scripts/diff_contract.py \
    --baseline .api-governor/baselines/catalog.graphql \
    --proposed schema.graphql \
    --protocol graphql \
  | python3 scripts/classify_changes.py \
    --registry .api-governor/contract-registry.json \
    --api catalog
```

> `graphql-inspector` is the detector; `classify_changes.py` adds consumer resolution and the migration-path check. A field marked `@deprecated` is *not* a breaking removal yet — the governor tracks its sunset; `graphql-inspector` alone will eventually flag the *removal* as breaking, which is exactly when `check_sunset_ready.py` must already say "go."

### 4.2 gRPC / protobuf — `buf breaking`

`buf breaking` checks protobuf compatibility against a baseline. Choose the **ruleset** deliberately (detailed in `graphql-grpc-specifics.md`):

| Ruleset | Guards against | Use when |
|---|---|---|
| `FILE` | Source-breaking changes (most strict) | Default for hand-written stubs / generated code consumers. |
| `PACKAGE` | Breaking changes scoped per package | Versioned-package strategy (`users.v1` → `users.v2`). |
| `WIRE` | Binary wire-format incompatibility (field number/type reuse) | The hard floor — never allow these. |
| `WIRE_JSON` | Wire **and** JSON-mapping incompatibility | Services exposing protobuf-over-JSON (e.g. gRPC-Gateway). |

```bash
# Detector: fail on wire-or-JSON-breaking proto changes against main.
buf breaking --against ".git#branch=main" --config '{"version":"v1","breaking":{"use":["WIRE_JSON"]}}'

# Governor pipeline.
python3 scripts/diff_contract.py \
    --baseline .api-governor/baselines/users.v1.proto \
    --proposed proto/users/v1/users.proto \
    --protocol grpc \
  | python3 scripts/classify_changes.py \
    --registry .api-governor/contract-registry.json \
    --api users
```

> **Field-number reuse is the canonical gRPC trap.** Removing a field and reusing its number for a new field is **wire-breaking** even though the old field "is gone" — the governor and `buf breaking --use WIRE` both block it; the fix is `reserved`. See `graphql-grpc-specifics.md` §2.

---

## §5. CI gate snippets (copy-paste)

These are runnable starting points. They contain **no secrets** — every credential is a placeholder pulling from the CI secret store. Adapt paths/API names to your repo.

### 5.1 GitHub Actions — compatibility gate (merge-blocking)

```yaml
# .github/workflows/api-contract-gate.yml
name: API Contract Gate
on:
  pull_request:
    paths:
      - "openapi.yaml"
      - "**/*.graphql"
      - "proto/**/*.proto"
      - ".api-governor/**"

jobs:
  compatibility-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0          # need history for the baseline diff

      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      # Optional detectors; the governor falls back to stdlib if absent.
      - name: Install oasdiff (optional detector)
        run: |
          curl -sSfL https://raw.githubusercontent.com/oasdiff/oasdiff/main/install.sh | sh -s || true

      - name: Detect & classify (compatibility gate)
        run: |
          set -euo pipefail
          python3 scripts/diff_contract.py \
              --baseline .api-governor/baselines/users.v1.yaml \
              --proposed openapi.yaml \
              --protocol rest \
            | python3 scripts/classify_changes.py \
              --registry .api-governor/contract-registry.json \
              --api users \
            | tee classification-report.json
          # The pipe's exit status is classify_changes.py's (pipefail). Non-zero = blocked.

      - name: Upload classification report
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: classification-report
          path: classification-report.json
```

> `set -euo pipefail` is essential: it makes the job exit with `classify_changes.py`'s exit code rather than `tee`'s. Without `pipefail`, a blocking `1` from the classifier would be swallowed by `tee`'s `0` and the gate would silently pass — the exact failure mode this skill exists to prevent.

### 5.2 Behavioral-hold (exit 3) handling

A behavioral change exits `3` until a human sign-off is recorded in the registry. Distinguish it from a hard block so reviewers know it is *approvable*, not *forbidden*:

```bash
set -uo pipefail
python3 scripts/diff_contract.py --baseline base.yaml --proposed openapi.yaml --protocol rest \
  | python3 scripts/classify_changes.py --registry .api-governor/contract-registry.json --api users
code=$?
case "$code" in
  0) echo "PASS: change is allowed." ;;
  1) echo "BLOCKED: breaking change with no registered migration path. Register a migration path (Phase 3)."; exit 1 ;;
  3) echo "HOLD: behavioral change needs human sign-off. Record approved_by in the registry, then re-run."; exit 1 ;;
  *) echo "ERROR: classifier failed unexpectedly (exit $code)."; exit "$code" ;;
esac
```

> In CI, exit `3` should still **fail the required check** (so the PR cannot merge), but the *message* tells the team the unblock path is "record sign-off in the registry", not "register a migration path". Recording sign-off (setting `approved_by` for the change) then makes the next run exit `0`. Do not let the job "succeed" on `3`.

### 5.3 Sunset gate (scheduled / pre-retirement)

The retirement gate runs when someone proposes deleting a deprecated item, and ideally on a schedule so a window that has elapsed with stragglers surfaces proactively.

```yaml
# .github/workflows/sunset-gate.yml
name: Sunset Gate
on:
  schedule:
    - cron: "0 6 * * 1"     # weekly Monday 06:00 UTC — surface ready/stuck retirements
  workflow_dispatch:         # manual trigger when a retirement PR is opened

jobs:
  sunset-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - name: Check sunset readiness
        run: |
          python3 scripts/check_sunset_ready.py \
              --registry .api-governor/contract-registry.json \
              --api users \
              --change chg-2026-01-rename-email
          # exit 0 => retirable; exit 1 => NOT ready (prints pending consumers and/or window-not-elapsed).
```

> For deterministic CI/eval runs, `check_sunset_ready.py` accepts `--today YYYY-MM-DD` to override the system clock. Use it in tests so a passing-or-failing verdict does not depend on the wall clock. In real CI, omit it and let it read the real date.

### 5.4 Generic shell (GitLab CI / Jenkins / any runner)

```yaml
# .gitlab-ci.yml (excerpt)
api-contract-gate:
  stage: test
  image: python:3.11-slim
  rules:
    - changes: ["openapi.yaml", "**/*.graphql", "proto/**/*.proto", ".api-governor/**"]
  script:
    - set -euo pipefail
    - python3 scripts/diff_contract.py
        --baseline .api-governor/baselines/users.v1.yaml
        --proposed openapi.yaml --protocol rest
      | python3 scripts/classify_changes.py
        --registry .api-governor/contract-registry.json --api users
  artifacts:
    when: always
    paths: [classification-report.json]
```

---

## §6. Composition principle restated — tool → gap table

Every external tool below is something you **call**, not something you **rebuild**. The right-hand column is the layer the governor adds on top — the reason this skill is not "another oasdiff wrapper."

| Existing tool | What it does well | The gap the governor fills on top |
|---|---|---|
| **`oasdiff`** | Structural + breaking diff of two OpenAPI docs; exits non-zero on breaking. | Policy classification (`additive`/`behavioral`/`breaking` with context modifiers), **named-consumer resolution** from the registry, the **registered-migration-path** escape hatch, and the deprecation/sunset lifecycle `oasdiff` knows nothing about. |
| **`openapi-diff`** | Human-readable OpenAPI change reports. | Same as above — turns a *report* into a *gated, stateful verdict*. |
| **`buf breaking`** | Protobuf wire/source compatibility checks with selectable rulesets. | Cross-protocol policy parity, consumer tracking, `reserved`-vs-reuse guidance, and the sunset gate for retiring reserved fields. |
| **`graphql-inspector`** | SDL diff that understands nullability asymmetry; `--fail-on-breaking`. | Consumer resolution, `@deprecated`→sunset tracking across releases, and gating that allows a deprecated-but-not-yet-removed field through while blocking its premature removal. |
| **Pact / CDC + broker** | Consumer-grounded provider verification; `can-i-deploy`. | Coverage for **un-pacted** consumers (mobile, partners, SDK users), the registry as a *superset* of pacted consumers, and the deprecation-window/sunset enforcement Pact does not model. Pact feeds `consumer_status`; the governor gates on the whole consumer set. |
| **CI platform (Actions/GitLab/Jenkins)** | Runs jobs, blocks merges on required checks, stores secrets. | The *content* of the check: which detector to run, how to read its output, and the deterministic exit-code policy that makes the merge-block meaningful. |

> **The one-sentence test.** If a vendor SaaS or a point tool already answers "is this allowed to merge, who does it affect, and may the deprecated thing retire yet, with state held in *my* repo across releases?" — you do not need the governor. None of the tools above answer all of that, which is precisely the composed layer Phase 6 wires in.

---

## §7. Worked example — CI blocks a PR introducing a breaking rename

**Scenario.** An engineer opens a PR renaming the response field `email` → `email_address` on `GET /v1/users` (the canonical breaking case). The repo has the `API Contract Gate` workflow from §5.1 and a registry listing three consumers: `billing-svc` (internal), `partner-acme` (partner), `mobile-ios` (mobile, `hard_to_migrate: true`). **No** migration path is registered for this change yet.

**What CI does, step by step:**

1. The PR touches `openapi.yaml`, so the `paths:` filter triggers the `compatibility-gate` job.
2. `diff_contract.py` (preferring `oasdiff` if installed, else stdlib) emits two deltas — a `removed` `email` (response) and an `added` `email_address` (response).
3. `classify_changes.py` reads the registry, looks up the catalog, and classifies:
   - remove `email` (response) → **`breaking`** (no tolerant-reader proof; `mobile-ios` cannot be downgraded),
   - add `email_address` (response) → `additive`,
   - overall severity = **`breaking`**, affected consumers = `[billing-svc, partner-acme, mobile-ios]`.
4. It checks the registry for a registered migration path for this change. **None.** → **exit `1`**.
5. Because the job uses `set -euo pipefail`, the pipe's exit status is `1`. The required check **fails**. GitHub blocks the merge.
6. The `classification-report.json` artifact (uploaded `if: always()`) shows the named consumers and the reason, so the engineer sees exactly why and who is affected — not a generic "build failed."

**The honest CI verdict the engineer sees:**

> ❌ **MERGE BLOCKED** — breaking change to `GET /v1/users` (removed response field `email`). Affects `billing-svc`, `partner-acme`, `mobile-ios`. No migration path registered. Unblock by registering a migration path (Phase 3): add `email_address` alongside `email`, mark `email` deprecated with a `Sunset` date sized for a mobile consumer (≥180d), and set the three consumers to `pending`. Re-run the gate after registering — it will then exit `0`.

**How it gets unblocked (and why that is correct):** the engineer follows Phase 3 — keeps `email` *and* adds `email_address`, annotates `email` with `deprecated: true` + `x-sunset: 2026-12-23`, and registers the migration path + the three `pending` consumers in `contract-registry.json`. On the next CI run, `classify_changes.py` sees the registered migration path for a `breaking` change → **exit `0`** → the gate passes. The change ships *additively* with the old field intact; `check_sunset_ready.py` will refuse to let anyone delete `email` until all three consumers report `migrated` and `2026-12-23` has passed.

> Note the property this preserves: the merge was never unblocked by editing the CI config, adding `|| true`, or arguing in the PR. The *only* path from exit `1` to exit `0` was registering real state. That is the difference between a gate and a lint warning — and it is what keeps the governor from degrading into "run oasdiff and lecture you."
