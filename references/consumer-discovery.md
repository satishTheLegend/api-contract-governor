# Consumer Discovery

> **Reference for:** Phase 0 (Inventory & Baseline) and Phase 1 (affected-consumer
> resolution). Loaded the moment you need to answer *"who actually consumes this API?"*
>
> **Companion scripts:** `scripts/discover_internal_consumers.sh` (grep harness),
> `scripts/snapshot_registry.py` (writes discovered consumers into the registry).
>
> **Companion reference:** `references/contract-registry-schema.md` (the `consumers[]`
> field definitions this file populates).

The governor's central promise is that it gates on **measured blast radius**, not on a
guess. A gate that fires on an imaginary consumer list is theater. This reference is the
discipline that makes the consumer list real, current, and honest about its own gaps.

---

## 1. Why discovery is non-optional

Every downstream decision the governor makes is parameterized by the consumer set:

| Decision | Depends on the consumer set how |
|---|---|
| Severity (Phase 1) | A delta is only "breaking" if *some real consumer* depends on the thing that changed. No consumer of `email` → renaming `email` may be a no-op. |
| Compatibility gate verdict (Phase 2) | `classify_changes.py` names affected consumers; an empty/wrong set yields a false PASS or a false BLOCK. |
| Window length (Phase 3) | `references/deprecation-and-sunset-policy.md` sets the window by the *slowest* consumer type. Miss the mobile app → set a 30-day internal window → break it at sunset. |
| Sunset gate (Phase 7) | `check_sunset_ready.py` requires **all tracked consumers** `migrated`. A consumer you never discovered is a consumer you can never mark migrated — and one you will silently break on deletion. |

**The asymmetric cost rule.** A *missed* consumer is far more dangerous than a *spurious*
one. A spurious consumer over-blocks (annoying, recoverable). A missed consumer is the
exact production-breakage story this skill exists to prevent. **When in doubt, register the
consumer.** Default to inclusion; prune later with evidence.

**Discovery is never "done."** You discover what you can prove and you *flag the residual
uncertainty* (§7). Claiming complete coverage you cannot back up is a golden-rule violation
in spirit — it is presenting a derived artifact as authoritative.

---

## 2. Internal consumer discovery recipes

Internal consumers are other code in repos you can read. They are the most discoverable and
the most numerous. The strategy: pick **stable, hard-to-rename strings** that a consumer
*must* contain to call the API, then grep the search root for them.

`scripts/discover_internal_consumers.sh` wraps this: `$1` = search root, `$2` = match
pattern, env `PROTOCOL={rest|graphql|grpc}` and `EXCLUDE` (glob). It prefers `rg`, falls
back to `grep -rIn`, dedups with `sort -u`, and **always exits 0** (discovery is advisory,
never a gate). Use the script for the common path; use the recipes below when you need to
widen, narrow, or cross-check it.

### 2.1 What strings actually identify a consumer

Rank candidate search strings by how hard they are to obfuscate:

| Strength | String type | Why | Example |
|---|---|---|---|
| Strongest | Generated-client symbol / package import | Survives refactors; unique | `from acme_users_client import` |
| Strong | gRPC fully-qualified service/method | Wire-level identity, rarely renamed | `users.v1.UserService/GetUser` |
| Strong | GraphQL operation/field selection | Field names appear verbatim in queries | `query GetUser`, `user { email }` |
| Medium | Full path literal | Easy to grep, but built dynamically sometimes | `"/v1/users/"` |
| Medium | Base URL / host | Catches consumers; noisy (configs, docs) | `api.internal.acme.com` |
| Weak | HTTP method + partial path | High false-positive rate | `GET .*users` |

Never rely on a single weak string. Combine: a base-URL hit *and* a path hit in the same
repo is high-confidence; a base-URL hit alone is a lead to confirm.

### 2.2 REST / OpenAPI recipes

