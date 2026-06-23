# Breaking-vs-Additive Catalog

> **Role.** This is the **data** that the classification algorithm
> (`references/change-classification-rules.md`) operates on, and the lookup table that
> `scripts/classify_changes.py` encodes. It is the single most load-bearing reference in the
> skill: deterministic classification depends on every identical delta resolving to the same
> severity, every time. When you classify a delta, find its row here first; do **not** reason
> from memory or "vibe."

## How to read this catalog

Every delta resolves to one of three **severity** labels, defined relative to a single
discriminating question:

> **Can an existing, conformant consumer that worked before still work unchanged after this
> ships?**

| Severity | Meaning | Discriminating answer | Gate verdict |
|----------|---------|-----------------------|--------------|
| **additive** | Backward-compatible. Old consumers keep working with zero changes. | Yes, unchanged. | Pass + changelog note. No version bump, no sunset date, no migration tickets. |
| **behavioral** | Same shape, different *semantics* (values, ordering, timing, defaults). Old consumers parse the response but may *act on it wrongly*. | Yes structurally, but the meaning changed underneath them. | Pass **only with explicit human sign-off recorded in the registry** (`classify_changes.py` exit 3 until recorded). |
| **breaking** | Old consumers will fail: parse error, validation error, missing data, or rejected request. | No. | **BLOCK** at the compatibility gate unless a registered migration path exists. Requires version/deprecation strategy + absolute sunset date + per-consumer tracking. |

**Position matters.** The same structural change classifies differently depending on whether it
lives in a **request** (data the consumer *sends*) or a **response** (data the consumer
*receives*). This is the source of most misclassification. Every row below specifies position.

**Default-to-strict.** Where a delta *could* be safe under favorable assumptions (tolerant
readers, no consumer uses the field, etc.) but you cannot *prove* it, the catalog defaults to
the stricter severity. You may downgrade only with evidence recorded in the registry. See
§5 *Tolerant-reader caveats*.

**Column legend for the tables.**

- **Delta** — the change being made.
- **Position** — `request` (input the consumer sends) / `response` (output the consumer reads) /
  `schema` (a shared/component schema — classify by where it is *used*; if used in both, take the
  stricter) / `transport` (status, headers, auth, content-type, paths).
- **Default severity** — the label to apply absent contradicting registry evidence.
- **Notes / exceptions** — context modifiers, the *why*, and when severity shifts.

---

## §1. REST / OpenAPI delta catalog

### §1.1 Fields and properties

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Remove a field | response | **breaking** | Consumers that read it now get `null`/`undefined`; strict-typed clients (generated SDKs, mobile) fail to deserialize. Always breaking for response. |
| Remove a field | request | **additive** | The server simply stops requiring/accepting input it no longer needs. Safe *unless* the field was required and removing it changes server behavior (then **behavioral**), or it was being echoed back in a response. |
| Rename a field | response | **breaking** | A rename is *remove old + add new*. Old consumers lose the old key. Never additive. Migrate via **parallel fields** (keep old, add new, deprecate old) — see `versioning-strategies.md`. |
| Rename a field | request | **breaking** | Consumers send the old key; the server no longer reads it → silent data loss or validation failure. Accept both keys during the deprecation window. |
| Add an optional field | response | **additive** | Old consumers ignore unknown keys (assuming tolerant readers). Still gets a changelog note. |
| Add a **required** field | response | **additive** | "Required in response" only constrains the *producer*; consumers gain data they may ignore. Additive. |
| Add an optional field (with default or nullable) | request | **additive** | Old consumers omit it; server applies the default. Safe. |
| Add a **required** field | request | **breaking** | Old consumers don't send it → request rejected with validation error. Classic silent breakage. Make it optional-with-default first, deprecate the absence, then tighten later. |
| Make an optional field **required** | request | **breaking** | Same as adding a required field: existing callers omitting it now fail. |
| Make a required field optional | request | **additive** | Strictly loosens what callers must send. Safe. |
| Make a required field optional | response | **breaking** | Consumers that assumed the field is always present now get `null`/missing → NPEs, deserialization failures in non-nullable typed clients. See the **asymmetry rule** in §4. |
| Make an optional field required | response | **additive** | Producer now always sends it; consumers that handled its absence still work. Safe (the inverse of the row above). |
| Reorder fields in an object | response | **additive** | JSON object key order is not significant. **Exception:** if the contract is positional (CSV, fixed-layout, some XML, protobuf via field *number* not position — see §3), reordering is **breaking**. |

