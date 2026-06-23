# Deprecation & Sunset Policy

> **Load this when:** you have reached **Phase 3 (Versioning & Deprecation Strategy)** or **Phase 7 (Sunset Gate)** of the lifecycle — i.e. a breaking change passed the compatibility gate and now needs a deprecation window + sunset date, OR someone is proposing to retire a previously-deprecated item.
>
> **What this file gives you:** the window-length policy (how long deprecation must last, by consumer type), the exact machine-readable signals to emit (RFC 8594 headers, OpenAPI `deprecated`/`x-sunset`, GraphQL `@deprecated`, proto `reserved`), the precise sunset-gate predicate that `scripts/check_sunset_ready.py` enforces, the decision matrix for the four (window × migration) states, the extension policy, and three end-to-end worked examples.
>
> **Non-negotiable up front:** A deprecation without a concrete **absolute** sunset date is not a deprecation — it is a wish. Every deprecated item recorded in the registry MUST carry both `deprecated_at` and `sunset_at` as ISO-8601 dates. "Soon", "next quarter", "TBD" are policy violations (Golden Rule 10).

---

## §1 — Deprecation window policy (minimum durations)

The **deprecation window** is the time between announcing a change (`deprecated_at`) and the earliest legal retirement (`sunset_at`). It exists so every consumer has a realistic chance to migrate before the old behavior disappears.

The window length is governed by the **hardest-to-migrate consumer** that uses the affected operation — not the average, not the producer's convenience. A single mobile consumer drags the whole window up to the mobile floor.

| Consumer type | Minimum window | Why this floor | Registry `type` value |
|---|---|---|---|
| Internal service (same team, you control deploys) | **30 days** | Fast redeploy, shared on-call, can coordinate directly. Still need a sprint of lead time. | `internal` |
| Internal service (different team / different repo) | **60 days** | Cross-team prioritization, separate backlogs and release trains. | `internal` |
| Published SDK / client library | **90 days** | Consumers pin versions; you must cut a new SDK release AND wait for adoption. | `sdk` |
| External partner (B2B, contractual) | **90 days minimum**; honor contract SLA if longer | Partners have change-management processes, sometimes legal/contractual notice clauses. **Check the contract — it may mandate 180d+.** | `partner` |
| Public/open API (unknown consumers) | **180 days** | You cannot contact most consumers; long tail of integrations you've never heard of. | `partner` (public) |
| Mobile app (cannot force-upgrade installed base) | **180 days floor, 365 days recommended** | Old app versions live in the wild for months/years. Users do not upgrade on demand; some never do. Treat as the hardest case. | `mobile` |

### Window-selection algorithm

```
window_floor = max(
  per-type minimum for every DISTINCT consumer type
  that uses any operation affected by this change
)
if any affected consumer has hard_to_migrate == true:
    window_floor = max(window_floor, 180 days)   # mobile / unupgradeable clients
if a partner contract specifies a longer notice period:
    window_floor = max(window_floor, contractual_notice)
sunset_at = deprecated_at + window_floor          # NEVER shorter; longer is fine
```

> **Worked window pick:** A change to `GET /v1/users` touches `billing-svc` (internal, other team → 60d), `partner-acme` (partner → 90d), and `mobile-ios` (mobile, `hard_to_migrate:true` → 180d floor). `window_floor = max(60, 90, 180) = 180 days`. If `deprecated_at = 2026-01-01`, then `sunset_at = 2026-06-30` (181 days; round up to a clean date, never down).

### Window-length rules

1. Round **up** to a clean date (start of a week/month) — never round down below the floor.
2. The floor is a **minimum**, not a target. When migration effort is high or consumers are slow historically, extend before you announce, not after.
3. Document the chosen window length AND its justification in the registry `change.notes`. A reviewer must be able to see *why* 180 days and not 90.
4. The clock starts at `deprecated_at` = the moment the deprecation is **actually signaled to consumers** (headers shipped / changelog published), not the moment you decided internally. Backdating `deprecated_at` to shorten the window is a policy violation.

---

## §2 — Signaling deprecation (the machine-readable contract)