```bash
# Base URL + version prefix (catches most HTTP clients)
rg -n --no-heading -g '!**/vendor/**' -g '!**/node_modules/**' \
   'api\.internal\.acme\.com|/v1/users' "$SEARCH_ROOT"

# Exact path literals, including templated segments
rg -n '["'\''`]/v1/users(/\{?[a-zA-Z_]+\}?)?["'\''`]' "$SEARCH_ROOT"

# Generated OpenAPI client packages (openapi-generator / swagger-codegen naming)
rg -n 'UsersApi|users_api|UsersClient|api/users' "$SEARCH_ROOT"

# Config-driven base URLs (the path may be assembled at runtime — check configs too)
rg -n 'USERS_API_URL|users\.baseUrl|users_service_url' \
   -g '*.{env,yaml,yml,toml,json,properties}' "$SEARCH_ROOT"
```

Tip: HTTP clients frequently build the path from a constant base + a string fragment, so a
consumer may *never* contain the literal `/v1/users`. Grep the base URL **and** the operation
fragment separately, then intersect by repo.

### 2.3 GraphQL recipes

GraphQL has no URL per operation, so the field/operation names are the identity.

```bash
# Named operations that select the changed field
rg -n 'query\s+\w+|mutation\s+\w+|subscription\s+\w+' -g '*.{graphql,gql,ts,tsx,js,jsx,kt,swift}' "$SEARCH_ROOT"

# Direct selection of the field you are changing (e.g. User.email)
rg -n '\bemail\b' -g '*.{graphql,gql}' "$SEARCH_ROOT"

# Inline gql`` / graphql`` template tags (Apollo / Relay / urql)
rg -n 'gql`|graphql`' -g '*.{ts,tsx,js,jsx}' "$SEARCH_ROOT"

# .graphql operation documents + persisted-query manifests
rg -n '"operationName"|persistedQueries|extensions' -g '*.json' "$SEARCH_ROOT"
```

GraphQL caveat: a field selection alone (`email`) is ambiguous across types. Confirm by
the enclosing selection set (`user { ... email ... }`) or the operation name. **Persisted
queries are gold** — they enumerate exactly which fields the client app ships, so a persisted-
query manifest is often a more authoritative consumer-usage map than grepping source.

### 2.4 gRPC / protobuf recipes

```bash
# Proto import of the service definition
rg -n 'import\s+"[^"]*users(/|\.)v1[^"]*\.proto"' "$SEARCH_ROOT"

# Generated stub usage (language-specific stub class names)
rg -n 'UserServiceClient|UserServiceStub|NewUserServiceClient|UserServiceGrpc' "$SEARCH_ROOT"

# Fully-qualified method path (appears in interceptors, gateways, service meshes)
rg -n 'users\.v1\.UserService/\w+' "$SEARCH_ROOT"

# Service-mesh / gateway routing config naming the service
rg -n 'users\.v1\.UserService|users-v1' -g '*.{yaml,yml,json}' "$SEARCH_ROOT"
```

gRPC consumers are the easiest to find because the generated stub class name is unique and
the FQ method path is wire-level identity that appears in mesh configs, interceptors, and
distributed-trace span names.

### 2.5 Runtime evidence beats static grep

Static grep finds *potential* callers. Production telemetry finds *actual* ones. When you
have access to it, this is the most authoritative source and should override grep:

- **Access/gateway logs** — group by `User-Agent`, client cert CN, API-key id, or
  `X-Client-Id` header to enumerate distinct callers of the changed operation.
- **Distributed tracing** (OpenTelemetry/Jaeger/Zipkin) — the span graph shows exact
  caller→callee edges per operation, with call counts.
- **Service mesh** (Istio/Linkerd/Envoy) — per-route source-workload metrics name the
  calling service directly.
- **API gateway analytics** (Kong/Apigee/AWS API Gateway) — per-consumer, per-route usage.

If telemetry shows a caller that grep did not, **the telemetry wins** — register it. If grep
shows a caller telemetry never exercises, keep it but note "no recent traffic" (could be a
rare code path, a batch job, or dead code — do not silently drop it).

---

## 3. External consumer enumeration

External consumers live in code you cannot grep. Enumeration is by *records*, not search,
and is always partial — flag it as such (§7).

| Consumer type (`type`) | How to enumerate | Can you force-upgrade? | Set `hard_to_migrate` |
|---|---|---|---|
| `partner` | API-key/OAuth-client registry, contract list, partner CRM/onboarding records | No — contractual; needs comms + lead time | `true` if no direct deploy control |
| `sdk` | Published package registries (npm/PyPI/Maven/NuGet) download stats, SDK version → API-version map | No — you cannot redeploy their app | `true` |
| `mobile` | App-store version analytics; % of installs on each app version still in the wild | **Never** — old app versions live for months/years | `true` (always) |
| `internal` | §2 grep + telemetry | Usually yes — you can open a PR | usually `false` |

**Identity sources for external callers** (map a raw caller to a registry consumer):

- **API keys / OAuth client_ids** — each issued credential is a consumer record. Group
  gateway logs by `client_id` to see which keys hit the changed operation.
- **mTLS client-cert CN / SPIFFE id** — identifies partner services in zero-trust meshes.
- **`User-Agent` / SDK-version header** — well-behaved SDKs send `acme-sdk-python/2.3.1`;
  parse to bucket consumers by SDK version.
- **Registered webhook/callback URLs** — for async/event APIs, the callback registry *is*
  the consumer list.

**Mobile is the worst case and the most important.** You cannot force a user to update an
app. A v1 endpoint a mobile app called 18 months ago is still being called by every user who
never updated. Always:

1. Mark mobile consumers `hard_to_migrate: true`.
2. Set the window from app-store adoption data, not a fixed number — the window must outlive
   the long tail of un-updated installs (see `references/deprecation-and-sunset-policy.md`).
3. Where possible, build server-side compatibility (response shimming) rather than relying on
   the client to migrate at all.

---

## 4. Registering a consumer

Discovery produces a list of leads. **Registration** is the act of writing a confirmed
consumer into the registry as concrete state. This is what turns advice into a gate input.

### 4.1 Consumer record schema

Each entry in an API's `consumers[]` array (see `references/contract-registry-schema.md`):

```json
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
}
```

| Field | Required | Meaning / rules |
|---|---|---|
| `id` | yes | Stable, unique, kebab-case. Used by `check_sunset_ready.py` to report pending consumers. Never reuse an id for a different consumer. |
| `type` | yes | One of `internal` / `partner` / `sdk` / `mobile`. Drives window length and `hard_to_migrate` defaults. |
| `uses_operations` | yes | The specific operations/fields this consumer touches (§5). Drives affected-consumer resolution; empty = the consumer can never be named affected. |
| `contact` | yes | Who to notify / open the migration ticket against. A consumer with no contact cannot be chased at sunset. |
| `repo` | for `internal`/`sdk` | Where the change ticket lands. Optional for `partner`/`mobile`. |
| `hard_to_migrate` | yes | `true` for any consumer you cannot force-upgrade (mobile always; partner/sdk usually). Triggers the longer window. |
| `status` | yes | Per-change migration state: `pending` / `in_progress` / `migrated`. Set to `pending` when a breaking change is registered (Phase 3); transitioned in Phase 5. |
| `discovery` | recommended | Provenance: `method`, `confidence` (`high`/`medium`/`low`), `evidence`, `last_verified`. Makes coverage auditable and supports §7. |

### 4.2 The discovery → registry handoff

```bash
# 1. Generate leads (advisory; always exits 0)
PROTOCOL=rest bash scripts/discover_internal_consumers.sh ../org-monorepo "/v1/users" \
  | tee /tmp/users-consumer-leads.txt