### §1.2 Types, formats, and validation

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Narrow a type (e.g. `string` → `integer`, `number` → `integer`, `string` → `enum`) | response | **breaking** | Consumers parsing the old type fail. `"42"` → `42` breaks string parsers; arbitrary `string` → fixed `enum` breaks readers expecting free text. |
| Narrow a type | request | **breaking** | Server now rejects inputs it used to accept. Existing callers sending the old (wider) type get validation errors. |
| Widen a type (e.g. `integer` → `number`, `enum` → `string`, `string` → `string|null`) | response | **breaking** | Counter-intuitive but true: typed/generated clients declared the narrow type; receiving the wider type (e.g. a float where they expected an int, or `null` where non-null) fails strict deserializers. Tolerant dynamically-typed consumers may survive → may downgrade to **behavioral** only with evidence. |
| Widen a type | request | **additive** | Server accepts a superset of inputs; old callers' inputs still valid. Safe. |
| Change `format` (e.g. `date` → `date-time`, `int32` → `int64`, `email` → free `string`) | response | **breaking** | Format encodes a parse contract. `2026-01-01` → `2026-01-01T00:00:00Z` breaks date parsers; `int32` → `int64` overflows 32-bit fields in mobile/embedded clients. |
| Change `format` | request | **behavioral** to **breaking** | If the server now requires the new format, old callers fail (**breaking**). If it accepts both, the *interpretation* may shift (**behavioral**). Default **breaking** unless dual-accept is proven. |
| Tighten validation (add/lower `maxLength`, add `pattern`, lower `maximum`, raise `minimum`, add `required`, smaller `maxItems`) | request | **breaking** | Inputs that were valid yesterday are rejected today. The most common "we didn't think it was breaking" breakage. |
| Loosen validation (raise `maxLength`, remove `pattern`, raise `maximum`, lower `minimum`, larger `maxItems`) | request | **additive** | Strictly accepts more. Safe. |
| Tighten validation | response | **additive** | Producer constrains its *own* output; consumers receive a subset of previously-possible values. Safe to existing readers. |
| Loosen validation | response | **breaking** | Consumers that relied on the old constraint (e.g. assumed `maxLength: 32` and sized a DB column / UI field) now receive out-of-range values and overflow/truncate. Default **breaking**; downgrade to **behavioral** only if no consumer enforces the constraint. |
| Change nullability: non-null → nullable | response | **breaking** | Consumers must now handle `null` they never expected. See §4. |
| Change nullability: nullable → non-null | response | **additive** | Producer guarantees more; readers handling `null` still work. |
| Change nullability: nullable → non-null | request | **breaking** | Callers sending `null` (valid before) are now rejected. See §4. |
| Change nullability: non-null → nullable | request | **additive** | Callers may now omit/null it; old callers sending a value still valid. |
| Change default value of an optional field | request | **behavioral** | Shape unchanged; callers omitting the field now get different server behavior. Requires human sign-off. |

### §1.3 Enums

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Add an enum value | response | **breaking** | Consumers with exhaustive `switch`/`match` or strict enum deserializers (generated SDKs, many statically-typed clients) reject or crash on the unknown value. Tolerant consumers with a default/`UNKNOWN` arm survive → downgrade to **behavioral** only if *all* consumers are proven tolerant. Document the new value loudly regardless. |
| Add an enum value | request | **additive** | Server accepts a new input it didn't before; old callers send the old set and still work. Safe. |
| Remove an enum value | response | **breaking** | Only if it was previously emittable. Consumers may have logic keyed on it; its disappearance can break exhaustive handling expectations *and* indicates a behavior change. Treat as breaking; couple with deprecation. |
| Remove an enum value | request | **breaking** | Callers still sending the removed value now get validation errors. |
| Rename an enum value | request or response | **breaking** | Rename = remove + add. Breaks both directions. |
| Reorder enum values | any | **additive** | Order is not semantic in JSON enums. **Exception:** protobuf/gRPC enums where a *number* is implicitly assigned by position — there, treat as **breaking** (see §3). |