Deprecation MUST be signaled in two channels: **machine-readable** (so tooling and SDKs can warn automatically) and **human-readable** (changelog + migration guide, see `references/changelog-and-migration-guides.md`). Silent deprecation is forbidden (Golden Rule 12). This section covers the machine signals per protocol.

### 2.1 REST / HTTP — RFC 8594 + RFC 9745 headers

Emit on every response from a deprecated operation:

```http
HTTP/1.1 200 OK
Deprecation: @1735689600
Sunset: Tue, 30 Jun 2026 23:59:59 GMT
Link: <https://api.example.com/docs/migrations/users-email-rename>; rel="deprecation"; type="text/html"
Link: <https://api.example.com/docs/migrations/users-email-rename>; rel="sunset"; type="text/html"
Warning: 299 - "Field 'email' is deprecated; use 'email_address'. Removal 2026-06-30."
```

| Header | RFC | Format | Meaning |
|---|---|---|---|
| `Deprecation` | RFC 9745 | `@<unix-seconds>` (the deprecation date) **or** the literal `true` | Marks the resource/feature deprecated. The IETF spec dropped the boolean `true`; the timestamp form `@<epoch>` is preferred. Many clients still accept `true` — emit the timestamp, accept both on the read side. |
| `Sunset` | RFC 8594 | HTTP-date (RFC 7231 / IMF-fixdate) | The instant after which the resource is expected to be unavailable. This is the machine form of `sunset_at`. |
| `Link; rel="deprecation"` | RFC 8594 | URI | Points to the migration documentation. |
| `Link; rel="sunset"` | RFC 8594 | URI | Points to the sunset/retirement notice. |
| `Warning: 299` | RFC 7234 | text | Human-facing notice surfaced in logs/clients. (Deprecated header in newer specs but still widely consumed; optional.) |

**Critical correctness notes:**
- `Sunset` MUST be a valid HTTP-date in **GMT**. `Tue, 30 Jun 2026 23:59:59 GMT` — not ISO-8601, not local time. The registry stores ISO-8601 (`2026-06-30`); convert at the edge.
- `Deprecation`'s `@epoch` and `Sunset` describe two different instants: `Deprecation` = when it became deprecated (≈ `deprecated_at`), `Sunset` = when it disappears (= `sunset_at`). Do not confuse them.
- Headers are advisory to clients; they do NOT replace the gate. The sunset gate (`check_sunset_ready.py`) is what actually decides if retirement is legal — see §3.

### 2.2 OpenAPI spec annotations

Mark the deprecated operation/parameter/schema field and attach the sunset date as a vendor extension so it is visible in generated docs and SDKs:

```yaml
paths:
  /v1/users:
    get:
      operationId: getUsers
      deprecated: true            # standard OpenAPI flag
      x-sunset: "2026-06-30"      # vendor extension; mirrors registry sunset_at
      x-deprecated-at: "2026-01-01"
      x-replacement: "GET /v2/users"
      x-migration-guide: "https://api.example.com/docs/migrations/users-email-rename"
components:
  schemas:
    User:
      properties:
        email:
          type: string
          deprecated: true        # field-level deprecation (OpenAPI 3.x)
          description: "DEPRECATED 2026-01-01, removed 2026-06-30. Use email_address."
        email_address:
          type: string
```

> `deprecated: true` is standard OpenAPI 3.x at the operation, parameter, header, and (3.x) schema-property level. `x-sunset`, `x-deprecated-at`, `x-replacement` are vendor extensions — adopt them as a house convention and keep them in lockstep with the registry. Tools like `oasdiff` and several SDK generators surface `x-sunset` automatically.

### 2.3 GraphQL SDL — `@deprecated`

GraphQL has no versions; deprecation is the primary evolution tool. Use the built-in directive with a `reason` that names the replacement AND the sunset date:

```graphql
type User {
  email: String
    @deprecated(reason: "Use `emailAddress`. Field removed on 2026-06-30. See https://.../migrations/users-email-rename")
  emailAddress: String
}

# Enum values and input fields are also deprecable (GraphQL Oct-2021 spec onward):
enum SortOrder {
  ASC
  DESC
  RANDOM @deprecated(reason: "Non-deterministic; removed 2026-06-30.")
}
```

