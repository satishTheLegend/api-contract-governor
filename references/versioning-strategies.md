# Versioning Strategies

**Load this when:** you have reached **Phase 3 — Versioning & Deprecation Strategy**, i.e. a
delta has been classified `breaking` (or you are making a deliberate version bump) and the
compatibility gate (`classify_changes.py`) has passed *with a registered migration path*. This
reference tells you **how** to carry the breaking change: which versioning mechanism to use,
whether to bump a version at all, how to run old and new side by side, and what to record in the
registry so Phases 4–7 can proceed.

> **Composition reminder.** Versioning is a *policy* decision, not a diff. You do not need a tool
> to choose a strategy — but you DO record the choice as concrete state. Phase 3's exit gate is:
> the registry's `changes[]` entry holds `strategy`, the new `current_version` (if bumped),
> `deprecated_at`, `sunset_at`, and every affected consumer set to `pending`. Advice without that
> state is the failure mode this skill exists to prevent.

> **Scope boundary.** This file covers the *mechanism* of versioning. Window lengths and sunset
> dates live in `references/deprecation-and-sunset-policy.md`; the human-readable artifacts
> (changelog, migration guide, tickets) live in `references/changelog-and-migration-guides.md`;
> GraphQL/gRPC mechanics are expanded in `references/graphql-grpc-specifics.md`. This file owns
> the *choice* and the *parallel-run* mechanics.

---

## §1 Strategy menu

There are six concrete mechanisms. Each has a position in real systems; none is universally
correct. The decision table that follows §1 picks between them.

### 1.1 URI / path versioning — `/v2/users`

The version is a path segment. `GET /v1/users` and `GET /v2/users` are different URLs routed to
different handlers (or the same handler with a version-aware response shaper).

```http
GET /v2/users/42 HTTP/1.1
Host: api.example.com
```

- **Granularity:** whole API (or whole resource tree under the prefix).
- **Visibility:** maximally explicit — the version is in every log line, every curl, every
  bookmark, every CDN cache key.
- **Cost:** every breaking change to anything pressures a *global* major bump, or you end up with
  per-resource prefixes (`/users/v2`, `/orders/v3`) which fragment the surface.

### 1.2 Media-type / `Accept`-header versioning — content negotiation

The version travels in the `Accept` header via a vendor media type (`application/vnd.example.v2+json`).

```http
GET /users/42 HTTP/1.1
Accept: application/vnd.example.v2+json
```

Server selects representation by media type and SHOULD echo the chosen version:

```http
HTTP/1.1 200 OK
Content-Type: application/vnd.example.v2+json
Vary: Accept
```

- **Granularity:** per-representation; URLs stay stable (RESTful — the resource identity does not
  change just because its representation evolved).
- **Visibility:** lower — version is invisible in the URL, harder to eyeball in browser/CDN.
- **Cost:** requires disciplined `Vary: Accept` handling for caching; clients must set headers
  (curl-by-hand is clumsier); some proxies/SDKs handle vendor media types poorly.

### 1.3 Custom-header versioning — `X-API-Version: 2` / `API-Version: 2`

A dedicated header carries the version. Simpler than full media-type negotiation; still keeps
URLs stable.

```http
GET /users/42 HTTP/1.1
API-Version: 2026-03-01
```

- **Note:** **date-based** versions in this header are the well-trodden "rolling versions"
  pattern (Stripe-style): the version is a *release date*, and a pinned account/key gets frozen
  behavior. Powerful but operationally heavy — you must keep request/response *transformers* for
  every historical version. Only adopt if you can fund that maintenance.
- **Cost:** non-standard; not cacheable via `Vary` as cleanly as media types; easy for clients to
  forget the header (decide your default-when-absent behavior explicitly — see anti-patterns).

### 1.4 Query-parameter versioning — `?version=2`

```http
GET /users/42?version=2 HTTP/1.1
```

- **Use sparingly.** It is the easiest to call by hand and the easiest to *forget*, it pollutes
  cache keys, and it muddles "version" with real query semantics. Acceptable for quick internal
  tools; avoid for public/partner contracts.