# 2. Triage leads into a confirmed consumers.json (the human/agent judgment step)
#    — confirm each lead, drop false positives, add partner/sdk/mobile from §3 records.

# 3. Merge confirmed consumers into the registry (Phase 0 baseline write)
python3 scripts/snapshot_registry.py \
  --registry .api-governor/contract-registry.json \
  --api users --spec openapi.json --protocol rest \
  --consumers consumers.json
```

`snapshot_registry.py` **merges** consumers (it never deletes history). Re-running discovery
on a later release updates/adds consumers without dropping previously registered ones — if a
consumer truly went away, mark it (e.g. `status: migrated`, or a note), do not delete the row.

---

## 5. Operation-usage mapping

`uses_operations` is the join key between a delta and a consumer. Affected-consumer
resolution (Phase 1, `references/change-classification-rules.md`) is literally:

> *affected_consumers = every consumer whose `uses_operations` intersects the
> operations/fields named in the delta.*

So the precision of your gate output is exactly the precision of `uses_operations`.

### 5.1 Granularity guidance

| Protocol | Recommended granularity of `uses_operations` entries |
|---|---|
| REST | `METHOD /path` (e.g. `GET /v1/users/{id}`). Go field-level (`GET /v1/users#response.email`) only when you can prove field usage (persisted requests, typed client models). |
| GraphQL | Field path on the type (`User.email`, `Query.user`). GraphQL clients select exact fields, so field-level mapping is both achievable and necessary. |
| gRPC | FQ method (`users.v1.UserService/GetUser`). Message-field level when generated models reveal it. |