- `@deprecated` is valid on **fields**, **enum values**, **arguments**, and **input fields** (the latter two per the 2021+ spec). Tools like `graphql-inspector` read it.
- A deprecated field **stays in the schema and stays functional** through the entire window — `@deprecated` does not stop it working, it only warns. Removal happens at sunset, gated by §3.
- There is no header channel; the `reason` string IS the consumer-facing signal, plus the changelog. Always put the absolute sunset date in `reason`.

### 2.4 protobuf / gRPC — `deprecated` option + `reserved`

Two distinct mechanisms with different jobs:

```protobuf
message User {
  // 1. Mark deprecated DURING the window (still on the wire, still works):
  string email = 2 [deprecated = true];
  string email_address = 4;

  // 2. At sunset (Phase 7), REMOVE the field and RESERVE its number AND name
  //    so the number/name can never be reused (reuse = silent wire corruption):
  reserved 2;
  reserved "email";
}

service UserService {
  rpc GetUser(GetUserRequest) returns (User) {
    option deprecated = true;     // RPC-level deprecation
  }
}
```

- `[deprecated = true]` (field) and `option deprecated = true` (RPC/message/enum/service) are standard proto2/proto3 options. Code generators emit `@Deprecated`/`Obsolete`/`# Deprecated` annotations so consumers see compiler warnings.
- **`reserved` is the sunset-time action, not the deprecation-time action.** During the window the field stays with `deprecated = true`. When you actually retire it (gate passed), you delete the field and add `reserved <number>;` and `reserved "<name>";`. **Reserving the field number is mandatory** — field numbers are wire identity; reusing a number silently mis-decodes old clients' data into the new field. See `references/graphql-grpc-specifics.md` §2.
- `buf` can enforce that removed fields are reserved (`buf lint` / `buf breaking`) — wire this into CI (`references/contract-testing-integration.md` §4).

### 2.5 Signal completeness checklist (Phase 4 exit)

Before declaring a deprecation signaled, confirm ALL applicable:

- [ ] Machine signal present in the live response/spec (`Sunset` header / `deprecated:true` + `x-sunset` / `@deprecated(reason)` / `[deprecated=true]`).
- [ ] The signal names the **replacement** (new field/endpoint/version).
- [ ] The signal carries the **absolute sunset date**.
- [ ] A migration guide URL is linked.
- [ ] `deprecated_at` and `sunset_at` written to the registry `change` entry.
- [ ] Changelog `Deprecated` entry published (`references/changelog-and-migration-guides.md`).
- [ ] Affected consumers set to `pending` in `change.consumer_status`.

---

## §3 — The sunset gate (definition of done for retirement)

This is the Phase 7 exit gate and the second of the skill's two load-bearing gates. It is enforced deterministically by `scripts/check_sunset_ready.py`. **Prose does not override its exit code** (Golden Rule 13).

### The predicate

A deprecated item is **retirable** if and only if **BOTH** conditions hold:

```
ready_to_retire(change) :=
        all_migrated(change)            # every consumer in change.consumer_status == "migrated"
    AND window_elapsed(change)          # today >= change.sunset_at
```

```
all_migrated(change)   := every value in change.consumer_status is exactly "migrated"
                          (no "pending", no "in_progress", no unknown/missing entry)
window_elapsed(change) := today >= parse_iso_date(change.sunset_at)
```

### What `check_sunset_ready.py` returns

| Exit code | Meaning | Action |
|---|---|---|
| `0` | `all_migrated AND window_elapsed` | Retirement permitted. With `--apply`, transitions `change.state → retired`, appends changelog `Removed` entry. |
| `1` | NOT ready — at least one condition false | **Retirement REFUSED.** Script prints which consumers are still `pending`/`in_progress` and/or how many days remain until `sunset_at`. |
| `2` | Usage error (bad args, change not found, registry unreadable) | Fix invocation; do not proceed. |

