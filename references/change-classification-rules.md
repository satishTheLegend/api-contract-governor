# Change Classification Rules

> **Role of this file.** This is the *algorithm*. It tells you **how** to turn a structural diff into a severity verdict, who is affected, and what the gate should do. The *data* — the exhaustive "is this specific delta breaking?" lookup — lives in `references/breaking-vs-additive-catalog.md`. This file calls into that catalog; it does not restate it.
>
> **Load this file when:** you are at **Phase 1 (Detect & Classify Change)** or **Phase 2 (Compatibility Gate)** of the lifecycle, i.e. you have a structural diff (`scripts/diff_contract.py` output) and need to assign each delta a severity, name affected consumers, and decide the gate verdict.
>
> **Non-negotiable:** Classification is by **policy, not vibe.** The same delta must always classify the same way given the same context. If you find yourself "feeling" that a removal is probably fine, stop — look it up in the catalog and apply the modifiers below. Identical input ⇒ identical output. That determinism is what lets `scripts/classify_changes.py` and your prose reasoning agree, and what lets the verdict run as a CI merge-blocker.

---

## §1. Classification taxonomy

Every delta resolves to exactly one of three severities. The definitions are operational, not aesthetic — each has a single discriminating question.

### `additive`
**Definition:** A delta that an existing, conformant consumer — one that was working against the baseline contract — can ignore and continue working **unchanged**, with **identical observable behavior** on the data it already consumed.

**Discriminating question:** *Can every existing conformant consumer keep running, untouched, with no behavior change on the paths/fields it already used?*
If **yes** → `additive`.

Examples: adding a new endpoint, adding an optional response field, adding an optional request parameter that has a server-side default.

### `behavioral`
**Definition:** A delta where the **shape** of the contract (types, fields, status codes, signatures) is unchanged, but the **semantics** change — same wire format, different meaning. Existing consumers keep parsing successfully but may now behave incorrectly because an assumption they encoded silently broke.

**Discriminating question:** *Does the contract shape stay identical, yet a value, ordering, default, side effect, or meaning that a reasonable consumer relied on now differs?*
If **yes** → `behavioral`.

Examples: changing a default value, changing sort order of a list, changing pagination semantics (page size, cursor meaning), changing rounding/precision of a numeric field, changing the timezone a timestamp is expressed in, changing rate-limit thresholds, changing what a 200 actually *means* (e.g. now returns partial results).

> Behavioral changes are the most dangerous to *miss* because no schema diff flags them. A purely structural diff tool (oasdiff, buf) will report **no change** — the JSON Schema is byte-identical. This is precisely the gap the governor fills. When a diff comes back "clean" but you know semantics moved, you must classify `behavioral` manually and route it to human sign-off.

### `breaking`
**Definition:** A delta that can cause an existing, conformant consumer to **fail, malfunction, or receive data it cannot correctly process** without that consumer changing its code.

**Discriminating question:** *Could a consumer that was conformant against the baseline now error, crash, deserialize incorrectly, or get a response/accept a request it cannot handle — without changing its code?*
If **yes** → `breaking`.

Examples: removing or renaming a response field, narrowing a type, making an optional request param required, changing a status code, removing an enum value from a response, reusing a protobuf field number, tightening validation that previously-valid payloads no longer pass.

### The taxonomy in one table

| Severity | Shape changes? | Existing consumer keeps working unchanged? | Default gate verdict |
|---|---|---|---|
| `additive` | Yes (additions only) | **Yes**, identical behavior | **PASS** + changelog note |
| `behavioral` | **No** (shape identical) | Parses, but may behave wrong | **PASS only with recorded human sign-off** |
| `breaking` | Yes (removal/narrowing/tightening) | **No** — may fail or misread | **BLOCK** unless a registered migration path exists |

> **Tie-break rule.** If a single delta plausibly maps to more than one severity, take the **most severe**. `breaking` > `behavioral` > `additive`. The cost of over-classifying is a changelog note nobody reads; the cost of under-classifying is a production outage in a consumer you don't own.

---

## §2. The classification decision tree

Run this tree **once per delta** emitted by `scripts/diff_contract.py`. A delta is one structural change: `{path, kind, position, before, after}`.