### 1.5 Field-level deprecation (NO version bump)

Do not version anything. Add the replacement alongside the old, mark the old deprecated, signal
it, and retire it after the window. This is the **default for a single additive-plus-deprecation
change** and the only sane evolution model for GraphQL.

```yaml
# OpenAPI: keep email, add email_address, mark email deprecated
properties:
  email:
    type: string
    deprecated: true
    description: "DEPRECATED 2026-03-01, sunset 2026-09-01. Use email_address."
  email_address:
    type: string
```

- **Granularity:** a single field / param / enum value.
- **Cost:** the lowest. No routing, no parallel handlers, no doubled spec — just a dual-write
  window on the producer and a dual-read tolerance on consumers. Covered in depth in §4.

### 1.6 gRPC package versioning — `package users.v2;`

protobuf has no in-band version header; the **package name** is the version. A v2 lives in a new
package and (usually) a new `service`. Wire compatibility for additive changes inside a package
means you rarely need v2 — see §5.3 and `references/graphql-grpc-specifics.md`.

```protobuf
package users.v2;
service UserService { rpc GetUser(GetUserRequest) returns (User); }
```

### 1.7 Pros / cons decision table

| Mechanism | URLs stable? | Cacheable cleanly? | Client effort | Granularity | Best for |
|---|---|---|---|---|---|
| URI `/v2/` (1.1) | No | Yes (URL is the key) | Lowest (change the URL) | Whole API | Public REST, simple mental model, CDN-fronted APIs |
| Media-type `Accept` (1.2) | Yes | Yes, *with* `Vary: Accept` | Medium (set header) | Per-representation | Hypermedia/REST purists, partner APIs with SDKs |
| Custom header (1.3) | Yes | Caution (`Vary`) | Medium | Whole API or per-resource | Rolling date-versions (Stripe-style), internal platforms |
| Query param (1.4) | Yes-ish | Poor (key pollution) | Lowest | Any | Quick internal tools only — avoid for contracts |
| Field deprecation (1.5) | Yes | Yes | Low (read new field) | Single field/param/enum | The default for one-off breaking field changes; all GraphQL |
| gRPC package (1.6) | n/a | n/a | High (regen + import) | Whole service | gRPC breaking changes that can't be made additively |

---

## §2 Choosing a strategy (decision tree)

Run this top to bottom. **Stop at the first matching rule.**

```text
START: a breaking change has passed the gate with a registered migration path.

Q1. What protocol is the API?
    ├─ GraphQL ──────────────► Use FIELD-LEVEL EVOLUTION + @deprecated. Do NOT version.
    │                          (GraphQL has one evolving schema; URI/header versions are an
    │                           anti-pattern. See §5.2 and graphql-grpc-specifics.md.)
    │
    ├─ gRPC/protobuf ────────► Can the change be made ADDITIVELY (new field number, new RPC,
    │                          reserved + new field)?
    │                            ├─ Yes ─► Do it additively in the SAME package. No new version.
    │                            └─ No  ─► New package `*.v2` + parallel service. (§5.3)
    │
    └─ REST/OpenAPI ─────────► continue to Q2.

Q2. Is the breaking change confined to a SINGLE field, param, or enum value, and can the old and
    new coexist in the same representation (dual-write)?
    ├─ Yes ─► FIELD-LEVEL DEPRECATION (1.5). No version bump. (§4) — PREFER THIS.
    └─ No  ─► continue to Q3 (the change is structural / cross-cutting / many fields).

Q3. Does an existing version scheme already exist in this API?
    ├─ Yes, URI `/vN/`       ─► Bump to `/v{N+1}/`. Parallel-run (§3).
    ├─ Yes, media-type/header─► Bump the media type / version token. Parallel-run (§3).
    └─ No version scheme yet ─► continue to Q4 (you are introducing versioning now).

Q4. Choosing a FIRST scheme for this API. Weigh:
    • Public + CDN-fronted + "must be obvious in the URL"   ─► URI `/v2/` (1.1).
    • Partner API with first-class SDKs + RESTful URL identity matters ─► Media-type (1.2).
    • You need per-account frozen behavior / rolling dates  ─► Custom date header (1.3).
    • Internal-only quick tool                              ─► whatever your platform standard is;
                                                              else URI for simplicity.
    Default if undecided: URI versioning — lowest client effort, clearest mental model.

ALWAYS, after choosing: record `strategy`, `current_version`, `deprecated_at`, `sunset_at`, and
set every affected consumer to `pending` in the registry (Phase 3 exit gate).
```