JSON payload on stdout:
```json
{
  "ready": false,
  "window_elapsed": true,
  "all_migrated": false,
  "today": "2026-07-02",
  "sunset_at": "2026-06-30",
  "pending_consumers": ["mobile-ios"]
}
```

### The gate as a checklist (for humans reasoning before running the script)

Retirement is legal **only when every box is checked**:

- [ ] The item is actually deprecated in the registry (`deprecated_at` set, `state` ∈ {`migrating`, `sunset_pending`}).
- [ ] `today >= sunset_at` (the window has fully elapsed — **not** "almost").
- [ ] Every consumer in `change.consumer_status` is exactly `migrated`.
- [ ] No consumer is missing from `consumer_status` (an unlisted consumer = unknown status = treat as not migrated).
- [ ] `check_sunset_ready.py --api <name> --change <id> --today <date>` exits `0`.

If any box is unchecked → **refuse retirement**, name the blocker, and route to the §4 matrix for the recommended action. Never delete the field/endpoint/version manually to "force it through" — that is the exact production-breaking failure mode this skill exists to prevent.

> **Determinism:** the gate accepts `--today YYYY-MM-DD` so CI and evals get reproducible verdicts. In production CI, omit it to use the system date. Never make retirement depend on un-overridable wall-clock state.

---

## §4 — The window × migration decision matrix

Two independent booleans — **window elapsed?** and **all consumers migrated?** — yield four states. Only one is "retire". This matrix is the operational core of Phases 3, 5, and 7.

| | **All consumers migrated = NO** | **All consumers migrated = YES** |
|---|---|---|
| **Window elapsed = NO** (`today < sunset_at`) | **WAIT & CHASE.** Normal mid-window state. Keep deprecation signals live, drive per-consumer migration tickets (Phase 5), monitor `consumer_status`. Do nothing to the contract yet. | **EARLY-DONE — still WAIT.** Everyone migrated ahead of schedule, but the window has not elapsed. You **may** retire early *only if* the API is internal-only AND you can prove zero traffic on the deprecated path; otherwise hold to `sunset_at` (unknown/long-tail consumers may exist, especially public/mobile). Default: **wait**. Record the early-migration in the registry. |
| **Window elapsed = YES** (`today >= sunset_at`) | **DO NOT RETIRE — DECIDE.** The hard case the skill is built for. Window is up but a consumer is still on the old contract. Options: (a) **extend** the window (§5) and re-chase, or (b) escalate / hold. **Never** retire while a consumer is `pending` — that breaks them in prod. The gate exits `1` here. | **RETIRE.** The only state where retirement is legal. Gate exits `0`. Execute Phase 7: remove field/endpoint/version, `reserved` proto numbers, mark `change.state → retired`, publish changelog `Removed` entry, archive the migration guide. |

### Reading the matrix

- The **only** green cell (bottom-right) requires BOTH conditions. This is exactly the `check_sunset_ready.py` predicate — the matrix and the script agree by construction.
- The bottom-left cell (window up, consumer not migrated) is where teams are tempted to break the policy. The correct move is **extend or escalate**, never retire. The gate physically blocks the alternative.
- The top-right cell (early-migrated) is a judgment call biased toward waiting; the safe default for any non-internal API is to honor the full announced window because you cannot prove the absence of unknown consumers.

---

## §5 — Extension policy

When the window has elapsed but a consumer is still unmigrated (matrix bottom-left), the legitimate response is usually to **extend the window**, not to break the consumer.

### When extension is appropriate

- A tracked consumer is genuinely mid-migration (`in_progress`) and needs more time.
- A hard-to-migrate consumer (mobile installed base) has not yet hit acceptable adoption of the new app version.
- A partner formally requested more time within reason.

### When extension is NOT appropriate (escalate instead)

- A consumer is unresponsive and the deprecated item poses a **security** or **legal/compliance** risk → escalate to a forced cutover with leadership sign-off; do not extend indefinitely.
- Repeated extensions with no migration progress → escalate; extending forever defeats the lifecycle (and is an anti-pattern, see §6 of `references/versioning-strategies.md`).