**Coarse-but-honest beats fine-but-fabricated.** If you can prove a consumer calls
`GET /v1/users` but cannot prove which fields it reads, record the operation, not a guessed
field set. Then, per the asymmetric-cost rule, a field delta on that operation flags the
consumer as *potentially* affected — correct and safe. Recording a precise-looking field set
you cannot back up creates false negatives (the worst kind).

### 5.2 Field-level evidence (when you can get it)

- **GraphQL:** persisted-query manifests and `.graphql` documents list selected fields
  verbatim — use them for exact `User.email`-level mapping.
- **REST:** typed generated client models or strongly-typed deserialization structs reveal
  which response fields the consumer binds. A consumer using a *tolerant reader* (ignores
  unknown fields, deserializes only a subset) may not break on additions — but you still
  default a *removal/rename* to breaking unless proven otherwise (see the tolerant-reader
  caveat in `references/breaking-vs-additive-catalog.md`).
- **gRPC:** the consumer's generated message classes show which fields it accesses.

---

## 6. Worked example — discovering consumers of `GET /v1/users`

**Context.** You are about to rename `email` → `email_address` on the `GET /v1/users`
response of a public REST API. Before the gate can rule, you must establish the blast radius.

**Step 1 — internal grep.**

```bash
PROTOCOL=rest bash scripts/discover_internal_consumers.sh ../acme-monorepo "/v1/users"
```

Output (abridged `file:line:match`):

```
services/billing-svc/src/clients/users.py:14:    USERS_URL = "https://api.acme.com/v1/users"
services/billing-svc/src/clients/users.py:31:        r = self.http.get(f"{USERS_URL}/{user_id}")
services/notifications-svc/internal/users_client.go:22:  base := "https://api.acme.com/v1/users"
docs/architecture/data-flows.md:88:  The billing service reads /v1/users for invoicing.
tests/contract/users_pact.json:5:  "path": "/v1/users"
```

**Triage:**
- `billing-svc` — confirmed internal consumer (client + call site). `uses_operations:
  ["GET /v1/users", "GET /v1/users/{id}"]`.
- `notifications-svc` — confirmed internal consumer. `uses_operations: ["GET /v1/users"]`.
- `docs/.../data-flows.md` — documentation hit, **not a consumer**. Drop.
- `tests/contract/users_pact.json` — a Pact file. Not itself a consumer, but it *names* one:
  read its `consumer` field → confirms `billing-svc` and may reveal others. Cross-check, then
  drop the file from the consumer list.

**Step 2 — telemetry cross-check.** Gateway logs grouped by `client_id` over 30 days for
`GET /v1/users` show: `billing-svc`, `notifications-svc`, **and** `client_id=partner-acme`
(an external caller grep could never find), plus `User-Agent: acme-ios/4.2`.

**Step 3 — external records.** Partner registry confirms `partner-acme` (a B2B partner).
App-store analytics show `acme-ios` 4.2 on 38% of installs and a tail back to 3.9 — a mobile
consumer that cannot be force-upgraded.

**Step 4 — register all three confirmed consumers.** `consumers.json`:

```json
[
  { "id": "billing-svc", "type": "internal",
    "uses_operations": ["GET /v1/users", "GET /v1/users/{id}"],
    "contact": "team-billing@acme.com", "repo": "github.com/acme/billing-svc",
    "hard_to_migrate": false, "status": "pending",
    "discovery": { "method": "grep+telemetry", "confidence": "high",
      "evidence": "billing-svc/src/clients/users.py:14; logs client_id=billing-svc",
      "last_verified": "2026-06-23" } },

  { "id": "notifications-svc", "type": "internal",
    "uses_operations": ["GET /v1/users"],
    "contact": "team-platform@acme.com", "repo": "github.com/acme/notifications-svc",
    "hard_to_migrate": false, "status": "pending",
    "discovery": { "method": "grep+telemetry", "confidence": "high",
      "evidence": "notifications-svc/internal/users_client.go:22; logs",
      "last_verified": "2026-06-23" } },

  { "id": "partner-acme", "type": "partner",
    "uses_operations": ["GET /v1/users"],
    "contact": "integrations@partner-acme.example", "repo": null,
    "hard_to_migrate": true, "status": "pending",
    "discovery": { "method": "telemetry+partner-registry", "confidence": "high",
      "evidence": "gateway logs client_id=partner-acme; partner registry row #4471",
      "last_verified": "2026-06-23" } },

  { "id": "mobile-ios", "type": "mobile",
    "uses_operations": ["GET /v1/users"],
    "contact": "team-mobile@acme.com", "repo": "github.com/acme/ios-app",
    "hard_to_migrate": true, "status": "pending",
    "discovery": { "method": "telemetry+appstore-analytics", "confidence": "medium",
      "evidence": "User-Agent acme-ios/4.2..3.9; 38% on 4.2, long tail to 3.9",
      "last_verified": "2026-06-23" } }
]
```