### §1.4 Endpoints, paths, methods

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Add a new endpoint / path | transport | **additive** | Pure addition; nobody calls it yet. Changelog note only. |
| Add a new method to an existing path (e.g. add `PATCH`) | transport | **additive** | New capability; existing methods untouched. |
| Remove an endpoint / path | transport | **breaking** | Callers get `404`/`405`. Deprecate with `Sunset` header, parallel-run, then retire via the sunset gate. |
| Remove a method from a path | transport | **breaking** | Callers of that method get `405 Method Not Allowed`. |
| Change a path (rename, restructure, add/remove path segment or required path param) | transport | **breaking** | Old URL → `404`. A path rename is remove + add. Use redirects or parallel paths during the window. |
| Make a query/path parameter required | request | **breaking** | See §1.1 "make optional required." |
| Add an optional query parameter | request | **additive** | Old callers omit it. Safe. |
| Remove a query parameter the server read | request | **behavioral** to **additive** | If ignoring it silently changes results, **behavioral**; if the server already ignored it, **additive**. Default **behavioral**. |

### §1.5 Status codes, content types, errors

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Change a success status code (e.g. `200` → `204`, `200` → `201`, `201` → `200`) | transport | **breaking** | Clients branch on status. `200`→`204` removes the body entirely → consumers parsing JSON get nothing. Strict clients treating only `200` as success break on `201`. |
| Change an error status code (e.g. `400` → `422`, `404` → `410`) | transport | **breaking** | Clients with error-handling keyed on specific codes mis-route. Default breaking; downgrade only if all consumers treat any 4xx identically (rare, must be proven). |
| Add a new possible status code (e.g. now also returns `429`) | transport | **behavioral** | Clients receive a status they never saw; well-built ones handle the class (4xx/5xx) but behavior changes. Sign-off required. |
| Remove a status code the API could return | transport | **additive** (usually) | One fewer outcome; existing handlers for it become dead but don't break. **Exception:** if removing it means a *different* code now appears instead, classify *that* substitution (often **breaking**). |
| Change `Content-Type` (e.g. `application/json` → `application/xml`, or add a charset requirement) | transport | **breaking** | Consumers parse by content type. A swap breaks every parser. Adding a *new alternative* content type via negotiation is **additive**. |
| Change the error response **schema** (rename/remove error fields, change `code`/`message` shape) | response | **breaking** | Consumers parse error bodies for `code`, `message`, `details`. Treat the error envelope as a real contract — it breaks like any response schema. |
| Add an optional field to the error schema | response | **additive** | Same rule as adding an optional response field. |

### §1.6 Auth, headers, pagination, semantics

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Change auth scheme (e.g. API key → OAuth2, add a required scope, require a new header) | transport | **breaking** | Existing credentials/flows stop working → `401`/`403`. Always breaking; needs a parallel-auth window. |
| Add an optional request header the server may read | request | **additive** | Old callers omit it. Safe. |
| Require a previously-optional request header | request | **breaking** | Callers omitting it now rejected. |
| Remove/rename a **response** header consumers read (e.g. `X-RateLimit-Remaining`, a custom `X-Total-Count`) | response | **breaking** | Consumers keyed on the header lose it. Treat response headers as part of the contract. |
| Change pagination model (offset→cursor, page-size cap, default page size, response envelope) | response | **breaking** | Consumers' paging loops break: cursors aren't offsets; a new envelope changes where items live; a lower page-size cap silently truncates result sets. Almost always breaking. |
| Change default sort/ordering of a collection | response | **behavioral** | Same shape, different order. Consumers relying on order (taking "the first" item, diffing pages) get wrong results. Sign-off required; document explicitly. |
| Change the **meaning** of an existing value (e.g. `status: "active"` now also covers trialing; an amount switches from cents to dollars; a timestamp switches from local to UTC) | response | **behavioral** to **breaking** | Shape identical, semantics changed — the most dangerous class because diffs *look* clean. Unit/timezone/encoding changes that re-scale or re-interpret values default to **breaking** (e.g. cents→dollars silently divides every amount by 100). Pure meaning-broadening with the same encoding is **behavioral**. Always require sign-off and a loud changelog. |
| Tighten rate limits / quotas | transport | **behavioral** | Not a shape change; previously-working call patterns now hit `429`. Sign-off + advance notice. |