### How to extend (recorded, approved, signaled)

An extension is a **first-class, audited registry mutation** — not an edit-in-place that erases history (Golden Rule 15).

1. **Approve.** Extensions require named human sign-off. Record `approved_by` on the change.
2. **Append, don't overwrite.** Push the old window into an audit trail; do not delete it:
   ```json
   {
     "id": "chg-2026-01-rename-email",
     "deprecated_at": "2026-01-01",
     "sunset_at": "2026-09-30",                 // NEW, extended date
     "sunset_history": [
       { "was": "2026-06-30", "extended_to": "2026-09-30",
         "approved_by": "a.lead", "reason": "mobile-ios at 71% adoption; need one more app release",
         "decided_at": "2026-06-25" }
     ],
     "state": "migrating"
   }
   ```
3. **Re-signal.** Update the live `Sunset` header / `x-sunset` / `@deprecated(reason)` / proto annotation to the new date. Consumers must see the new sunset, not the stale one.
4. **Re-publish.** Update the changelog and migration guide with the new date and the reason.
5. **Bound it.** Set a maximum number of extensions in policy (recommended: **at most 2**, and never more than doubling the original window) so "extend forever" cannot happen silently. The third request triggers escalation, not a third extension.

> **Shortening is forbidden.** You may only move `sunset_at` later. Pulling it earlier robs consumers of announced time and re-breaks the contract.

---

## §6 — Worked examples

### Example A — Sunset gate FAILS (window elapsed, consumer still pending)

**Situation.** The `email` field on `GET /v1/users` was deprecated `2026-01-01`, sunset `2026-06-30` (180-day window driven by `mobile-ios`). Today is **2026-07-02**. A developer asks: "The deprecation window for the old `email` field is over — can we delete it now?"

**Registry state (relevant slice):**
```json
{
  "id": "chg-2026-01-rename-email",
  "severity": "breaking",
  "deprecated_at": "2026-01-01",
  "sunset_at": "2026-06-30",
  "consumer_status": {
    "billing-svc": "migrated",
    "partner-acme": "migrated",
    "mobile-ios": "pending"
  },
  "state": "migrating"
}
```

**Run the gate:**
```bash
python3 scripts/check_sunset_ready.py \
  --registry .api-governor/contract-registry.json \
  --api users --change chg-2026-01-rename-email --today 2026-07-02
```

**Output:**
```json
{ "ready": false, "window_elapsed": true, "all_migrated": false,
  "today": "2026-07-02", "sunset_at": "2026-06-30",
  "pending_consumers": ["mobile-ios"] }
```
Exit code: **1 — retirement REFUSED.**

**Governor verdict.** No. The window has elapsed (matrix: window=YES) but `mobile-ios` is still `pending` (migrated=NO) → **bottom-left cell: DO NOT RETIRE.** Deleting `email` now breaks every installed `mobile-ios` build still calling the old contract — the exact production incident this skill prevents. The date passing is necessary but not sufficient; the gate holds **state**, not vibes.

**Recommended action (matrix bottom-left):** Either (a) **extend** the window per §5 — e.g. `sunset_at → 2026-09-30`, approved by the API owner, reason "mobile-ios at 71% adoption", with `sunset_history` appended and the `Sunset` header re-issued; or (b) if the field is a security risk and mobile is unresponsive, **escalate** to a forced cutover with leadership sign-off. Default here: extend and chase `mobile-ios`.

---

### Example B — Sunset gate PASSES (clean retirement)

**Situation.** Same change, but it is now **2026-09-30** and `mobile-ios` has reached acceptable adoption and reported `migrated`.

**Registry state:**
```json
{
  "id": "chg-2026-01-rename-email",
  "sunset_at": "2026-09-30",
  "consumer_status": {
    "billing-svc": "migrated", "partner-acme": "migrated", "mobile-ios": "migrated"
  },
  "state": "sunset_pending"
}
```