```bash
python3 scripts/snapshot_registry.py \
  --registry .api-governor/contract-registry.json \
  --api users --spec openapi.json --protocol rest --consumers consumers.json
```

**Result.** Four consumers registered. When `classify_changes.py` runs on the `email` rename,
its `affected_consumers` are computed by intersecting the delta's operation (`GET /v1/users`)
with each consumer's `uses_operations` → **all four** are named affected. Two are
`hard_to_migrate: true`, which forces the longer public/mobile window in Phase 3. The gate now
operates on real blast radius, exactly as designed.

---

## 7. Confidence & gaps — never claim coverage you cannot prove

Discovery is structurally incomplete: external consumers, dynamically-built URLs, reflection,
and config-driven hosts all evade static search. **You must state the residual uncertainty
rather than imply the list is exhaustive.** This mirrors the golden rule against presenting a
derived artifact as authoritative.

### 7.1 Per-consumer confidence

Record `discovery.confidence` on every consumer:

| Confidence | Criterion |
|---|---|
| `high` | Two independent signals (e.g. grep call-site + telemetry traffic), or wire-level identity (gRPC FQ method, partner registry row + active traffic). |
| `medium` | One strong signal (telemetry traffic, generated-client import) but not corroborated. |
| `low` | A weak/ambiguous lead (base-URL hit only, single fuzzy grep match). Register it anyway (asymmetric cost) but mark it for confirmation. |

### 7.2 Coverage statement (always emit)

When you report the consumer set, attach an explicit coverage caveat. Template:

> **Consumer coverage:** 4 consumers registered for `users` (2 internal high-confidence,
> 1 partner high, 1 mobile medium). **Sources:** monorepo grep + 30-day gateway telemetry +
> partner registry + app-store analytics. **Known gaps:** (a) partners that did not call
> `GET /v1/users` in the 30-day telemetry window are not visible; (b) any consumer building
> the URL dynamically from config was not caught by grep; (c) mobile install tail beyond the
> analytics retention horizon is estimated, not enumerated. **Confidence the list is
> complete: medium.** Recommend a longer deprecation window and active deprecation-header
> signaling to surface unknown consumers before sunset.

### 7.3 Smoke-out tactics for unknown consumers

You cannot register what you cannot find — so make unknown consumers *announce themselves*
during the deprecation window (the window is partly a discovery mechanism, not only a grace
period):

- Emit `Deprecation` / `Sunset` headers on the old surface (see
  `references/deprecation-and-sunset-policy.md`) so any client logging them surfaces.
- Add a **deprecation-usage metric**: counter incremented on every call to the deprecated
  field/endpoint, labeled by `client_id`/`User-Agent`. Watching it trend toward zero is the
  empirical proof that no unknown consumer remains.
- Consider a **brownout / dark-launch**: brief, scheduled, announced periods where the
  deprecated surface returns an error, to flush out callers who ignored headers. Never at
  sunset itself; well before, with comms.
- For the sunset gate: a consumer that *appears* in deprecation-usage telemetry but is not in
  the registry is an undiscovered consumer — **block the retirement and register it** before
  proceeding. Non-zero deprecation-usage from an unknown caller is itself a gate failure.

### 7.4 Reconciliation rule

If, at any phase, reality reveals a consumer the registry lacks (a brownout flushes out a
caller, telemetry shows new traffic, a partner files a ticket): **drop to Phase 0, register
the consumer, set its status `pending`, and re-run the relevant gate.** The registry is the
single source of truth — reconcile reality *into* it before advancing. Never wave through a
sunset on the theory that the missing consumer "probably doesn't matter."