```text
START: one delta {path, kind, position, before, after}

1. IDENTIFY the delta type.
   Map (kind, position) → a catalog row key, e.g.:
     kind=removed, position=response.schema.property   -> "remove response field"
     kind=changed, position=request.param.required      -> "optional->required request param"
     kind=added,   position=response.schema.enum        -> "add enum value (response)"
   (Protocol-specific keys for GraphQL/gRPC: see breaking-vs-additive-catalog §2/§3.)

2. LOOK UP the default severity in breaking-vs-additive-catalog.md.
   This gives a BASE severity. Do not stop here.

3. APPLY CONTEXT MODIFIERS (see §3). In order:
     a. Position modifier      (request vs response — flips enum/nullable rules)
     b. Required/optional       (optional additions are softer; required additions harder)
     c. Reader tolerance        (strict reader => removals/additions hit harder)
     d. Consumer type           (mobile/SDK/public => cannot force-upgrade => upgrade severity)
     e. Default-value/semantic   (shape same but meaning moved => promote to behavioral)
   Each modifier can only EQUAL or RAISE severity, except the explicit
   tolerant-reader downgrade in §3.3, which requires PROOF (see guardrail).

4. RESOLVE AFFECTED OPERATIONS.
   The delta's path names one or more operations (e.g. GET /v1/users,
   Query.user, users.v1.UserService/GetUser). Record them.

5. RESOLVE AFFECTED CONSUMERS (see §4).
   For each affected operation, intersect with registry consumers[].uses_operations.
   Record the consumer ids. If usage data is missing => assume ALL consumers
   are affected and flag confidence=low.

6. EMIT a classified delta:
   { delta, severity, affected_operations[], affected_consumers[], rationale,
     catalog_rule_id, modifiers_applied[], confidence }

7. AFTER ALL DELTAS: the change's overall severity = MAX over all deltas.
   Feed overall severity + per-delta records to the gate (§5).
```

> **Why the tree is ordered this way.** Catalog lookup gives an objective base. Modifiers only ever *raise* severity (with one proof-gated exception), so the tree can never accidentally talk itself *out of* a breaking verdict through a chain of "well, actually" reasoning. The only path to a downgrade is the explicit, evidence-backed tolerant-reader rule.

---

## §3. Context modifiers

The same structural delta classifies differently depending on context. These modifiers are applied in the order shown in the tree. Each row states the modifier, the rule, and **why**.

### §3.1 Position modifier (request vs response)

The single most error-prone axis. The catalog stores base rules; position flips several of them.

| Delta | In **request** (input) | In **response** (output) |
|---|---|---|
| Add a field | If **optional/defaulted** → `additive`. If **required** → `breaking` (old clients omit it). | `additive` (old clients ignore unknown fields — assuming tolerant readers; see §3.3). |
| Remove a field | `additive` for clients (they can stop sending it), but **behavioral/breaking for the server** if it changes behavior; default `behavioral`. | `breaking` (consumers may read it). |
| Add enum value | `additive` (server now accepts more inputs). | `breaking` (consumers may not handle the new value). |
| Remove enum value | `breaking` (clients may still send it). | `behavioral`→`breaking` (server no longer emits it; consumers expecting exhaustiveness can be left in a dead branch). Default `breaking`. |
| Nullable → non-null | `breaking` (server now rejects nulls clients sent). | `additive` (consumers tolerate a value where they handled null). |
| Non-null → nullable | `additive` (server still accepts non-null). | `breaking` (consumers may not handle null). |

> **The asymmetry mnemonic** (also boxed in catalog §4): *Tighten the input or loosen the output is the dangerous direction.* Required-er inputs break senders; nullable-er / fewer outputs break readers. Memorize: **"Strict in, loose out = break."** Inputs break when you demand more; outputs break when you promise less.

### §3.2 Required / optional modifier

| Situation | Effect |
|---|---|
| New **request** field/param is **optional with a server default** | Keeps `additive`. |
| New **request** field/param is **required** (no default) | Promote to `breaking` — existing callers omit it and now fail validation. |
| Existing optional request param → **required** | `breaking`. |
| Existing required request param → **optional** | `additive` (callers may still send it). |
| Existing required **response** field → **optional/nullable** | `breaking` (readers assumed it was always present). |

### §3.3 Reader-tolerance modifier (and its guardrail)

A *tolerant reader* ignores unknown fields and does not assert exhaustiveness. A *strict reader* rejects unknown fields, validates against a closed schema, or `switch`es exhaustively over enums with no default branch.

| Consumer reader type | Effect on additions | Effect on removals |
|---|---|---|
| **Tolerant** (e.g. ignores unknown JSON keys) | Response-field additions are safe (`additive`). | Removals still `breaking` (the field they read is gone). |
| **Strict** (closed schema, `additionalProperties:false`, generated typed client failing on unknown) | Even **response-field additions can be `breaking`** — a strict client rejects the unexpected key. | Removals `breaking`. |