**Run the gate with apply:**
```bash
python3 scripts/check_sunset_ready.py \
  --registry .api-governor/contract-registry.json \
  --api users --change chg-2026-01-rename-email --today 2026-09-30 --apply
```

**Output:** `{ "ready": true, "window_elapsed": true, "all_migrated": true, ... }` — exit **0**.

**Governor action (matrix bottom-right: RETIRE).**
1. Remove `email` from the OpenAPI `User` schema; ship the implementation that drops the field.
2. Transition `change.state → retired` in the registry (the `--apply` flag does this; never hand-edit to skip the gate).
3. Publish changelog `Removed` entry: `Removed (BREAKING): User.email — deprecated 2026-01-01, sunset 2026-09-30. Use email_address.`
4. Archive the migration guide (keep it reachable; old clients may still 404 and need docs).

---

### Example C — Picking the window at deprecation time (Phase 3)

**Situation.** A breaking rename passed the compatibility gate. You must set `deprecated_at` and `sunset_at`. `classify_changes.py` named the affected consumers; the registry says:

| Consumer | type | hard_to_migrate |
|---|---|---|
| `inventory-svc` | internal (other team) | false |
| `partner-globex` | partner | false |
| `mobile-android` | mobile | **true** |

**Apply §1 algorithm.**
```
floors: internal-other-team = 60d, partner = 90d, mobile = 180d
hard_to_migrate present     → floor >= 180d
partner-globex contract notice = none beyond 90d
window_floor = max(60, 90, 180) = 180 days
deprecated_at = 2026-03-02  (the day headers ship + changelog publishes)
sunset_at     = 2026-03-02 + 180d = 2026-08-29  → round up to 2026-08-31
```

**Record in registry & signal (§2).**
```json
{
  "id": "chg-2026-03-rename-sku",
  "severity": "breaking",
  "strategy": "parallel-field-deprecation",
  "deprecated_at": "2026-03-02",
  "sunset_at": "2026-08-31",
  "notes": "180d window driven by mobile-android (hard_to_migrate). >= mobile floor.",
  "consumer_status": { "inventory-svc": "pending", "partner-globex": "pending", "mobile-android": "pending" },
  "state": "versioned"
}
```
Emit `Sunset: Sun, 31 Aug 2026 23:59:59 GMT`, `deprecated: true` + `x-sunset: "2026-08-31"` in the spec, link the migration guide, set all three consumers `pending`. The window cannot legally end before 2026-08-31, and even then only if all three are `migrated` (§3).

---

## §7 — Quick reference card

| Question | Answer |
|---|---|
| Minimum window for a public/mobile consumer? | 180 days floor (mobile: 365d recommended). The hardest consumer sets the floor. |
| What format is the `Sunset` header? | HTTP-date in **GMT** (RFC 8594), e.g. `Tue, 30 Jun 2026 23:59:59 GMT`. Registry stores ISO-8601. |
| Can I retire the day `sunset_at` passes? | Only if **all** consumers are `migrated` too. Date alone is never enough. |
| Consumer still `pending` after sunset date? | Extend (§5) or escalate. **Never** retire over an unmigrated consumer. |
| Can I shorten a window? | No. Only extend, only with `approved_by` + `sunset_history`, max ~2 extensions. |
| proto field retired — what about its number? | Always `reserved <number>;` AND `reserved "<name>";`. Reuse silently corrupts old clients. |
| GraphQL deprecation signal? | `@deprecated(reason: "... removed YYYY-MM-DD ...")` on field/enum-value/arg/input-field. No versions. |
| Who decides retirement is legal? | `scripts/check_sunset_ready.py` exit code, not prose. Exit 0 = retire; exit 1 = refuse. |

**Cross-references:** strategy selection → `references/versioning-strategies.md`; consumer enumeration & `hard_to_migrate` flagging → `references/consumer-discovery.md`; protocol-specific signal mechanics → `references/graphql-grpc-specifics.md`; the registry fields written here (`deprecated_at`, `sunset_at`, `consumer_status`, `state`, `sunset_history`) → `references/contract-registry-schema.md`; human-readable deprecation notice & changelog → `references/changelog-and-migration-guides.md`.