---

## §2. GraphQL SDL delta catalog

GraphQL has **no global versioning** — the schema evolves in place (additive + `@deprecated`).
That makes correct per-delta classification *more* important: there is no `/v2/` to hide behind.
The dominant subtlety is the **input/output nullability asymmetry** (§4): adding `!` is safe on
*input* but breaking on *output*, and removing `!` is the reverse.

| Delta | Position | Default severity | Notes / exceptions |
|-------|----------|------------------|--------------------|
| Add a new type | schema | **additive** | Nothing references it yet. |
| Add a field to an object/interface type | output | **additive** | Clients request fields explicitly; an unrequested field is never sent. Safe. |
| Remove a type | schema | **breaking** | Any query/fragment naming it fails to validate. |
| Remove a field | output | **breaking** | Queries selecting it fail validation. Deprecate first via `@deprecated`. |
| Rename a field or type | schema | **breaking** | Rename = remove + add; existing operations break. |
| Change a field's output type (e.g. `String` → `Int`, `User` → `Account`) | output | **breaking** | Clients parse the declared type. |
| **Output** field `T` → `T!` (nullable → non-null) | output | **additive** | Server promises *more* (always present). Clients handling null still work. |
| **Output** field `T!` → `T` (non-null → nullable) | output | **breaking** | Clients that assumed non-null now must handle `null`; a `null` in a non-null position propagates errors up the response tree in spec-compliant clients. |
| **Input** field / argument `T` → `T!` (nullable → non-null) | input | **breaking** | Clients omitting it (valid before) now fail validation. |
| **Input** field / argument `T!` → `T` (non-null → nullable) | input | **additive** | Loosens requirements; old clients still valid. |
| Add a **nullable** argument to a field | input | **additive** | Clients may omit it. Safe. |
| Add a **non-null** argument (no default) to a field | input | **breaking** | Existing queries lacking it fail validation. Add it nullable or with a default instead. |
| Add a non-null argument **with a default value** | input | **additive** | Omitting clients get the default. Safe. |
| Add an enum value | output | **breaking** (default) | A returned value clients don't know about; exhaustive client-side handling and strict codegen enums break. Downgrade to **behavioral** only if all consumers tolerate unknown enum values. |
| Add an enum value | input | **additive** | Server accepts a new input; old clients send the old set. |
| Remove an enum value | input or output | **breaking** | Input: clients sending it fail. Output: a previously-returnable value vanishes (handling/behavior break). |
| Deprecate a field/enum value (`@deprecated(reason: "...")`) | any | **additive** | Pure signal; the field still resolves. This is the *correct* first step before any removal. |
| Add a field to an `input` type as **required** (non-null, no default) | input | **breaking** | Existing mutations omitting it fail. |
| Add an optional field to an `input` type | input | **additive** | Safe. |
| Remove a member from a `union` | output | **breaking** | Clients with `... on RemovedType` fragments break. |
| Add a member to a `union` | output | **breaking** (default) | Clients without a `__typename` default arm may not handle the new type. Downgrade to **additive** only if clients always provide a fallback. |
| Add a field requirement to an `interface` | schema | **breaking** | All implementing types and selections must comply. |
| Remove/relax an `interface` field | schema | **breaking** | Selections via the interface that relied on the field break. |
| Change/remove a directive's definition or arguments | schema | **breaking** | Operations and SDL using it fail to validate. |
| Federation: change `@key`, `@requires`, `@external`, or break supergraph composition | schema | **breaking** | Even a locally-valid subgraph change can fail *supergraph composition*, taking down the whole gateway. Validate with composition, not just per-subgraph SDL. See `graphql-grpc-specifics.md`. |

---

## §3. protobuf / gRPC delta catalog