### 2.1 Selection heuristics (when the tree leaves a choice)

| Signal | Lean toward |
|---|---|
| You change ONE thing and old+new can coexist | Field-level deprecation (no version) |
| You change the *shape* of a resource broadly (split one resource into two, restructure nesting, change pagination model) | A new version (URI or media-type) |
| Consumers include browsers / curl users / humans reading logs | URI versioning (visible) |
| Consumers are all generated SDKs / partners with header discipline | Media-type or header |
| You must freeze behavior per customer and roll forward gradually | Date-based custom header (Stripe-style) — only if you can fund transformers |
| It's GraphQL | Never version; deprecate fields |
| It's gRPC and the change is additive | Same package; no version |

---

## §3 The parallel-run pattern (running v1 and v2 side by side)

When you bump a REST version (URI or media-type), v1 does not disappear at merge time — it runs
**in parallel** with v2 for the entire deprecation window. This is the mechanism that makes
"versioning" safe rather than just "renaming the breakage."

### 3.1 Topology

```text
                         ┌────────────────────────────┐
   client (v1) ─────────►│  /v1/users  (frozen)       │──┐
                         └────────────────────────────┘  │
                                                          ▼
                                              ┌───────────────────────┐
                                              │  shared domain / DB    │
                                              └───────────────────────┘
                                                          ▲
                         ┌────────────────────────────┐  │
   client (v2) ─────────►│  /v2/users  (evolving)     │──┘
                         └────────────────────────────┘
```

Both versions sit in front of **one** backend/domain layer. The version difference is purely a
*representation/translation* concern at the edge, not a forked datastore.

### 3.2 The three implementation patterns (cheapest → most isolated)

| Pattern | How | When to use | Cost |
|---|---|---|---|
| **Adapter / response shaper** | One handler; a version-aware serializer maps the domain model to the v1 OR v2 representation. v1 = "render new field as old name." | The change is shape-only (rename, restructure, field add/remove) and the domain model is a superset. | Low. One code path; two views. **Preferred default.** |
| **Forked controller** | Separate v1 and v2 controllers/routes calling shared services. | The change affects request handling, validation, or semantics, not just output shape. | Medium. Duplicated routing; shared services. |
| **Forked service / strangler** | v2 is a genuinely new implementation; v1 frozen, traffic migrated, v1 strangled out. | Large redesigns, re-platforming, splitting a monolith resource. | High. Real duplication; justify it. |

### 3.3 Rules for the v1-during-parallel-run

1. **v1 is frozen.** No new features land in v1. Bug/security fixes only. This is what "frozen"
   means and it MUST be enforced — a "minor" feature landing in v1 reopens the contract you are
   trying to retire.
2. **v1 is deprecated the moment v2 ships** — annotate it (`deprecated: true`, `Deprecation` +
   `Sunset` headers). Deprecation and the version bump happen together, not later.
3. **v1 has a sunset date** = `deprecated_at + window` (window length per
   `deprecation-and-sunset-policy.md`). Record `sunset_at` (absolute) in the registry now.
4. **No third version until v1 is retired**, unless you have an explicit, registered reason.
   Carrying v1+v2+v3 simultaneously is the "infinite versions" anti-pattern (§6).
5. **Routing default:** decide what an *unversioned* request gets. For URI versioning this is moot
   (no prefix = 404 or a redirect to the latest — pick one and document it). For header/media-type
   versioning, an absent version header MUST resolve to a **pinned default version**, never
   "always latest," or you will silently break clients the day v2 ships. Record the default-version
   policy.

### 3.4 Cost accounting (put this in the registry note / migration plan)

