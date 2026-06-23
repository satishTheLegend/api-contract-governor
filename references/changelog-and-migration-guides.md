# Changelog & Migration Guides

> **Role of this file.** This is the **authoring layer** of the lifecycle. By the time you load it you have already classified a change (Phase 1), passed the compatibility gate (Phase 2), and chosen a versioning + deprecation strategy with a concrete `sunset_at` (Phase 3). This file gives you the **templates and worked examples** to produce the four consumer-facing artifacts of **Phase 4 (Producer Implementation)** and **Phase 5 (Consumer Migration Orchestration)**:
> 1. a **changelog entry** (the permanent public record of what changed),
> 2. a **migration guide** (how a consumer dev moves from old → new),
> 3. **per-consumer tickets** (the trackable work items the registry mirrors), and
> 4. the **deprecation notice** (human message + machine headers).
>
> **Load this file when:** you are writing what consumers will read — a changelog entry, a migration guide, a deprecation notice, or per-consumer migration tickets. Typically Phase 4–5, but also Phase 7 (the *removal* changelog entry when a sunset gate finally passes).
>
> **Non-negotiable (Golden Rules 10, 12, 14):** Every breaking change gets a **concrete absolute sunset date** — never "later," never "a future release." Deprecation must be **signaled to consumers**, not silent. **Additive changes still get a changelog note** — nothing ships invisibly. Every artifact here must name the **action required** and the **affected consumers**. An artifact that omits the sunset date, the before/after, or the action is incomplete and must not ship.

---

## §0. Which artifacts does this change need?

Not every change needs all four artifacts. Drive off the severity you computed in `references/change-classification-rules.md`.

| Severity | Changelog entry | Migration guide | Per-consumer tickets | Deprecation notice (headers + message) |
|---|---|---|---|---|
| `additive` | **Yes** — one `Added` line. | No. | No. | No. |
| `behavioral` (signed off) | **Yes** — `Changed`, with the semantic shift spelled out. | **Yes if** a consumer must adapt (e.g. re-tune pagination). Often "no code change required, verify behavior." | Optional — tickets only for consumers known to depend on the old semantics. | No (nothing is being retired) — but call out the behavior change prominently. |
| `breaking` | **Yes** — `Deprecated` now, `Removed` at sunset. | **Yes** — mandatory. | **Yes** — one per affected consumer in the registry. | **Yes** — `Deprecation`/`Sunset` headers + `@deprecated`/`reserved` + human notice. |

> **The single most common failure** is producing a migration guide that describes the new shape but never states the **deadline** and the **exact action**. A consumer dev who reads your guide must finish knowing: *what changed, when my old code stops working, and the one thing I have to do.* If those three are not unmissable, rewrite it.

---

## §1. Changelog entry template