protobuf has two distinct compatibility planes; classify against **both**:

- **Wire compatibility** — can old and new binaries exchange serialized bytes without corruption?
  Governed by **field numbers** and **wire types**. This is what `buf breaking --config WIRE`
  checks.
- **Source / JSON compatibility** — does generated code still compile, and does JSON mapping
  (protobuf→JSON via field *name*) stay stable? Governed by field *names*, RPC names, package
  paths. Checked by `buf breaking --config FILE` / `WIRE_JSON`.

> **Field numbers are sacred.** The field *number*, not its name or position, is the wire
> identity. Changing a number, or reusing a freed number for a different field/type, is the
> canonical protobuf foot-gun.

| Delta | Plane | Default severity | Notes / exceptions |
|-------|-------|------------------|--------------------|
| Add a new field (new, unused number) | wire + source | **additive** | Old binaries ignore unknown fields; new ones default. The protobuf evolution sweet spot. |
| Remove a field **without** `reserved` | wire + source | **breaking** | The number/name is now free to be reused later → future corruption; and source referencing it stops compiling. Always pair removal with `reserved <number>; reserved "<name>";`. |
| Remove a field **with** `reserved` for its number and name | wire | **behavioral** to **breaking** | Wire-safe (the number can never be reused), but a consumer reading that field now gets the default → behavior changes. Source consumers referencing it still break (**breaking** at source). |
| **Reuse** a freed field number for a different field | wire | **breaking** | The hard one. Old serialized bytes carry the old field under that number; the new schema decodes them into the new field of a (possibly different) wire type → silent data corruption or decode error. "The old field is gone" does **not** make reuse safe. Use a fresh number and `reserved` the old one. |
| Change a field's number | wire | **breaking** | The field's wire identity changes; old data is mis-decoded. |
| Change a field's type within the **same wire type** (e.g. `int32`↔`int64`↔`uint32`↔`bool`, or `sint32`↔`sint64`) | wire | **behavioral** | Wire-compatible (varint family), but values can truncate/overflow/sign-flip → semantic risk. Sign-off required. |
| Change a field's type across **different wire types** (e.g. `int32` → `string`, `fixed32` → `int32`) | wire | **breaking** | Different wire encoding → decode failure/corruption. |
| Rename a field (number unchanged) | wire vs source/JSON | **breaking** at source/JSON; **additive** at wire | Wire ignores names, so binary clients are fine; but generated code and JSON mapping (`protobuf→JSON` uses field names) break. Default **breaking** because most stacks include JSON or codegen consumers. |
| `optional` → `repeated` (or vice versa) on a field | wire | **breaking** | Changes the wire packing/cardinality contract; decoders mismatch. |
| Add a value to an enum | wire | **breaking** (default) | Old binaries map the unknown number to the *enum default* (proto3 keeps the raw number but generated code may funnel to `UNKNOWN`/zero); exhaustive `switch` and strict consumers misbehave. Downgrade to **behavioral** only with a proven-tolerant consumer set and an `UNKNOWN = 0` convention. |
| Reuse / renumber an existing enum value | wire | **breaking** | Same sacred-number logic as fields. |
| Remove an enum value without `reserved` | wire | **breaking** | Number can be reused later; pair with `reserved`. |
| Rename an RPC method | source/JSON | **breaking** | The fully-qualified method path (`/pkg.Service/Method`) is the routing key; renaming → `UNIMPLEMENTED`. |
| Remove an RPC method | source/JSON | **breaking** | Callers get `UNIMPLEMENTED`. |
| Add an RPC method | source | **additive** | New capability; existing methods untouched. |
| Change an RPC's request or response message type | wire + source | **breaking** | The method's I/O contract changes; old stubs mismatch. Evolve the existing message additively instead. |
| Change RPC cardinality (unary ↔ server/client/bidi streaming) | wire | **breaking** | The HTTP/2 framing and generated stub signatures change entirely. |
| Rename a `package` | wire + source | **breaking** | Changes every fully-qualified type and service path → all clients fail routing/resolution. Versioned packages (`foo.v2`) are the protobuf "new version" mechanism. |
| Change `json_name` of a field | JSON | **breaking** | Breaks protobuf↔JSON consumers (grpc-gateway, JSON transcoding). |
| Move a field into/out of a `oneof` | wire | **breaking** | Changes presence semantics and generated accessors. |

