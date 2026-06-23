# GraphQL & gRPC Specifics

> **Role of this file.** REST/OpenAPI is the default mental model for most API work, and most of the governor's catalog rows are written in REST terms. **GraphQL and gRPC are not REST**, and applying REST intuitions to them produces wrong verdicts — sometimes dangerously wrong (a change that is "fine" in REST is wire-breaking in protobuf; a change that "looks breaking" in REST is the *recommended* evolution path in GraphQL). This file is the protocol-specific operating manual. It gives you (1) the evolution philosophy for each, (2) the breaking-rule deltas that differ from REST, (3) the exact tooling commands to delegate the diff, and (4) worked examples end to end.
>
> **Load this file when:** the change touches a `*.graphql` / `*.gql` SDL file, a `*.proto` file, a GraphQL `type`/`input`/`enum`/`interface`/`union`, or a protobuf `message`/`service`/`enum`; OR the user mentions GraphQL, SDL, schema stitching, federation, supergraph, protobuf, gRPC, `buf`, wire compatibility, or field numbers.
>
> **Relationship to the catalog.** `references/breaking-vs-additive-catalog.md` §2 (GraphQL) and §3 (gRPC) hold the exhaustive delta→severity lookup. This file holds the *reasoning* behind those rows, the *tooling* that produces the diff, and the *philosophy* that drives Phase 3 strategy. Use the catalog for "is this specific delta breaking?"; use this file for "why, and how do I run the check, and what strategy do I recommend?"
>
> **Non-negotiable (Golden Rule 11).** GraphQL and gRPC are first-class. Never silently assume REST. The first step on any contract change is identifying the protocol (extension + content), because the *same conceptual edit* classifies differently across the three.

---

## §1. GraphQL specifics

### §1.1 The evolution philosophy: additive + `@deprecated`, **never** global versions

GraphQL was designed to be **versionless**. The official guidance (graphql.org "Best Practices → Versioning") is explicit: do not ship `/v2/`-style versions of a GraphQL API. Instead you **evolve the single schema continuously** by:

1. **Adding** new types, fields, arguments (with defaults), and enum values.
2. **Deprecating** the old surface with `@deprecated(reason: "use X")` rather than removing it.
3. **Removing** the deprecated surface only after the deprecation window elapses and all consumers have migrated (the governor's Phase 7 sunset gate).

Why this works where REST versions are common: a GraphQL client **declares exactly the fields it wants** in its query. A client that never selects `oldField` is completely unaffected by `oldField` existing, being deprecated, or — eventually — being removed once nobody selects it. This is the structural reason field-level deprecation beats version bumps for GraphQL.

> **Governor consequence.** For a GraphQL breaking change, the default Phase 3 strategy is **field-level evolution** (`references/versioning-strategies.md` §4), *not* a new version. If you find yourself proposing `/v2/graphql` or a `type UserV2`, stop — that is almost always the wrong answer for GraphQL and an explicit eval negative (Eval 2: "does NOT recommend URI-style `/v2/` versioning for GraphQL"). The exception is a *coordinated wholesale rewrite* of a public schema, which is rare and should be flagged for human decision, not defaulted to.

### §1.2 The nullability asymmetry (the single most error-prone GraphQL rule)

GraphQL nullability breaks in **opposite directions** for output vs. input positions. This is the same asymmetry as REST request/response, but GraphQL makes it explicit in the type system with the `!` (non-null) marker, so it is checkable and unforgiving.

| Position | Change | Severity | Why |
|---|---|---|---|
| **Output** (object/query field return) | `String` → `String!` (nullable → non-null) | **additive / safe** | The server now *promises more* (always a value). A client that handled null still works; it just never sees null. Tightening an output promise toward the consumer is safe. |
| **Output** | `String!` → `String` (non-null → nullable) | **breaking** | The server now *promises less*. A client that assumed the field was always present (no null-handling) can now receive null and may crash or misrender. |
| **Input** (argument / `input` field) | `String` → `String!` (nullable → non-null) | **breaking** | The server now *demands more*. A client that omitted the argument (relying on it being nullable/optional) now fails validation. |
| **Input** | `String!` → `String` (nullable → non-null) | **additive / safe** | The server now *demands less*. Clients that always sent the value still work; new clients may omit it. |

> **The mnemonic (mirrors catalog §4 and classification-rules §3.1):** **"Strict in, loose out = break."** Demanding more on the input side breaks senders; promising less on the output side breaks readers. GraphQL's `!` makes this a one-character edit, so it slips through review constantly. Always check the **position** before the verdict.

Worked micro-case: `User.email: String` → `User.email: String!` (Eval 2). `User.email` is an **output** field. Nullable → non-null on output is the **safe** direction *for existing readers* — but there is a subtlety the governor must surface, see §1.3.

### §1.3 The non-null output trap: server-side null propagation

There is a counterintuitive runtime risk in making an output field non-null. In GraphQL, if a field typed `String!` ever **resolves to null at runtime** (a resolver returns null, a data source has a gap, an upstream errors), the GraphQL engine **propagates the null upward**, nullifying the nearest nullable parent — potentially blanking out an entire object or list entry and turning a partial-data response into a larger error.

So `String` → `String!` is **schema-safe for consumers** (the catalog severity is `additive`) but introduces a **behavioral/operational risk on the producer side**: any data row where `email` is actually absent now fails the whole `User`. Per `references/change-classification-rules.md` §3.5, this is a candidate for a `behavioral` promotion *if* the field is ever genuinely null in production data.

> **Governor verdict for `String` → `String!` on output:** classify the *consumer-facing schema* delta as **additive (safe)**, but **flag a behavioral/operational caveat**: "Verify `email` is non-null for 100% of existing rows before tightening; otherwise this turns missing-email rows into nullified User objects." Recommend backfilling/validating data first. This is the honest, senior answer — it is neither "breaking" (no consumer must change code) nor a clean "safe" (the producer can self-inflict an outage).

### §1.4 Enum, union, and interface changes

| Delta | Severity | Notes |
|---|---|---|
| Add enum value (used in an **output** position) | **breaking** (default) | Clients that `switch` exhaustively over the enum with no default branch can hit an unhandled value. GraphQL clients *can* opt into safety, but you cannot assume it — default breaking, downgrade only with proof (classification-rules §3.3). |
| Add enum value (used **only** in an **input** position) | **additive** | The server accepts more inputs; existing clients send the old subset. |
| Remove / rename enum value | **breaking** | Clients sending it (input) fail; clients matching it (output) hit a now-impossible branch. |
| Add a new type | **additive** | Nothing selects it yet. |
| Remove a type / field | **breaking** | Any client selecting it gets a validation error and the **entire query fails** (GraphQL rejects queries referencing unknown fields). |
| Remove a type/field's `@deprecated` surface after window | **breaking until sunset gate passes** | This is the Phase 7 retirement; only `check_sunset_ready.py` exit 0 permits it. |
| Add a field to an **interface** | **breaking** | Every implementing type must now provide it; existing types become non-conformant. (Adding to an object type is additive; adding to an interface is not.) |
| Remove a type from a **union** | **breaking** | Clients with inline fragments on that member break. |
| Add a type to a **union** | **breaking (default)** | Clients without a fallback `... on` / `__typename` default branch may not handle the new member. Softer than removal but not free. |
| Add a **required** (non-null, no default) argument to an existing field | **breaking** | Existing queries omit it → validation error. |
| Add an **optional / defaulted** argument | **additive** | Existing queries unaffected. |
| Change a field's type to an **unrelated** type (`String` → `Int`) | **breaking** | Deserialization / typed-client breakage. |
| Add `@deprecated(reason:)` to a field | **additive** | Signal only; the field still resolves. This is the *recommended* first step of a breaking evolution, not a breaking change itself. |

> **Key difference from REST:** removing a field is *more* breaking in GraphQL than in REST. A REST tolerant reader ignores a removed response field's *absence* and a strict one breaks; in GraphQL the client **explicitly selected** the field, so the **whole query is rejected** by validation before any data is returned. There is no "tolerant reader" escape hatch for a *selected* field that no longer exists.

### §1.5 Federation / supergraph composition breakage

In Apollo Federation (or any schema-composition setup: supergraph, schema stitching), a subgraph change can break **composition** even when it is locally valid SDL. These are breakages a single-schema diff will miss:

- **Removing/changing an `@key` field** on an entity → other subgraphs that reference the entity by that key can no longer resolve it.
- **Changing the type of a `@shareable` / `@external` field** so two subgraphs disagree → composition fails.
- **Removing a field another subgraph `@requires` or `@provides`** → the dependent subgraph's plan breaks.
- **Changing entity ownership** (which subgraph owns a field) → routing breakage.
- A field that is `@external` in subgraph B but removed from the owning subgraph A → dangling reference.

> **Governor consequence.** For a federated graph, a per-subgraph SDL diff is **necessary but not sufficient**. You must also run **supergraph composition** against the proposed subgraph (`rover supergraph compose` / Apollo schema-check) to catch cross-subgraph breakage. Record `federation: true` and the composition-check command in the registry so Phase 6 (`references/contract-testing-integration.md`) wires it into CI. Classify a composition failure as **breaking** regardless of how the isolated SDL diff scores.

### §1.6 GraphQL tooling

| Tool | Use | Command |
|---|---|---|
| `graphql-inspector` | Diff two SDL files, classify breaking/dangerous/non-breaking. The governor's primary GraphQL delegate. | `graphql-inspector diff old.graphql new.graphql` |
| `graphql-inspector` (CI) | Fail the build on breaking changes. | `graphql-inspector diff old.graphql new.graphql --fail-on-breaking` |
| `graphql-schema-linter` | Lint SDL for convention/consistency issues (not breaking-change detection, but catches schema smells). | `graphql-schema-linter schema.graphql` |
| Apollo `rover` | Subgraph/supergraph checks for federation. | `rover subgraph check <graph>@<variant> --name users --schema ./users.graphql` |
| `rover supergraph compose` | Local composition check (catch federation breakage pre-CI). | `rover supergraph compose --config supergraph.yaml` |

`graphql-inspector` classifies each change into three buckets:
- `BREAKING` — fails an existing query (removed/renamed field, type change, new required arg, output non-null→nullable).
- `DANGEROUS` — *might* break a client depending on its code (added enum value, added union member, added optional arg). The governor maps `DANGEROUS` → **default `breaking`, downgrade only with proof** (classification-rules §3.3).
- `NON_BREAKING` — additive (new field, new type, `@deprecated` added, output nullable→non-null).

> **Composition principle (Golden Rule 9 — wrap, don't duplicate).** Let `graphql-inspector` produce the structural diff. The governor's job is to (a) re-map `DANGEROUS` to its policy severity, (b) apply position/consumer-type modifiers, (c) resolve affected consumers from the registry, and (d) drive the gate. Do **not** reimplement SDL parsing in the skill when `graphql-inspector` is on `PATH`; `scripts/diff_contract.py --protocol graphql` shells out to it when present.

---

## §2. gRPC / protobuf specifics

### §2.1 Two distinct compatibility axes: **wire** vs. **source**

protobuf has *two* compatibility contracts, and a change can pass one while failing the other. You must always state which axis you are evaluating.

- **Wire compatibility (binary):** can a peer using the **old** generated code correctly decode a message produced by the **new** schema (and vice versa)? Governed by **field numbers and wire types**. This is what keeps already-deployed binaries from corrupting data.
- **Source compatibility:** does code generated from the **new** `.proto` still compile against call sites written for the **old** one? Governed by **field/message/RPC names** and generated API shape. Breaking this forces consumers to edit and recompile.
- **JSON compatibility:** the protobuf JSON mapping (used by gRPC-JSON transcoding / grpc-gateway / Connect) keys on **field names** (or `json_name`), not numbers — so a *name* change that is wire-safe can still break JSON consumers. Track this separately when JSON transcoding is in play.

> A rename is the canonical example: changing a field's *name* but keeping its *number* and *type* is **wire-safe** (binary peers are unaffected — they key on the number) but **source-breaking** (generated accessors `getOldName()` disappear) and **JSON-breaking** (the JSON key changes). The governor must report all three axes, not collapse to one.

### §2.2 Field numbers are sacred — and reuse is the trap

The field number is the **only** identity protobuf uses on the wire. The name and even the declared type are advisory at the binary level; the number is load-bearing. Therefore:

- **Never change a field's number.** Old peers will read the new field's bytes as belonging to the old number → silent data corruption (no error, wrong data).
- **Never reuse a retired field's number** for a different field. This is the Eval 3 trap ("we removed an old field and reused its number `3`"). Even though the old field is "gone" from the `.proto`, **deployed binaries and persisted serialized data still associate number 3 with the old field's type/meaning.** Reusing it makes old data deserialize into the new field — corruption, not a clean error. The reasoning "the old one's gone, so it's fine" is **wrong** and is an explicit eval negative.

The correct pattern is `reserved`:

```protobuf
message User {
  reserved 3, 9 to 11;            // numbers that must never be reused
  reserved "email", "phone";      // names that must never be reused (protects JSON + prevents accidental re-add)
  string id = 1;
  string email_address = 12;      // NEW field gets a NEW, never-before-used number
}
```

> **Governor verdict for field-number reuse:** **breaking** (wire-incompatible), gate exit `1`. Recommended fix: add `reserved 3;` and `reserved "<oldname>";`, and assign the new field a **fresh number** (the next unused one). Suggest `buf breaking` (§2.6) wired into CI to make reuse impossible to merge.

### §2.3 The protobuf delta table

| Delta | Wire-compat | Source-compat | JSON-compat | Governor severity | Notes |
|---|---|---|---|---|---|
| Add a new field (new number) | safe | safe | safe | **additive** | The core reason proto evolves cleanly. Old peers ignore unknown fields. |
| Remove a field **without** `reserved` | unsafe (number can be reused later) | breaking | breaking | **breaking** | Always pair removal with `reserved` for the number **and** name. |
| Remove a field **with** `reserved` | safe | breaking (callers of accessor) | breaking | **breaking** (source) | Wire-safe but source/JSON consumers break; still a breaking source change requiring deprecation. |
| Change a field **number** | **unsafe — corruption** | breaking | n/a | **breaking** | Never do this. |
| **Reuse** a retired number for a new field | **unsafe — corruption** | breaking | breaking | **breaking** | Eval 3. Use `reserved`. |
| Rename a field (same number, same type) | safe | breaking | breaking | **breaking (source/JSON)** | Wire-safe; breaks generated accessors and JSON keys. Treat as breaking unless *all* consumers are pure-binary AND regenerated. |
| Change a field's **type** to an incompatible wire type (e.g. `int32`→`string`, `string`→`bytes` is OK; `int32`→`int64` is wire-OK but value-truncating in reverse) | varies | usually breaking | varies | **breaking** (default) | Some type changes are wire-compatible (`int32`/`int64`/`uint32`/`uint64`/`bool` share varint; `string`/`bytes` interchange). Most are not. Look up the specific pair; default breaking. |
| `optional` ↔ `required` (proto2) | **breaking** | breaking | breaking | **breaking** | `required` is a known anti-feature; changing presence rules breaks peers. (proto3 has no `required`.) |
| Singular ↔ `repeated` | **breaking** | breaking | breaking | **breaking** | Wire layout differs; peers misparse. |
| Add a value to an `enum` | safe | safe | safe | **breaking (default, output)** | Wire/source safe, BUT a consumer `switch`ing on the enum with no default hits an unknown value (proto delivers it as the raw int / `UNKNOWN`). Same policy as GraphQL §1.4 — default breaking for output enums, downgrade with proof. |
| Remove / renumber an enum value | breaking | breaking | breaking | **breaking** | Use `reserved` for enum numbers/names too. |
| Rename an RPC method | safe (method routed by name on the wire → actually **breaking**) | breaking | n/a | **breaking** | gRPC routes by `/package.Service/Method`; renaming changes the path → `UNIMPLEMENTED` for old callers. |
| Remove an RPC method | breaking | breaking | n/a | **breaking** | Old callers get `UNIMPLEMENTED`. |
| Add a new RPC method | safe | safe | n/a | **additive** | Old callers never invoke it. |
| Change an RPC's request/response **message type** | breaking | breaking | breaking | **breaking** | Different message on the wire. Add a new method instead. |
| Rename a `package` | **breaking** | breaking | breaking | **breaking** | Changes every fully-qualified service path (`/oldpkg.Svc/M` → `/newpkg.Svc/M`). Used deliberately as the gRPC "versioning" mechanism (`users.v2`), see §2.5. |
| Change `streaming` (unary ↔ stream, client ↔ server stream) | **breaking** | breaking | n/a | **breaking** | The RPC's cardinality is part of its contract; peers built for unary cannot consume a stream. Add a new method. |
| Add `[deprecated = true]` to a field/method/enum | safe | safe | safe | **additive (signal)** | The proto deprecation signal; surfaces a compiler warning in consumers. The proto analog of `@deprecated`. |

> **Operation/identifier forms (mirrors classification-rules §4):** gRPC operation ids are `package.Service/Method` (e.g. `users.v1.UserService/GetUser`); message/field paths are `package.Message.field` (e.g. `users.v1.User.email`). Use these when naming affected operations and consumers.

### §2.4 Why "old one's gone" never makes reuse safe (the persisted-data dimension)

Even if **every** running binary is upgraded the instant you deploy, protobuf is frequently used as a **storage format** — messages serialized into databases, caches, Kafka topics, event logs, files. Those bytes were written under the **old** number→type association and will be read back by the new code. Reusing number 3 means historical records deserialize the old field's bytes into the new field. There is no version negotiation for data at rest. This is why the field-number rule is *absolute*, not "absolute until everyone redeploys."

### §2.5 gRPC "versioning": package versioning, done additively first

protobuf does not deprecate-and-evolve a single surface as fluidly as GraphQL, but it also avoids GraphQL's all-or-nothing. The strategy ladder (detail in `references/versioning-strategies.md`):

1. **Additive first.** New field (new number) / new RPC method → no version bump needed. Prefer this for the vast majority of changes.
2. **`reserved` + new field** for a "rename": keep the old number reserved, add the renamed field with a new number, populate both during the window, mark the old `[deprecated = true]`.
3. **Package versioning** (`package users.v2;`) only for a genuinely breaking, coordinated redesign. Run `v1` and `v2` services in parallel; route by package path. This is the gRPC equivalent of REST `/v2/` — used sparingly, same parallel-run cost.

> **Governor consequence.** For a gRPC breaking change, default Phase 3 strategy is **`reserved` + additive new field/method**, escalating to a **new package version** only for a wholesale redesign. Never recommend mutating `v1` in place.

### §2.6 protobuf tooling: `buf breaking` and its rulesets

`buf` is the governor's primary protobuf delegate. `buf breaking` compares a proposed schema against a baseline and reports breaking changes, with selectable **rule categories** keyed to the compatibility axis you care about:

| Ruleset (`use:` in `buf.yaml`) | Protects | When to choose |
|---|---|---|
| `WIRE` | Binary wire compatibility only (field numbers, wire types, presence). | You only have **pure-binary** peers that you will all regenerate; you accept name churn. Loosest. |
| `WIRE_JSON` | Wire **and** JSON-mapping compatibility (adds name/`json_name` protection). | You have gRPC-JSON transcoding / grpc-gateway / Connect / any JSON consumer. **Common default for public APIs.** |
| `FILE` | Source-stable per-file (the strictest practical default): wire + JSON + generated-code stability within file boundaries. | You publish generated SDKs or have many source consumers and want to forbid almost all breakage. **Recommended default for the governor** unless you have a reason to relax. |
| `PACKAGE` | Like `FILE` but allows moving definitions between files within the same package. | Large schemas refactored across files but stable per package. |

Commands:

```bash
# Diff the working tree against the main branch baseline (typical CI form):
buf breaking --against '.git#branch=main'

# Diff against a committed baseline image:
buf build -o baseline.binpb        # produce once, store as the registry baseline artifact
buf breaking --against baseline.binpb

# Choose the ruleset in buf.yaml:
#   version: v2
#   breaking:
#     use:
#       - FILE        # or WIRE_JSON / WIRE / PACKAGE
```

> **Composition principle.** `buf breaking` *detects*; the governor *governs*. Let `buf` produce the breaking-change list (`scripts/diff_contract.py --protocol grpc` shells out to it when present). The governor adds: ruleset **policy** (which axis matters for *these* consumers), affected-consumer resolution from the registry, the merge gate, the deprecation window, and the sunset gate. Choosing the **wrong ruleset** is itself a governance decision — e.g. running `WIRE` when you have grpc-gateway JSON consumers will pass a rename that breaks them. Record the chosen ruleset in the registry and justify it against the consumer list.

### §2.7 Connect / grpc-gateway / transcoding caveat

If the service is exposed over **gRPC-JSON transcoding** (grpc-gateway, Envoy gRPC-JSON, Connect protocol), then **field names and HTTP path annotations (`google.api.http`) become part of the consumer contract**, just like REST. A change that is wire-safe protobuf can be a breaking REST/JSON change for these consumers. In that case, classify against **both** the protobuf rules (this file) **and** the REST catalog (`references/breaking-vs-additive-catalog.md` §1) for the JSON surface, and pick `WIRE_JSON` or stricter in `buf`.

---

## §3. Cross-protocol classification map

A quick translation table so a REST instinct routes to the right per-protocol rule. Same conceptual edit, three different verdicts/mechanisms.

| Conceptual edit | REST/OpenAPI | GraphQL | gRPC/protobuf |
|---|---|---|---|
| Remove an output field | Breaking (strict reader) / tolerated (tolerant reader) | **Breaking** — query referencing it is rejected outright | Breaking (source/JSON); pair with `reserved` |
| Rename an output field | Breaking (remove + add) | **Breaking** — add new field, `@deprecated` old | Wire-safe but **breaking** source/JSON — `reserved` old, add new number |
| Add an optional output field | Additive (tolerant) / breaking (strict) | **Additive** — client must select to see it | Additive — new field number |
| Add an enum value (output) | Breaking (default) | Breaking (default; `graphql-inspector` "DANGEROUS") | Breaking (default; wire-safe but switch-unsafe) |
| Make output optional → required-present | n/a (required-ness is response presence) | `String` → `String!` = **safe** output direction | n/a |
| Make output required → optional/nullable | Breaking | `String!` → `String` = **breaking** | Adding/removing presence = breaking |
| Make an input required | Breaking (optional→required param) | Add non-null arg / `String`→`String!` input = **breaking** | `optional`→`required` (proto2) = **breaking** |
| Change a field's type | Breaking (most) | **Breaking** (most) | Breaking unless wire-compatible numeric pair |
| Remove an operation | Remove endpoint = **breaking** | Remove `Query`/`Mutation` field = **breaking** | Remove RPC = **breaking** (`UNIMPLEMENTED`) |
| Add an operation | New endpoint = **additive** | New `Query`/`Mutation` field = **additive** | New RPC method = **additive** |
| "Versioning" mechanism | URI `/v2/` or media-type | **Field-level `@deprecated`** (no global version) | New `package vN` (parallel), additive first |
| Deprecation signal | `Deprecation`/`Sunset` headers + `deprecated:true` | `@deprecated(reason:)` | `[deprecated = true]` + `reserved` |
| Diff tool | `oasdiff` / `openapi-diff` | `graphql-inspector` | `buf breaking` |

> **The universal asymmetry** holds across all three (catalog §4): **tighten the input or loosen the output is the breaking direction.** GraphQL and proto just express it in their own syntax.

---

## §4. Tooling composition — exact commands and how the governor consumes them

The governor **wraps** these tools (Golden Rule 9). `scripts/diff_contract.py` shells out to whichever is on `PATH` for the detected protocol and normalizes the output into the structural-delta shape (`{path, kind, position, before, after}`) that `scripts/classify_changes.py` then re-classifies **by policy**.

### GraphQL

```bash
# 1. Structural diff (delegate):
graphql-inspector diff baseline.graphql proposed.graphql

# 2. Governor consumes it: re-map BREAKING/DANGEROUS/NON_BREAKING -> additive/behavioral/breaking,
#    apply position + consumer-type modifiers, resolve consumers from the registry, drive the gate:
python3 scripts/diff_contract.py --baseline baseline.graphql --proposed proposed.graphql --protocol graphql \
  | python3 scripts/classify_changes.py --registry .api-governor/contract-registry.json --api users

# 3. Federation: also run composition (does NOT appear in a per-subgraph diff):
rover supergraph compose --config supergraph.yaml      # local
rover subgraph check mygraph@prod --name users --schema ./proposed.graphql   # CI/registry-backed
```

### gRPC / protobuf

```bash
# 1. Structural + wire diff (delegate); pick the ruleset matching your consumers (§2.6):
buf breaking --against '.git#branch=main'              # or --against baseline.binpb

# 2. Governor consumes it: classify by policy, resolve consumers, drive the gate:
python3 scripts/diff_contract.py --baseline baseline.proto --proposed proposed.proto --protocol grpc \
  | python3 scripts/classify_changes.py --registry .api-governor/contract-registry.json --api users
```

**How re-classification works (why we don't just trust the tool's labels):**

1. `graphql-inspector`'s `DANGEROUS` and `buf`'s "passed under `WIRE`" are **tool defaults**, not *your policy*. A `WIRE`-clean rename still breaks JSON consumers; a `DANGEROUS` added enum value breaks an exhaustive switch. The governor upgrades these per §1.4 / §2.3 (default breaking, downgrade only with proof).
2. Neither tool knows **who consumes you**. The governor intersects affected operations with `registry.consumers[].uses_operations` to name `affected_consumers` (classification-rules §4).
3. Neither tool sets a **deprecation window** or holds **sunset state**. The governor does (Phases 3 and 7).
4. The tool's exit code is *advisory input*; the **gate verdict is `classify_changes.py`'s exit code** (`0`/`1`/`3`), which is the merge-blocker.

> **Fallback when tools are absent.** If `graphql-inspector` / `buf` are not on `PATH`, `diff_contract.py` falls back to a structural parse (proto/SDL are text-parseable for the high-value deltas: field-number changes, removed/renamed fields, nullability flips, removed enum values). Mark `confidence: medium` on a fallback diff and recommend installing the proper tool for CI. Never silently claim full coverage from the fallback.

---

## §5. Worked examples

### §5.1 GraphQL — output non-null tightening (Eval 2)

**Scenario.** Proposed SDL change: `User.email: String` → `User.email: String!`. The team asks: "Is that safe?"

**Protocol detection.** `.graphql` file, `type User` → **GraphQL**. Do **not** apply REST or `/v2/` reasoning.

**Diff (via `graphql-inspector diff`):**

```text
✔ Field 'User.email' changed type from 'String' to 'String!'   [DANGEROUS / non-breaking-for-readers]
```

**Walk the classification (classification-rules §2 tree):**

1. Delta type: output object field, nullability `String` → `String!`.
2. Catalog lookup (this file §1.2 / catalog §2): **output nullable → non-null = additive (safe)** for existing consumers — the server now promises *more*; readers that handled null still work.
3. Modifiers:
   - Position (§3.1): output, tightening → confirms safe direction.
   - Default/semantic (§3.5 + this file §1.3): **non-null output trap** — if any existing `User` row has a null `email`, the engine will now nullify the whole `User`. Promote to a **behavioral caveat** pending data verification.
4. Affected operations: `User.email` → any query selecting it (`Query.user`, `Query.users`, etc.).
5. Affected consumers: intersect with registry `uses_operations` → name them (e.g. `web-app`, `mobile-android`).

**Overall verdict:** The **consumer-facing schema delta is additive (safe)** — no consumer must change code, and a `/v2/` graph is unnecessary and wrong (Eval 2 negative). **But** flag the operational/behavioral risk: "Before merging, verify `email` is non-null for 100% of existing `User` records; otherwise this turns missing-email rows into nullified `User` objects (server-side null propagation). Recommend a data audit / backfill first." Gate: **PASS** on the schema (`additive`), with the behavioral caveat noted; if data nullability is unverified, route to human sign-off (`behavioral`, exit `3`) rather than waving it through.

**The honest one-liner:** *"Schema-wise it's the safe direction — clients that handled null still work, and you do NOT need a new GraphQL version. The catch is runtime: any User whose email is actually null will now nullify the whole User object. Confirm email is never null in your data before shipping."*

### §5.2 gRPC — field-number reuse (Eval 3)

**Scenario.** A team removed an old field and **reused its field number `3`** for a new field in a protobuf message. They ask: "Fine since the old one's gone?"

**Before / after:**

```protobuf
// BEFORE
message User {
  string id = 1;
  string name = 2;
  string legacy_token = 3;   // removed in the proposed change
}

// PROPOSED (the trap)
message User {
  string id = 1;
  string name = 2;
  string email_address = 3;  // REUSED number 3 for a different field
}
```

**Protocol detection.** `.proto`, `message User` → **gRPC/protobuf**. Apply wire-compat rules.

**Diff (via `buf breaking --against ...`):**

```text
Field "3" with name "email_address" changed type from "legacy_token"; field number 3 was previously used by a different field. (FIELD_SAME_TYPE / FIELD_NO_DELETE_UNLESS_RESERVED)
```

**Walk the classification:**

1. Delta type: field-number **reuse** (number 3 now maps to a different field/type).
2. Catalog (§2.2 / §2.3): **breaking — wire-incompatible.** Field numbers are sacred; reuse causes silent corruption for deployed peers **and** for any protobuf-encoded data at rest (§2.4).
3. The reasoning "the old one's gone, so reuse is fine" is **wrong** (Eval 3 negative): deployed binaries and persisted serialized records still associate number 3 with `legacy_token`'s bytes/meaning; the new code will deserialize old bytes into `email_address` → corruption, not a clean error.
4. Affected operations: any RPC returning/accepting `users.v1.User` (e.g. `users.v1.UserService/GetUser`, `/ListUsers`, `/CreateUser`).
5. Affected consumers: intersect with the registry → name them. Mark mobile/SDK consumers `hard_to_migrate`.

**Overall verdict:** **breaking** → `classify_changes.py` exit `1` → **MERGE BLOCKED.**

**Recommended fix (Phase 3, §2.2 + §2.5):**

```protobuf
message User {
  reserved 3;               // never reuse number 3
  reserved "legacy_token";  // never reuse the name (protects JSON/source)
  string id = 1;
  string name = 2;
  string email_address = 12; // NEW field gets a NEW, never-used number
}
```

Then: mark any deprecated surface `[deprecated = true]`, register the migration path, set affected consumers to `pending`, and wire **`buf breaking`** into CI (`references/contract-testing-integration.md`) so future field-number reuse is impossible to merge.

**The honest one-liner:** *"No — reusing field number 3 is breaking even though the old field is gone. Deployed peers and any protobuf data already on disk still read number 3 as the old field, so the new field will deserialize old bytes and corrupt data. Reserve number 3 (and its name) and give email_address a fresh number. I'm blocking the merge until that's fixed."*

---

## §6. Quick reference — protocol decision card

| Question | GraphQL | gRPC/protobuf |
|---|---|---|
| How do I "version"? | Don't. Add + `@deprecated`, remove after sunset. | Additive first; new `package vN` only for wholesale redesign. |
| What's the sacred invariant? | A *selected* field must keep resolving (or the whole query fails). | A field **number** must never change or be reused. |
| Most error-prone delta? | Nullability flip — check position (output `!`-add safe, input `!`-add breaking). | Field-number reuse; rename (wire-safe, source/JSON-breaking). |
| Deprecation signal? | `@deprecated(reason: "...")`. | `[deprecated = true]` + `reserved`. |
| Primary diff tool? | `graphql-inspector diff` (`--fail-on-breaking` in CI). | `buf breaking --against '.git#branch=main'`. |
| Tool ruleset/policy decision? | Re-map `DANGEROUS` → default breaking. | Pick `FILE` (default) / `WIRE_JSON` (JSON consumers) / `WIRE` (binary-only). |
| Hidden breakage a diff misses? | Federation **composition** failure (`rover supergraph compose`). | **Persisted** protobuf data + JSON-transcoded consumers. |
| Default Phase 3 strategy? | Field-level `@deprecated` evolution. | `reserved` + additive new field/method. |

> **Where this goes next.** Once classified: a breaking GraphQL/gRPC change → Phase 3 strategy in `references/versioning-strategies.md` (§4 GraphQL field-level, §1 gRPC package versioning) + window/sunset in `references/deprecation-and-sunset-policy.md`; CI wiring (`graphql-inspector --fail-on-breaking`, `buf breaking`, `rover ... check`) in `references/contract-testing-integration.md`; consumer enumeration via `references/consumer-discovery.md` (GraphQL operation names, proto service imports); and all state recorded in `references/contract-registry-schema.md`.