Parallel-run is not free. Budget for, and write down:

- Doubled handler/serializer surface for the window length.
- Doubled contract-test surface (both versions must stay green in CI — Phase 6).
- Doubled docs/SDK surface.
- Observability per version (you cannot run the sunset gate without **per-version traffic
  metrics** — see §3.5).
- The deprecation window's calendar cost: a 180-day public window means 6 months of carrying both.

This cost is precisely why §2 prefers field-level deprecation whenever the change is small enough
to coexist in one representation.

### 3.5 Parallel-run + the sunset gate

The whole point of the parallel run is to reach a state where v1 can be retired. You cannot run
`check_sunset_ready.py` honestly without knowing **no traffic still hits v1**. Wire per-version
request metrics during Phase 6 so that, at Phase 7, "all consumers migrated" is corroborated by
"v1 traffic ≈ 0," not just by registry status fields. If the registry says everyone is
`migrated` but v1 still serves real traffic, the registry has **drifted** — drop to Phase 0 and
reconcile (you have an undiscovered consumer; see `references/consumer-discovery.md`).

---

## §4 Field-level deprecation (no version bump)

This is the lightest, most-preferred mechanism for a *single* breaking field/param/enum change.
You never bump a version; you add the replacement, deprecate the original, signal it, run a
dual-write/dual-read window, then retire the original through the sunset gate.

### 4.1 When field-level deprecation beats a whole new version