> **GUARDRAIL — the tolerant-reader downgrade requires proof.** You may downgrade a normally-`breaking` delta to `additive` *only* when you have **evidence** that **every** affected consumer is a tolerant reader. Evidence means: documented client behavior, a contract test proving tolerance, or a known SDK with `ignoreUnknownFields=true`. **Absent proof, default to the strict assumption** (i.e. keep the higher severity). You cannot assume tolerance into existence to make a number go green. If you cannot enumerate the consumers (Phase 0 incomplete), you have no proof — keep it breaking.

### §3.4 Consumer-type modifier (force-upgradeability)

Some consumers can be redeployed the same day; some are running in users' pockets and will *never* fully upgrade.

| Consumer `type` (registry) | Force-upgrade possible? | Modifier |
|---|---|---|
| `internal` (your services) | Yes — you control deploy | Base severity; shortest deprecation windows later. |
| `partner` | Sometimes — coordinated | Base severity; longer windows. |
| `sdk` (published library) | No — pinned versions live for years | If `hard_to_migrate:true`, **never downgrade**; treat additions cautiously (strict generated clients common). |
| `mobile` | **No** — old app versions persist in the wild for months/years | `hard_to_migrate:true`. **Never** apply a tolerant-reader downgrade for mobile. A breaking change reaching a mobile consumer is the worst case the gate exists to prevent. |

> This modifier rarely changes `additive`↔`breaking`, but it **always** changes the *deprecation window* chosen later (Phase 3) and whether a downgrade is even permissible. Record it on the classified delta so Phase 3 can use it.

### §3.5 Default-value / semantic modifier (promote to behavioral)

If the structural diff is empty or trivial but you know the **meaning** moved, promote to `behavioral`:

- Default value of a field changed (`page_size` default 20 → 50).
- Sort/ordering of a returned collection changed.
- Pagination model changed (offset → cursor; or cursor opacity/encoding changed).
- Units, precision, rounding, or timezone of a value changed.
- An idempotency or side-effect guarantee changed.
- Rate-limit / quota numbers changed in a way callers tuned against.

These never appear in a JSON Schema diff. You must add them by hand and route to human sign-off (§5).

---

## §4. Affected-consumer resolution

A classification that says "this is breaking" in the abstract is **a failure** (Golden Rule: always name *which consumers*). Resolution maps a changed operation to concrete consumer ids using registry state.

### Algorithm

```text
INPUT:  affected_operations[] for a delta
        registry.apis[api].consumers[]   (each has uses_operations[])
OUTPUT: affected_consumers[]  + confidence

for each consumer C in registry.apis[api].consumers:
    if C.uses_operations is MISSING or empty:
        # we don't know what C touches -> must assume the worst
        add C to affected_consumers; set confidence = "low"
    else if intersect(C.uses_operations, affected_operations) is non-empty:
        add C to affected_consumers
        # carry C.type and C.hard_to_migrate forward for §3.4 and Phase 3

if registry has NO consumers recorded at all:
    affected_consumers = ["<UNKNOWN — discovery incomplete>"]
    confidence = "low"
    # DO NOT report "no consumers affected". Absence of data != absence of consumers.
```

### Operation identifiers by protocol

| Protocol | Operation id form | Example |
|---|---|---|
| REST/OpenAPI | `METHOD path` (optionally `operationId`) | `GET /v1/users`, `listUsers` |
| GraphQL | `RootType.field` | `Query.user`, `Mutation.createUser`, `User.email` |
| gRPC | `package.Service/Method` or message path | `users.v1.UserService/GetUser`, `users.v1.User.email` |

### Rules

1. **Never report a breaking change without named consumers** — even if the name is `<UNKNOWN — discovery incomplete>`. An honest "I don't know who consumes this, run consumer-discovery" is acceptable; a silent "looks safe" is not.
2. **Missing `uses_operations` ⇒ assume affected.** A consumer whose usage you haven't mapped is treated as touching everything until proven otherwise.
3. **Empty consumer list ⇒ low confidence, not green light.** If the registry has zero consumers, you have not done Phase 0. Route to `references/consumer-discovery.md` and re-run.
4. **Carry consumer metadata forward.** `type` and `hard_to_migrate` flow into the §3.4 modifier and into Phase 3's window choice.

---

## §5. Severity → gate verdict mapping

The classification's purpose is to drive the **compatibility gate** (Phase 2). The mapping is fixed and deterministic — this is what makes the gate a CI merge-blocker rather than advice.