---

## §4. The asymmetry rule (boxed mnemonic)

> ### Nullability / requiredness asymmetry
>
> A constraint is **breaking** when it makes the side that already exists *do more* or *get less
> than promised*. Tighten an **input**, or loosen an **output**, and you break someone.
>
> ```
>            tighten (add ! / required)     loosen (remove ! / optional)
>  OUTPUT     additive  (you promise more)   BREAKING (you promise less)
>  INPUT      BREAKING  (you demand more)    additive  (you demand less)
> ```
>
> **Mnemonic:** *"Be liberal in what you accept, conservative in what you send."* (Postel's law,
> as a compatibility rule.)
> - **Inputs** (request bodies, request params, GraphQL arguments, mutation input fields):
>   loosening is safe, **tightening breaks callers**.
> - **Outputs** (response bodies, response fields, GraphQL object fields, RPC response messages):
>   tightening is safe, **loosening breaks readers**.
>
> The exact same edit — adding `!` / `required` / non-null — is **additive on an output** and
> **breaking on an input**. Always determine position *before* classifying nullability or
> requiredness changes.

This single rule resolves the most-misclassified deltas across all three protocols:
OpenAPI `required`/`nullable`, GraphQL `T` vs `T!`, and protobuf `optional`/presence changes.

---

## §5. Tolerant-reader caveats (when "breaking" is *actually* safe — and why you still default to breaking)

A **tolerant reader** ignores fields, enum values, and status nuances it doesn't recognize, and
codes defensively (handles unexpected `null`, has a default `switch` arm, treats any 2xx as
success). For a perfectly tolerant consumer set, several "breaking" rows above are in practice
harmless — most notably **adding a response field** and **adding a response enum value**.

**Why the catalog still defaults to breaking for the at-risk rows:**

1. **You rarely control all consumers.** Generated SDKs, statically-typed clients, and shipped
   mobile apps frequently use *strict* deserializers that reject unknown fields or unknown enum
   values. You cannot force-upgrade a mobile app already on a user's phone (mark such consumers
   `hard_to_migrate: true`).
2. **Tolerance is a property of each consumer, not of the change.** The same enum addition is
   safe for a JS client with a default arm and fatal for a Swift client with an exhaustive
   `enum`. Severity is set by the *strictest* affected consumer.
3. **Silent corruption beats loud failure.** A behavioral breakage (cents→dollars, timezone
   flip, ordering change) often passes a tolerant reader and corrupts data downstream — worse
   than a clean parse error. Tolerance does not protect against semantic changes.

**Downgrade protocol (the only sanctioned way to relax a default):**

You may downgrade a delta below its catalog default **only** when *all* of the following hold,
and you record the evidence in the registry on the change entry:

- [ ] Every consumer in the registry for the affected operation is enumerated (no `unknown` /
      `discovery_incomplete` gap — see `consumer-discovery.md`).
- [ ] Each consumer is demonstrably tolerant of *this specific* delta (e.g. uses a documented
      tolerant deserializer; has a default enum arm; ignores unknown fields), with a source/repo
      reference.
- [ ] No `hard_to_migrate` consumer is among them, **or** that consumer is independently proven
      tolerant.
- [ ] The downgrade and its justification are written to the change's `migration_path` /
      sign-off fields so the audit trail explains why policy was relaxed.

Absent any one of these, **keep the default severity**. "Probably tolerant" is not evidence; the
gate is deterministic, not optimistic.

---

## §6. Worked examples (delta → severity → consumers → verdict)

These show the catalog feeding the classifier end-to-end. The output JSON shape matches
`scripts/classify_changes.py` (see `references/change-classification-rules.md` §7).

### Example A — REST response field rename (the canonical breaking case)