| Use field-level deprecation when… | Use a new version when… |
|---|---|
| One field renamed/retyped/removed | The resource's *structure* changes broadly |
| One request param made required / a default changes | Pagination model changes; envelope changes |
| One enum value renamed/removed | Auth scheme changes; status-code semantics change globally |
| Old and new can coexist in one representation | Old and new cannot coexist (e.g. a field's type genuinely conflicts) |
| You want to avoid doubling the whole API surface | You are doing a deliberate, planned API redesign |

### 4.2 The dual-write / dual-read window

For a rename `email → email_address` on a response field:

1. **Producer (Phase 4):** populate **both** fields with the same value for the entire window.
   `email` is marked `deprecated: true`; `email_address` is the canonical going forward.
2. **Consumers (Phase 5):** switch reads from `email` to `email_address`. Until they do, `email`
   still works — that is the whole point.
3. **Sunset (Phase 7):** when `check_sunset_ready.py` passes (all consumers `migrated` AND window
   elapsed), remove `email` from the response. THAT removal is the breaking event — it is gated.

For a request param rename, invert: accept **both** the old and new param for the window
(canonicalize old → new on receipt), deprecate the old, then drop the old at sunset.

### 4.3 Signaling (summary — full detail in deprecation-and-sunset-policy.md)

- OpenAPI: `deprecated: true` on the schema/parameter; `x-sunset: 2026-09-01` extension; the
  `description` states deprecated/sunset dates and the replacement.
- Runtime headers on responses still serving the deprecated field/endpoint:
  `Deprecation: @1709251200` (or `Deprecation: true`) and `Sunset: Wed, 01 Sep 2026 00:00:00 GMT`
  (RFC 8594), plus `Link: <https://docs.example.com/migrate/email>; rel="deprecation"`.

### 4.4 Why you still default to "breaking" first

A tolerant-reader consumer that ignores unknown fields may survive a field *addition* unscathed,
but a field *removal* or *rename* breaks any consumer that reads it. The catalog
(`breaking-vs-additive-catalog.md`) defaults removals/renames to **breaking** regardless of
suspected tolerance. Field-level deprecation is the safe *mechanism* for shipping that breaking
change — it does not make the change non-breaking, it makes it survivable through the window.

---

## §5 Worked examples (one per protocol)

### 5.1 REST — rename a response field via parallel field + deprecation (no version bump)

**Situation.** Public REST API. `GET /v1/users` returns `email`. Product wants `email_address`.
Consumers: `billing-svc` (internal), `partner-acme` (partner), `mobile-ios`
(mobile, `hard_to_migrate: true`). Classified **breaking** (response field rename → catalog).

**Strategy choice.** Decision tree: REST (Q1) → single field, old+new can coexist (Q2 = yes) →
**field-level deprecation, no version bump.**

**Phase 4 — producer spec (additive add + deprecate old):**

```yaml
# openapi.yaml — components.schemas.User
properties:
  email:
    type: string
    deprecated: true
    description: >-
      DEPRECATED 2026-03-01; sunset 2026-09-01 (180-day public window).
      Replaced by email_address. Both are populated until sunset.
  email_address:
    type: string
    description: "Canonical email. Replaces the deprecated `email` field."
```

Server populates **both** fields identically for the window. Responses serving the deprecated
field also carry:

```http
HTTP/1.1 200 OK
Deprecation: true
Sunset: Tue, 01 Sep 2026 00:00:00 GMT
Link: <https://docs.example.com/migrate/email-address>; rel="deprecation"
```

**Phase 3 registry entry (the Phase 3 exit gate artifact):**

```json
{
  "id": "chg-2026-03-rename-email",
  "severity": "breaking",
  "deltas": [
    { "op": "GET /v1/users", "kind": "field_rename",
      "before": "email", "after": "email_address", "position": "response" }
  ],
  "strategy": "field_deprecation",
  "migration_path": "Read email_address; both populated until sunset.",
  "deprecated_at": "2026-03-01",
  "sunset_at": "2026-09-01",
  "consumer_status": {
    "billing-svc": "pending",
    "partner-acme": "pending",
    "mobile-ios": "pending"
  },
  "state": "versioned"
}
```

Note: **no** `current_version` bump — strategy is `field_deprecation`. The 180-day window is set
because `mobile-ios` is `hard_to_migrate` (public/mobile floor; see deprecation policy). Sunset is
gated: `email` is not removed until `check_sunset_ready.py` exits 0.

### 5.2 GraphQL — evolve via `@deprecated`, never version

**Situation.** SDL has `type User { email: String }`. Want a `String!` non-null
`emailAddress` and to retire `email`. (Output `String → String!` is itself breaking by the
asymmetry rule — see catalog/graphql-grpc-specifics.)

**Strategy choice.** Q1 = GraphQL → **field-level evolution, no version.**

```graphql
type User {
  email: String @deprecated(reason: "Use emailAddress. Sunset 2026-09-01.")
  emailAddress: String!   # new canonical field; clients migrate field selections
}
```

- Clients change their *selection sets* from `email` to `emailAddress` at their own pace; both
  resolve during the window.
- **No `/v2` URL, no version header.** GraphQL deprecation is per-field and surfaced by
  introspection/tooling (`graphql-inspector`), so consumers see the deprecation in their schema.
- Registry `strategy: "field_deprecation"`, protocol `graphql`; consumers set `pending`; sunset
  gated exactly as REST. The old `email` field is removed from the SDL only when the sunset gate
  passes.

### 5.3 gRPC — `reserved` the old number, add the new (additive, no new package)

**Situation.** `message User { string email = 3; }`. Want to remove `email` and add
`string email_address = 9;`. Field numbers are sacred (catalog): you must **never** reuse `3`.

**Strategy choice.** Q1 = gRPC → can it be additive? Yes — add a new field with a **new number**
and `reserved` the old → **additive in the same package, no `v2`.**

```protobuf
message User {
  reserved 3;                 // never reuse the old field number
  reserved "email";           // never reuse the old field name (JSON mapping safety)
  string email_address = 9;   // new field, new number
}
```

- Adding `email_address = 9` is wire-compatible (old clients ignore unknown field 9). Removing
  the *use* of `email` from your server, plus `reserved 3`, prevents catastrophic field-number
  reuse later.
- The deprecation/window still applies to clients that *read* `email`: keep populating it through
  the window if any consumer reads it, then stop populating and `reserved` it at sunset. (For a
  genuinely *unavoidable* break — e.g. changing field `3`'s type — you would create
  `package users.v2;` with a new `UserService` and parallel-run per §3. Most gRPC changes do not
  require this.)
- Wire `buf breaking --against '.git#branch=main'` in CI (Phase 6) to enforce that nobody reuses a
  field number again. See `references/graphql-grpc-specifics.md`.

---

## §6 Anti-patterns (reject these on sight)

| Anti-pattern | Why it's wrong | Do instead |
|---|---|---|
| **Silent version reuse** — change v1's contract in place "because nobody important uses the old shape" | Breaks every existing consumer at merge with zero warning. This is the exact prod incident this skill exists to stop. | Field deprecation or a new version + a deprecation window. Never mutate a shipped contract in place. |
| **Breaking inside a "minor"/patch** — semver says minor is backward-compatible; you ship a removal in `1.4.0` | Lies to every consumer relying on semver. Tooling and humans both trust the version number. | A removal is a MAJOR bump (or a gated field deprecation). Respect what the version number promises. |
| **Infinite versions** — `/v1`, `/v2`, `/v3`, … all live indefinitely, none ever retired | Unbounded maintenance, doubled (tripled…) test/doc/SDK surface, no incentive for consumers to migrate. | Every new version sets the *previous* version's `sunset_at` and drives it through the sunset gate. Cap concurrent live versions (typically ≤2). |
| **Version-as-a-dumping-ground** — bumping the global version for one tiny field change | Forces every consumer to "migrate" for a change that didn't affect them. | Field-level deprecation (§4) for single-field changes; reserve version bumps for structural change. |
| **"Latest" as the default for absent version** — header/media-type missing ⇒ serve newest | The day you ship v2, every client that forgot the header silently upgrades and breaks. | Absent version ⇒ a **pinned default** (typically the oldest still-supported, or an explicit configured default). Document and record it (§3.3). |
| **Deprecate without signaling** — mark it deprecated in your head/changelog only | Consumers never learn; they discover it at removal time (= the incident). | Always emit `Deprecation`/`Sunset` headers (REST), `@deprecated` (GraphQL), `deprecated`/`reserved` (proto). Signaling is non-negotiable. |
| **Sunset by calendar alone** — delete v1 on the sunset date regardless of consumer status | The date elapsing does not mean consumers migrated; `mobile-ios` can't be force-upgraded. | Sunset is gated by `check_sunset_ready.py`: **all consumers `migrated` AND window elapsed.** Date alone never authorizes retirement. |
| **Versioning GraphQL with URLs/headers** — `/graphql/v2` or `X-GraphQL-Version` | Fights GraphQL's single-evolving-schema model; fragments the type system; tooling expects one schema. | Field-level `@deprecated` evolution (§5.2). |
| **Reusing a protobuf field number** — "the old field is gone, so number 3 is free" | Wire-format catastrophe: old clients deserialize new data into the old field's type. | `reserved 3;` forever; new field gets a new number (§5.3). |

---

## §7 Phase 3 exit checklist (what must be true before you advance to Phase 4)

Do not proceed to Producer Implementation until ALL of the following are recorded in the
registry's `changes[]` entry for this change:

- [ ] `strategy` set to one of: `uri_version` / `media_type_version` / `header_version` /
      `field_deprecation` / `grpc_package` (or `query_param_version` for internal tools).
- [ ] If a version was bumped: `current_version` updated on the API entry; the **previous**
      version has a `sunset_at` recorded.
- [ ] `deprecated_at` = today (absolute date).
- [ ] `sunset_at` = absolute date, computed from the window for the *strictest* affected consumer
      type (per `deprecation-and-sunset-policy.md`). For any `hard_to_migrate` consumer, use the
      public/mobile floor.
- [ ] `migration_path` is a concrete, registered string (the gate already required this to pass;
      confirm it is actually actionable, not "TBD").
- [ ] Every affected consumer's entry in `consumer_status` is set to `pending`.
- [ ] For parallel-run strategies: the default-version-when-absent policy is decided and noted
      (§3.3 rule 5).
- [ ] For parallel-run strategies: per-version traffic observability is planned for Phase 6 so the
      sunset gate (§3.5) can be honored.
- [ ] `state` advanced to `versioned`.

If any box is unchecked, you are not done with Phase 3. Advice without this state is the failure
mode this skill is built to eliminate.