| Overall severity | Condition | Gate verdict | `classify_changes.py` exit code |
|---|---|---|---|
| `additive` | — | **PASS** — proceed; require a changelog note only. No version bump, no migration tickets, no sunset date. | `0` |
| `behavioral` | Human sign-off **recorded** in registry (`approved_by` set for this change) | **PASS** — proceed with sign-off. | `0` |
| `behavioral` | Sign-off **not** recorded | **HOLD** — needs explicit human approval; record `approved_by` in registry, then re-run. | `3` |
| `breaking` | A **registered migration path** exists for this change (`changes[].migration_path` set, with strategy + sunset date) | **PASS** — proceed into versioning/deprecation lifecycle. | `0` |
| `breaking` | **No** registered migration path | **BLOCK — MERGE REFUSED.** | `1` |

> **Determinism contract.** The gate verdict is the script's exit code. Do **not** narrate around a non-zero exit. If `classify_changes.py` exits `1`, the change is blocked — full stop — regardless of how persuasive the prose for shipping it is. The only way to turn a `1` into a `0` is to *register a real migration path* (advance to Phase 3), not to argue.

### Anti-over-gating clause

Do **not** invent a version bump, sunset date, or migration plan for an `additive` change. Over-gating trains teams to route around the governor. An optional new field gets a one-line changelog note and ships. The gate's credibility depends on being *quiet* when the change is genuinely safe and *immovable* when it is not.

---

## §6. Worked example — renamed response field, end to end

**Scenario.** A team proposes renaming the response field `email` → `email_address` on `GET /v1/users` in a public REST API. They ask: "Ship it?"

**Registry state (excerpt):**

```json
{
  "apis": [{
    "name": "users",
    "protocol": "rest",
    "current_version": "v1",
    "consumers": [
      { "id": "billing-svc",  "type": "internal", "uses_operations": ["GET /v1/users"], "hard_to_migrate": false },
      { "id": "partner-acme", "type": "partner",  "uses_operations": ["GET /v1/users"], "hard_to_migrate": false },
      { "id": "mobile-ios",   "type": "mobile",   "uses_operations": ["GET /v1/users"], "hard_to_migrate": true }
    ]
  }]
}
```

**Structural diff from `diff_contract.py`** (a rename surfaces as a remove + an add):

```json
[
  { "path": "paths./v1/users.get.responses.200...email",         "kind": "removed", "position": "response.schema.property", "before": {"type":"string"}, "after": null },
  { "path": "paths./v1/users.get.responses.200...email_address", "kind": "added",   "position": "response.schema.property", "before": null, "after": {"type":"string"} }
]
```

**Walk the tree:**

1. **Delta 1 — remove `email` (response).**
   - Step 1–2: catalog key "remove response field" → base severity **`breaking`**.
   - Step 3a (position): response output, removal — confirms `breaking`.
   - Step 3c (tolerance): no proof all consumers are tolerant; `mobile-ios` cannot be downgraded regardless → stays `breaking`.
   - Step 3d (consumer-type): `mobile-ios` is `hard_to_migrate` → tolerant-downgrade forbidden; window will be long.
   - Step 4 (operations): `GET /v1/users`.
   - Step 5 (consumers): all three consumers use `GET /v1/users` → `[billing-svc, partner-acme, mobile-ios]`.
   - Emit: `severity=breaking, ops=[GET /v1/users], consumers=[billing-svc, partner-acme, mobile-ios], rule=remove-response-field, confidence=high`.