**Delta:** rename `email` → `email_address` in the `GET /v1/users` response.
**Lookup:** §1.1 "Rename a field / response" → **breaking** (rename = remove + add).
**Affected operation:** `GET /v1/users`.
**Affected consumers (from registry `consumers[].uses_operations`):** `billing-svc` (internal),
`partner-acme` (partner), `mobile-ios` (mobile, `hard_to_migrate: true`).

```json
{
  "delta": "rename field email -> email_address",
  "position": "response",
  "severity": "breaking",
  "affected_operations": ["GET /v1/users"],
  "affected_consumers": ["billing-svc", "partner-acme", "mobile-ios"],
  "catalog_ref": "§1.1 rename-field-response",
  "downgrade_eligible": false
}
```

**Verdict:** compatibility gate **BLOCKS** (no registered migration path). Remedy: add
`email_address` alongside `email` (parallel fields), mark `email` deprecated with an absolute
`sunset_at`, set a public/mobile-appropriate (longer) window, open per-consumer tickets, track
each in the registry.

### Example B — REST add optional response field (the contrast / additive case)

**Delta:** add optional `nickname` to the `GET /v1/users` response.
**Lookup:** §1.1 "Add an optional field / response" → **additive**.
**Verdict:** compatibility gate **PASSES**. No version bump, no sunset date, no migration tickets
— a **changelog note only** (Keep-a-Changelog `Added`). Over-gating an additive change is itself
a failure mode; do not invent a `/v2/`.

### Example C — GraphQL output nullability tightening

**Delta:** `User.email: String` → `User.email: String!`.
**Lookup:** §2 "**Output** field `T` → `T!`" → **additive** (server promises more; §4 asymmetry).
**Verdict:** **PASSES**. Counter-case to be careful of: had this been the *input* argument
`email: String` → `email: String!`, the same `!` would be **breaking**. And the *inverse* on
output — `String!` → `String` — would be **breaking**. Recommend GraphQL field evolution (no
`/v2/`).

### Example D — gRPC field-number reuse

**Delta:** remove field `int32 old_flag = 3;`, then add `string new_token = 3;` (reusing `3`).
**Lookup:** §3 "Reuse a freed field number" → **breaking** (wire corruption; numbers are sacred).
**Verdict:** **BLOCKS.** "The old one's gone" does not make reuse safe — old serialized bytes
still carry data under number `3`. Remedy: assign a fresh number (`string new_token = 4;`) and
`reserved 3; reserved "old_flag";`. Wire `buf breaking --against '.git#branch=main'` in CI.

### Example E — REST behavioral change (looks clean, isn't)

**Delta:** the `amount` field in `GET /v1/invoices` switches from cents (`1099`) to dollars
(`10.99`); JSON shape unchanged.
**Lookup:** §1.6 "Change the meaning of an existing value" (unit re-scale) → **breaking**
(silent division by 100).
**Verdict:** the structural diff is empty, so an oasdiff-only check would **miss this entirely** —
exactly the gap the governor closes. Requires human sign-off recorded in the registry, a loud
changelog `Changed` entry, and consumer notification even though no field was added or removed.

---

## §7. Quick severity reference (cheat sheet)

When you need the answer in one line, reach for this — then confirm against the full row above.

- **Almost always breaking:** remove/rename anything a consumer reads or sends; narrow a type;
  change a status code, content-type, auth, path, or error schema; tighten request validation;
  loosen response validation; change pagination; reuse a protobuf field number; remove without
  `reserved`.
- **Position-flips (use the §4 asymmetry):** required/non-null *added to input* = breaking but
  *added to output* = additive; nullable *added to output* = breaking but *added to input* =
  additive.
- **Almost always additive:** add a new endpoint/type/method; add an optional **response** field;
  add an optional/defaulted **request** param; add an enum value to a **request**; loosen request
  validation; add a new protobuf field with a fresh number; `@deprecated`.
- **Behavioral (shape same, meaning changed → sign-off):** default-value change; ordering/sort
  change; unit/timezone/encoding shift; same-wire-type protobuf numeric change; new optional
  status code; tightened rate limits.
- **The trap to remember:** a clean structural diff does **not** mean safe — behavioral changes
  (Example E) pass every diff tool and still break consumers. That is precisely why the governor
  classifies by policy and gates by state, instead of just running a diff.