Use [Keep a Changelog](https://keepachangelog.com) categories — `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, `Security` — but extend each breaking/deprecating entry with the governance metadata the registry tracks, so the changelog and `contract-registry.json` never disagree.

### 1.1 File location & ordering

- One `CHANGELOG.md` per API, next to its spec (e.g. `apis/users/CHANGELOG.md`), or a single root changelog with an `## API: users` section per API.
- Reverse-chronological: newest version on top. Never edit a released entry except to append a "Removed" line when its sunset finally fires.
- An `## [Unreleased]` section accumulates entries until you cut a version.

### 1.2 The skeleton

```markdown
# Changelog — `users` API

All notable changes to the **users** API contract. Format: Keep a Changelog.
Severity and consumer impact follow the API Contract Governor classification.

## [Unreleased]

## [v1.4.0] — 2026-01-15

### Deprecated
- **`email` field** on `GET /v1/users` (response).
  - **Severity:** breaking (scheduled removal).
  - **Replacement:** `email_address` (same value, additive — already live in this release).
  - **Affected operations:** `GET /v1/users`, `GET /v1/users/{id}`.
  - **Affected consumers:** `billing-svc` (internal), `partner-acme` (partner), `mobile-ios` (mobile, hard-to-migrate).
  - **Deprecated at:** 2026-01-15  **·  Sunset at:** 2026-07-15 (absolute).
  - **Change id:** `chg-2026-01-rename-email`  ·  **Migration guide:** `docs/migrations/2026-01-rename-email.md`
  - **Signaling:** `Deprecation` + `Sunset` headers on the affected operations; `deprecated: true` + `x-sunset: 2026-07-15` in the spec.

### Added
- **`email_address` field** on `GET /v1/users` (response). Additive; tolerant readers unaffected.
```

### 1.3 Required fields for any breaking/deprecating entry

An entry that is missing any of these is **not done**:

| Field | Why it is mandatory |
|---|---|
| **Severity** | The reader must know if this can break them. Mirror the classifier verdict. |
| **Affected operations** | Lets a consumer dev check "do I call that?" in seconds. |
| **Affected consumers** | Named ids (Golden Rule 8) — never "some downstream services." |
| **Deprecated at / Sunset at** | Absolute dates (Golden Rule 10). Sunset date is the hard deadline. |
| **Replacement / migration path** | What to use instead. A deprecation with no replacement is a dead end. |
| **Change id** | The `chg-...` id ties the entry to the registry change record and the migration guide. |
| **Signaling** | States *how* consumers are warned (headers, `@deprecated`, `reserved`). |

### 1.4 The two-phase changelog rhythm for breaking changes

A breaking change appears in the changelog **twice**, six (or more) months apart:

1. **At deprecation (Phase 4):** under `### Deprecated`, with the sunset date. The replacement ships in the same release under `### Added`.
2. **At retirement (Phase 7):** under `### Removed`, **only after `check_sunset_ready.py` exits 0.** This entry records who confirmed migration and that the window elapsed.

```markdown
## [v2.0.0] — 2026-07-20

### Removed
- **`email` field** on `GET /v1/users` (response). Deprecated 2026-01-15, sunset 2026-07-15.
  - **Change id:** `chg-2026-01-rename-email`
  - **Sunset gate:** passed 2026-07-20 — all consumers `migrated` (billing-svc 2026-02, partner-acme 2026-05, mobile-ios 2026-07-12), `today >= sunset_at`.
  - **Replacement:** `email_address` (live since v1.4.0).
```

> **Never** write a `Removed` entry for an item whose `check_sunset_ready.py` has not passed. The `Removed` changelog entry and the registry `state: retired` transition happen together, gated by the script (Golden Rule 3).

---

## §2. Migration guide template

Audience: a **consumer developer** who has never seen your registry and just wants to keep their integration working. Optimize for "skim in 60 seconds, act in 10 minutes."

### 2.1 Required sections (in order)

```markdown
# Migration: <one-line summary> (<change id>)

> **TL;DR** — <one sentence: what to change> by **<SUNSET DATE>**, or `<operation>` will break.

## What changed
<Plain-language description. Name the operation(s) and field(s).>

| Aspect | Before | After |
|---|---|---|
| <field/behavior> | `<old>` | `<new>` |

## Why
<One short paragraph. Honest reason — clarity, consistency, a bug, a new capability.>

## Timeline
- **Deprecated:** <deprecated_at>  (new + old both work)
- **Sunset (old removed):** <sunset_at>  ← **hard deadline**
- After sunset, requests/responses using the old shape will <exact failure mode: 404 / 400 / missing field>.

## Action required
1. <The one essential change, with a code diff.>
2. <Verification step — how to confirm you're migrated.>

## Before / after
### Old (deprecated)
<curl + one client language, current code>
### New
<curl + one client language, migrated code>

## How to tell if you're affected
<grep / log query / header check the consumer can run.>

## Fallback / rollback
<If the new path fails, what to do. For breaking renames there is usually no fallback after sunset — say so.>

## Need help?
<contact / channel / issue link>
```

### 2.2 Rules for a guide that actually works

1. **Lead with the deadline and the action.** The `TL;DR` and `Timeline` come before the prose. A dev who reads only the first screen must already know what to do and by when.
2. **Show real before/after code, not descriptions.** At minimum `curl` plus **one** client language the consumer uses. A diff (`-`/`+`) beats two full blocks.
3. **State the exact failure mode at sunset.** "The field will be `null`" vs "the endpoint will 404" vs "the request will 400" — these need different consumer fixes.
4. **Make "am I affected?" runnable.** Give a grep, a log filter, or a header to look for. Don't make the consumer reverse-engineer it.
5. **One guide per change id.** Don't bundle three breaking changes into one guide — consumers may be affected by only one, and bundling hides deadlines.
6. **Date it and version it.** Top of the guide: change id, deprecated_at, sunset_at. These must match the registry change record and the changelog entry verbatim.

---

## §3. Per-consumer ticket template

Phase 5 turns the abstract migration guide into **tracked work**, one item per consumer in `registry.apis[].consumers[]` that the change touches. Each ticket maps 1:1 to a `consumer_status[consumer_id]` entry in the change record (`pending` → `in_progress` → `migrated`).

### 3.1 Template

```markdown
**Title:** [API migration] <consumer id> — migrate off `<old>` before <sunset_at>

**Change id:** chg-2026-01-rename-email
**API / version:** users / v1 → v2
**Severity:** breaking
**Consumer:** mobile-ios (type: mobile, hard_to_migrate: true)
**Affected operations:** GET /v1/users, GET /v1/users/{id}
**Migration guide:** docs/migrations/2026-01-rename-email.md

**Exact change for this consumer:**
- Read `email_address` instead of `email` from the `GET /v1/users` response.
- The `email` field is present until 2026-07-15, then removed.

**Deadline (hard):** 2026-07-15 (sunset_at)
**Verification step:** parse `email_address`; confirm no code path reads `email`.
Run the consumer's contract test against the v2 baseline (`oasdiff`/Pact verify).

**Status:** pending   <!-- pending | in_progress | migrated -->
**Registry field:** apis[users].changes[chg-2026-01-rename-email].consumer_status["mobile-ios"]
```

### 3.2 Rules

1. **One ticket per consumer, one status field per consumer.** The registry's `consumer_status` map is the source of truth; the ticket mirrors it. When a ticket closes, transition the registry field — that transition is what the sunset gate reads (Golden Rule 4).
2. **Carry `type` and `hard_to_migrate` onto the ticket.** A `mobile`/`sdk` consumer can't be force-upgraded; its deadline drives the *whole* change's earliest possible sunset.
3. **Deadline = the change's `sunset_at`.** Every ticket for a change shares the same absolute deadline. If one consumer cannot make it, you extend the window (recorded in the registry per `references/deprecation-and-sunset-policy.md`) — you do not move one ticket's deadline alone.
4. **Verification is part of "done."** A ticket is `migrated` only when the consumer's contract test passes against the new baseline — not when someone says "should be fine." This is what makes the `migrated` status trustworthy enough to gate retirement on.

---

## §4. Deprecation notice (human message + machine headers)

Deprecation must be signaled in **both** registers: a machine-readable signal a client can detect programmatically, and a human-readable message a developer will actually read.

### 4.1 Machine signals by protocol

| Protocol | Where | Signal | Example |
|---|---|---|---|
| REST (runtime) | Response headers | `Deprecation` + `Sunset` (RFC 8594) + `Link rel="deprecation"` | see below |
| REST (spec) | OpenAPI | `deprecated: true` on the operation/parameter; `x-sunset` vendor ext | see below |
| GraphQL | SDL | `@deprecated(reason: "...")` on field/enum value | `email: String @deprecated(reason: "Use emailAddress. Removed 2026-07-15.")` |
| gRPC / protobuf | `.proto` | `[deprecated = true]` field option; `reserved` for removed numbers/names | see `references/graphql-grpc-specifics.md` |

**REST runtime headers (RFC 8594):**

```http
HTTP/1.1 200 OK
Deprecation: Wed, 15 Jan 2026 00:00:00 GMT
Sunset: Wed, 15 Jul 2026 00:00:00 GMT
Link: <https://docs.example.com/migrations/2026-01-rename-email>; rel="deprecation"; type="text/html"
Warning: 299 - "Field 'email' is deprecated; use 'email_address'. Removed after 2026-07-15."
```

- `Deprecation` may be the literal `true` or an HTTP-date; an HTTP-date (the `deprecated_at`) is more useful.
- `Sunset` is an HTTP-date and **must** equal the registry `sunset_at`.
- `Link rel="deprecation"` points at the migration guide.

**OpenAPI annotation:**

```yaml
paths:
  /v1/users:
    get:
      responses:
        '200':
          content:
            application/json:
              schema:
                properties:
                  email:
                    type: string
                    deprecated: true
                    x-sunset: '2026-07-15'
                    description: 'DEPRECATED — use email_address. Removed after 2026-07-15. See migration chg-2026-01-rename-email.'
                  email_address:
                    type: string
```

### 4.2 Human notice (changelog / dashboard / email blast)

```text
Subject: [Action required by 2026-07-15] `email` field is deprecated on GET /v1/users

What: The `email` field in the users API response is deprecated. Use `email_address`
      (same value, available now).
When: Deprecated 2026-01-15. Removed (sunset) 2026-07-15 — after that, `email` is gone.
Action: Read `email_address` instead of `email`. Migration guide:
        https://docs.example.com/migrations/2026-01-rename-email
Affected: anyone calling GET /v1/users or GET /v1/users/{id} that reads `email`.
```

### 4.3 Rules

1. **`Sunset` header date == `x-sunset` == registry `sunset_at` == changelog date == migration-guide date.** One absolute date, repeated identically everywhere. A mismatch is a bug — reconcile through the registry (Golden Rule 4).
2. **Never deprecate silently.** A `deprecated: true` in the spec with no `Sunset` header and no notice is not signaling — it's hiding. All three registers (spec annotation, runtime header, human notice) for a breaking deprecation.
3. **The notice must name the replacement.** Deprecating without a successor is a removal in disguise — and removals go through the sunset gate, not a deprecation notice.

---

## §5. Worked examples

### 5.1 REST field rename — full artifact set (`email` → `email_address`)

**Context.** Public REST `users` API. `GET /v1/users` and `GET /v1/users/{id}` return `email`. We are renaming to `email_address`. Classifier verdict (from `references/change-classification-rules.md`): **breaking** (remove `email`) + additive (add `email_address`), overall **breaking**, affected consumers `billing-svc`, `partner-acme`, `mobile-ios`. Strategy (Phase 3): parallel field — ship `email_address` now, deprecate `email`, sunset in **180 days** (mobile consumer drives the long window). `deprecated_at: 2026-01-15`, `sunset_at: 2026-07-15`, change id `chg-2026-01-rename-email`.

**(a) Changelog entry** — exactly §1.2 above (the `[v1.4.0]` block) at deprecation, then the `[v2.0.0]` `### Removed` block at retirement.

**(b) Migration guide:**

```markdown
# Migration: `email` → `email_address` on GET /v1/users (chg-2026-01-rename-email)

> **TL;DR** — Read `email_address` instead of `email` by **2026-07-15**, or the field your code reads will disappear.

## What changed
The users API now returns the user's email as `email_address`. The old `email`
field is deprecated and will be removed.

| Aspect | Before | After |
|---|---|---|
| Field name | `email` | `email_address` |
| Operations | `GET /v1/users`, `GET /v1/users/{id}` | same |
| Value | identical | identical |

## Why
We are aligning field names across the API; the standalone `email` was inconsistent
with `billing_address`, `shipping_address`, etc.

## Timeline
- **Deprecated:** 2026-01-15  (both `email` and `email_address` are returned)
- **Sunset (old removed):** 2026-07-15  ← **hard deadline**
- After 2026-07-15, the `email` key is **absent** from the response. Code that reads
  `response["email"]` will get `null`/`undefined` (not an error) — fail silently. Migrate before then.

## Action required
1. Replace reads of `email` with `email_address`:
   ```diff
   - user_email = response["email"]
   + user_email = response["email_address"]
   ```
2. Verify: search your codebase for `["email"]` / `.email` against this response and confirm none remain.

## Before / after
### Old (deprecated)
```bash
curl https://api.example.com/v1/users/42
# { "id": 42, "email": "ada@example.com", "email_address": "ada@example.com" }
```
```python
resp = client.get_user(42)
print(resp["email"])          # deprecated
```
### New
```python
resp = client.get_user(42)
print(resp["email_address"])  # use this
```

## How to tell if you're affected
```bash
grep -rnE '\bemail\b' src/ | grep -v email_address
```
Any hit that reads the API response's `email` key is affected.

## Fallback / rollback
Until 2026-07-15 both fields are present, so you can migrate and roll back freely.
**After** 2026-07-15 there is no fallback — `email` is gone. Do not wait.

## Need help?
#api-platform on Slack, or file an issue tagged `migration:chg-2026-01-rename-email`.
```

**(c) Per-consumer tickets** — three, one each for `billing-svc`, `partner-acme`, `mobile-ios`, using the §3.1 template, all with deadline `2026-07-15`, each mirrored to `changes["chg-2026-01-rename-email"].consumer_status[<id>] = "pending"`.

**(d) Deprecation notice** — the §4.1 REST headers on both operations + the OpenAPI `deprecated: true` / `x-sunset: 2026-07-15` annotation + the §4.2 human notice.

**(e) Sunset (Phase 7).** On 2026-07-16 someone proposes deleting `email`. `check_sunset_ready.py --change chg-2026-01-rename-email` reads `consumer_status`: if all three are `migrated` **and** `today >= 2026-07-15` → exit 0 → write the `[v2.0.0] ### Removed` changelog entry and transition the change to `retired`. If `mobile-ios` is still `pending` → exit 1 → retirement refused; the only honest options are chase `mobile-ios` or extend `sunset_at` (recorded in the registry). The changelog `### Removed` entry is never written while the gate fails.

### 5.2 The same rename in GraphQL

GraphQL has no URI versions — you evolve in place with `@deprecated` (see `references/versioning-strategies.md` §GraphQL). The artifacts shift accordingly.

**Schema change (additive + deprecation, never a `/v2`):**

```graphql
type User {
  id: ID!
  email: String @deprecated(reason: "Use emailAddress. Removed after 2026-07-15. See chg-2026-01-rename-email.")
  emailAddress: String
}
```

**Changelog entry** — same structure as §1.2, but operations are GraphQL paths:

```markdown
## [2026-01-15] users schema

### Deprecated
- **`User.email`** — use `User.emailAddress`.
  - **Severity:** breaking (scheduled removal).  **Replacement:** `User.emailAddress` (live now).
  - **Affected operations:** any selection set requesting `User.email` (e.g. `query { user { email } }`).
  - **Affected consumers:** resolve via `references/consumer-discovery.md` (GraphQL operation-name grep).
  - **Deprecated at:** 2026-01-15  ·  **Sunset at:** 2026-07-15  ·  **Change id:** `chg-2026-01-rename-email`
  - **Signaling:** `@deprecated(reason:)` in SDL — surfaced in introspection, GraphiQL, and codegen warnings.
```

**Migration guide before/after:**

```graphql
# Old (deprecated)
query { user(id: 42) { email } }

# New
query { user(id: 42) { emailAddress } }
```

**Key GraphQL differences in the artifacts:**
- The deprecation **signal is `@deprecated`**, surfaced automatically in introspection and codegen — but you still write the human notice and per-consumer tickets; introspection warnings alone don't track migration status.
- There is **no runtime `Sunset` header** for the field in spec-first GraphQL; the absolute sunset date lives in the `reason` string, the changelog, and the registry. State it in all three.
- "Affected consumers" are resolved by **which operations select `User.email`** (grep operation documents / persisted queries), not by an endpoint path. A consumer that never selects `email` is unaffected even though the type changed — note that in its (absent) ticket.

---

## §6. Tone & completeness checklist

Run this before any consumer-facing artifact ships. A "no" anywhere = not done.

### Changelog entry
- [ ] Categorized (`Added` / `Changed` / `Deprecated` / `Removed`)?
- [ ] Severity stated, matching the classifier verdict?
- [ ] Affected operations **and** named consumers listed (not "some services")?
- [ ] Absolute `deprecated_at` **and** `sunset_at` present (never "later")?
- [ ] Replacement / migration path named?
- [ ] Change id present and matching the registry + migration guide?
- [ ] For removals: only written **after** `check_sunset_ready.py` exited 0?

### Migration guide
- [ ] `TL;DR` states the action **and** the deadline in one sentence?
- [ ] Before/after shown as real **code** (curl + one client lang), ideally a diff?
- [ ] Exact failure mode at sunset stated (404 / 400 / null field)?
- [ ] A runnable "am I affected?" check included?
- [ ] One change id per guide (no bundling)?
- [ ] Dates match the changelog and registry verbatim?

### Per-consumer tickets
- [ ] One ticket per affected consumer, each mapped to a `consumer_status` field?
- [ ] Deadline == the change's `sunset_at` on every ticket?
- [ ] Consumer `type` / `hard_to_migrate` carried onto the ticket?
- [ ] Verification step = a real contract-test pass, not "should be fine"?

### Deprecation notice
- [ ] Machine signal present (headers + `deprecated`/`@deprecated`/`reserved`)?
- [ ] Human notice present and naming the replacement?
- [ ] `Sunset` date == `x-sunset` == registry `sunset_at` == changelog == guide (one date, everywhere)?
- [ ] Not silent — at least spec annotation **and** human notice for a breaking deprecation?

> **The discipline.** These artifacts are not paperwork — they are the *interface* between the gate that blocked the change and the consumers who must act before the sunset gate will let it retire. A vague guide produces stalled `pending` tickets, which (correctly) keep `check_sunset_ready.py` red forever. Clear artifacts are how the migration actually finishes. Always name the action, always show before/after, never omit the sunset date.