2. **Delta 2 — add `email_address` (response).**
   - Catalog key "add response field" → base **`additive`** (tolerant readers).
   - Strict-reader guardrail: no proof of tolerance, but an *addition* alone does not break tolerant clients; strict clients with `additionalProperties:false` could reject it → without proof, hold at `additive` but note the strict-client caveat. (The rename's *removal* delta already dominates.)
   - Emit: `severity=additive`.

3. **Overall severity = MAX(breaking, additive) = `breaking`.**

**Gate (§5).** Overall `breaking`. Is there a registered migration path in the registry for this change? **No.** → `classify_changes.py` exits **`1`** → **MERGE BLOCKED.**

**The honest answer to "Ship it?"** *No. This is a breaking change to `GET /v1/users` affecting `billing-svc`, `partner-acme`, and `mobile-ios`. The merge gate blocks it until a migration path is registered.* Then advance to Phase 3 (versioning + deprecation): the standard fix is **add `email_address` alongside `email`, mark `email` deprecated with a `Sunset` date** sized for a mobile consumer (≥180d), register the migration path, set all three consumers to `pending`, and only let `check_sunset_ready.py` retire `email` once all are `migrated` and the window has elapsed.

> Note how the verdict is identical no matter who runs it: the catalog gave `breaking`, no modifier could downgrade it (mobile + no tolerance proof), the registry had no migration path, so the exit code is `1`. Same input, same output. That is the property the whole governor rests on.

---

## §7. Output contract (`classify_changes.py`)

The reasoning above and `scripts/classify_changes.py` MUST produce the **same** JSON so the script's exit code and your prose never disagree. This is the canonical shape the script emits to stdout (human summary goes to stderr).

```json
{
  "api": "users",
  "overall_severity": "breaking",
  "gate_verdict": "block",
  "exit_code": 1,
  "deltas": [
    {
      "path": "paths./v1/users.get.responses.200...email",
      "kind": "removed",
      "position": "response.schema.property",
      "severity": "breaking",
      "catalog_rule_id": "rest.remove-response-field",
      "modifiers_applied": ["position:response", "consumer-type:mobile-hard-to-migrate"],
      "affected_operations": ["GET /v1/users"],
      "affected_consumers": ["billing-svc", "partner-acme", "mobile-ios"],
      "rationale": "Removing a response field a consumer may read is breaking; no proof of tolerant readers and mobile-ios cannot force-upgrade.",
      "confidence": "high"
    },
    {
      "path": "paths./v1/users.get.responses.200...email_address",
      "kind": "added",
      "position": "response.schema.property",
      "severity": "additive",
      "catalog_rule_id": "rest.add-response-field",
      "modifiers_applied": ["position:response"],
      "affected_operations": ["GET /v1/users"],
      "affected_consumers": [],
      "rationale": "Adding an optional response field is additive for tolerant readers; strict clients with additionalProperties:false caveated.",
      "confidence": "medium"
    }
  ],
  "migration_path_registered": false,
  "human_signoff_required": false,
  "human_signoff_recorded": false,
  "notes": [
    "Overall severity is the MAX across all deltas.",
    "Gate blocked because severity=breaking and no migration_path registered for this change."
  ]
}
```

### Field-by-field meaning

| Field | Meaning | Source |
|---|---|---|
| `overall_severity` | MAX over `deltas[].severity` (`breaking`>`behavioral`>`additive`). | §1 tie-break + §2 step 7 |
| `gate_verdict` | One of `pass` / `hold` / `block`. | §5 mapping |
| `exit_code` | `0` pass, `1` block (breaking, no migration path), `3` hold (behavioral, no sign-off). | §5 |
| `deltas[].severity` | Per-delta verdict after modifiers. | §2 tree |
| `deltas[].catalog_rule_id` | The catalog row that produced the base severity — auditability. | breaking-vs-additive-catalog |
| `deltas[].modifiers_applied` | Ordered list of §3 modifiers that fired — explains any change from base. | §3 |
| `deltas[].affected_consumers` | Resolved consumer ids; `[]` only for genuinely additive deltas; `["<UNKNOWN — discovery incomplete>"]` if registry has no usage data. | §4 |
| `deltas[].confidence` | `high` / `medium` / `low`; `low` whenever consumer usage is unmapped or the spec was derived from code. | §3.3, §4 |
| `migration_path_registered` | Whether `changes[].migration_path` exists for this change in the registry. Drives the breaking→pass path. | §5, registry schema |
| `human_signoff_required` / `_recorded` | True/recorded for `behavioral`; gates exit `3` vs `0`. | §5 |

### Invariants the script and your reasoning must both uphold

1. `overall_severity == max(deltas[].severity)`. No exceptions.
2. `gate_verdict`/`exit_code` are a pure function of `overall_severity`, `migration_path_registered`, and `human_signoff_recorded` — exactly the §5 table. Nothing else can change the verdict.
3. A `breaking` delta with non-empty consumers and no migration path **must** yield `exit_code: 1`. If your prose says "block" but the JSON says `0`, the JSON (the script) wins and you have a bug to fix in your reasoning — reconcile, never override.
4. `confidence: "low"` must appear whenever consumer usage is unmapped or the baseline was derived from code (flag derived baselines per Golden Rule 17).
5. Empty `affected_consumers` is permitted **only** for deltas whose severity is `additive`. A `breaking`/`behavioral` delta with empty consumers is a contradiction — fall back to `<UNKNOWN — discovery incomplete>` and `confidence: low`.

> **Where this goes next.** A `pass` (exit `0`) on an `additive` change → write a changelog note (`references/changelog-and-migration-guides.md`) and you're done. A `pass` on an approved `breaking` change → Phase 3 (`references/versioning-strategies.md` + `references/deprecation-and-sunset-policy.md`). A `block` (exit `1`) → the change does not merge until a migration path is registered. A `hold` (exit `3`) → record human sign-off in the registry (`references/contract-registry-schema.md`), then re-run classification.
