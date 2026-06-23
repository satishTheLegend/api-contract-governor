#!/usr/bin/env python3
# =============================================================================
# classify_changes.py  --  api-contract-governor  (Phase 2: Compatibility Gate)
# -----------------------------------------------------------------------------
# PURPOSE
#   Consume diff_contract.py output + the registry, apply the breaking-vs-
#   additive catalog rules, classify each delta (additive | behavioral |
#   breaking), resolve affected consumers, and ACT AS THE COMPATIBILITY GATE.
#   The exit code IS the gate verdict -- a CI merge-blocker.
#
# USAGE
#   python3 diff_contract.py ... | \
#     python3 classify_changes.py --registry <path> --api <name> \
#       [--deltas <file|->] [--change <id>] [--write-registry]
#
#   --deltas         Path to diff JSON, or "-" / omitted to read stdin.
#   --registry       Path to contract-registry.json (read for consumers +
#                    migration_path + recorded sign-off).
#   --api            API name to resolve consumers against.
#   --change         Optional change id; if its migration_path is registered,
#                    a breaking change PASSES the gate (exit 0). If its
#                    approved_by is set, a behavioral change PASSES.
#   --write-registry On any verdict, append/update changes[].severity/deltas
#                    for the given --change (never deletes history).
#
# OUTPUT
#   Canonical classification JSON to stdout (see change-classification-rules.md
#   §7); human summary to stderr.
#   EXIT CODES (deterministic gate verdict):
#     0 = PASS  (additive; OR behavioral with recorded sign-off;
#                 OR breaking with a registered migration path)
#     1 = BLOCK (breaking, no migration path -> MERGE REFUSED)
#     3 = HOLD  (behavioral, no recorded sign-off -> needs human approval)
#     2 = usage / input error
#
# GUARANTEES
#   - Deterministic: identical deltas + registry => identical verdict & exit.
#   - No network, no secrets, stdlib only.
#   - Never overrides a non-zero verdict with prose; the exit code is the truth.
# =============================================================================

import argparse
import datetime
import json
import os
import sys

ADDITIVE, BEHAVIORAL, BREAKING = "additive", "behavioral", "breaking"
SEV_RANK = {ADDITIVE: 0, BEHAVIORAL: 1, BREAKING: 2}
UNKNOWN_CONSUMER = "<UNKNOWN -- discovery incomplete>"


def eprint(*a):
    print(*a, file=sys.stderr)


def fail(msg, code=2):
    eprint("error: " + msg)
    sys.exit(code)


# ---------------------------------------------------------------------------
# Catalog rules. Each entry: (matcher) -> (severity, rule_id, rationale).
# Encodes references/breaking-vs-additive-catalog.md. Position tokens come
# from diff_contract.py's "position" field plus path keyword sniffing.
# ---------------------------------------------------------------------------
def position_class(position, path):
    """Reduce a raw position + path into coarse buckets used by rules."""
    pos = (position or "").lower()
    pth = (path or "").lower()
    is_response = "response" in pos
    is_request = "request" in pos
    is_transport = "transport" in pos
    is_enum = "enum" in pos or ".enum" in pth or "[]" in pth and "enum" in pth
    is_required = "required" in pos or ".required" in pth
    is_param = "param" in pos or ".parameters" in pth
    is_property = "property" in pos or ".properties." in pth
    # A status-code delta is a change to the status key ITSELF, not to a field
    # nested under a response. So only treat as status when the path mentions a
    # status code AND does not drill into content/schema/properties/headers.
    mentions_status = (".responses." in pth or pth.endswith("status")
                       or ".status" in pth)
    drills_deeper = any(t in pth for t in (".content", ".schema", ".properties",
                                           ".headers", ".property"))
    is_status = mentions_status and not drills_deeper
    is_auth = "securit" in pth or "auth" in pth
    is_header = ".headers." in pth or "header" in pos
    return {
        "response": is_response, "request": is_request, "transport": is_transport,
        "enum": is_enum, "required": is_required, "param": is_param,
        "property": is_property, "status": is_status, "auth": is_auth,
        "header": is_header,
    }


def classify_rest(delta):
    """Return (severity, rule_id, rationale) for a REST/OpenAPI delta."""
    kind = delta.get("kind")
    pc = position_class(delta.get("position"), delta.get("path"))
    pth = (delta.get("path") or "").lower()

    # ---- transport: paths / methods / status / auth / content-type ----
    if pc["transport"] or pc["status"] or pc["auth"]:
        if pc["auth"]:
            if kind in ("removed", "changed", "added"):
                return (BREAKING, "rest.change-auth",
                        "Auth/security requirement change breaks existing credentials/flows.")
        if pc["status"]:
            if kind == "changed":
                return (BREAKING, "rest.change-status-code",
                        "Clients branch on status codes; changing one breaks them.")
            if kind == "added":
                return (BEHAVIORAL, "rest.add-status-code",
                        "A new possible status code changes client behavior; sign-off required.")
            if kind == "removed":
                return (ADDITIVE, "rest.remove-status-code",
                        "One fewer outcome; existing handlers become dead but do not break.")
        # path / method level
        if kind == "removed":
            return (BREAKING, "rest.remove-endpoint-or-method",
                    "Removing a path/method yields 404/405 for callers.")
        if kind == "added":
            return (ADDITIVE, "rest.add-endpoint-or-method",
                    "Pure addition; nobody calls it yet.")
        if kind == "changed":
            return (BREAKING, "rest.change-path",
                    "Changing a path/method routing breaks existing callers.")

    # ---- enums ----
    if pc["enum"]:
        if pc["request"]:
            if kind == "added":
                return (ADDITIVE, "rest.add-enum-value-request",
                        "Server accepts a new input; old callers unaffected.")
            return (BREAKING, "rest.remove-or-rename-enum-value-request",
                    "Callers still sending the value get validation errors.")
        # default/response position
        if kind == "added":
            return (BREAKING, "rest.add-enum-value-response",
                    "Strict/exhaustive consumers reject unknown enum values; "
                    "downgrade to behavioral only with proof all consumers tolerate it.")
        return (BREAKING, "rest.remove-enum-value-response",
                "A previously-emittable value vanishing breaks exhaustive handling.")

    # ---- required-ness on request params / fields ----
    if pc["required"] and pc["request"]:
        if kind == "added":
            return (BREAKING, "rest.add-required-request",
                    "Old callers omit the now-required field/param and fail validation.")
        if kind == "changed":
            # optional->required vs required->optional inferred from values
            before, after = delta.get("before"), delta.get("after")
            if _truthy(after) and not _truthy(before):
                return (BREAKING, "rest.optional-to-required-request",
                        "Existing callers omitting it now fail validation.")
            return (ADDITIVE, "rest.required-to-optional-request",
                    "Loosens what callers must send.")

    # ---- properties (fields) ----
    if pc["property"] or pc["param"]:
        if pc["request"]:
            if kind == "removed":
                return (ADDITIVE, "rest.remove-request-field",
                        "Server stops requiring input it no longer needs.")
            if kind == "added":
                # optional unless explicitly required (handled above)
                return (ADDITIVE, "rest.add-optional-request-field",
                        "Old callers omit it; server applies default.")
            if kind == "changed":
                return (BREAKING, "rest.change-request-field",
                        "Type/format/validation change on a request field can reject prior inputs.")
        # response (default for properties)
        if kind == "removed":
            return (BREAKING, "rest.remove-response-field",
                    "Consumers reading the field now get null/undefined; "
                    "strict typed clients fail to deserialize.")
        if kind == "added":
            return (ADDITIVE, "rest.add-response-field",
                    "Tolerant readers ignore unknown keys; strict closed-schema clients caveated.")
        if kind == "changed":
            return (BREAKING, "rest.change-response-field",
                    "Type/format/nullability change on a response field breaks readers.")

    # ---- headers ----
    if pc["header"]:
        if pc["response"] and kind in ("removed", "changed"):
            return (BREAKING, "rest.change-response-header",
                    "Consumers keyed on the response header lose/misread it.")
        if pc["request"] and kind == "added":
            return (ADDITIVE, "rest.add-optional-request-header", "Old callers omit it.")

    # ---- fallback: structural change of unknown position ----
    if kind == "removed":
        return (BREAKING, "rest.remove-unknown",
                "Removal at unclassified position; default to breaking (strictest).")
    if kind == "changed":
        return (BREAKING, "rest.change-unknown",
                "Change at unclassified position; default to breaking (strictest).")
    return (ADDITIVE, "rest.add-unknown",
            "Addition at unclassified position; default to additive.")


def classify_graphql(delta):
    kind = delta.get("kind")
    pos = (delta.get("position") or "").lower()
    text = json.dumps(delta.get("after") or delta.get("before") or "", default=str).lower()
    line = (str(delta.get("after") or delta.get("before") or "")).lower()
    # Position can be known either from a structured diff's position field
    # ("input"/"output"/"argument") or inferred from the line. A bare line
    # diff ("schema") carries NO enclosing-type context.
    is_input = (pos in ("input", "argument") or "input" in pos
                or "input " in line or "(" in line)
    pos_known_output = pos in ("output",) or "output" in pos
    # heuristics over SDL line text
    if "@deprecated" in line:
        return (ADDITIVE, "graphql.deprecate-field",
                "@deprecated is a pure signal; the field still resolves.")
    # nullability asymmetry
    if kind == "added" and line.strip().endswith("!"):
        return (BREAKING, "graphql.add-nonnull-arg-or-input",
                "Adding a non-null arg/input without default breaks existing operations.")
    if kind == "changed":
        before = str(delta.get("before") or "")
        after = str(delta.get("after") or "")
        b_nonnull, a_nonnull = before.rstrip().endswith("!"), after.rstrip().endswith("!")
        if not b_nonnull and a_nonnull:
            # nullable -> non-null : breaking on input, additive on output.
            # A line-based diff cannot always see the enclosing type/input
            # context, so we only return the additive (output) verdict when the
            # position is POSITIVELY known to be output; otherwise default to
            # strict (breaking) per the catalog's default-to-strict policy.
            if is_input:
                return (BREAKING, "graphql.input-nullable-to-nonnull",
                        "Input nullable->non-null breaks clients omitting it (asymmetry rule).")
            if pos_known_output:
                return (ADDITIVE, "graphql.output-nullable-to-nonnull",
                        "Output nullable->non-null promises more; readers still work.")
            return (BREAKING, "graphql.nullable-to-nonnull-position-unknown",
                    "Nullable->non-null tightening; input/output position not "
                    "determinable from a line diff -> default to strict (breaking). "
                    "Confirm with graphql-inspector: additive only if this is an "
                    "OUTPUT field.")
        if b_nonnull and not a_nonnull:
            if is_input:
                return (ADDITIVE, "graphql.input-nonnull-to-nullable",
                        "Input non-null->nullable loosens requirements.")
            return (BREAKING, "graphql.output-nonnull-to-nullable",
                    "Output non-null->nullable forces clients to handle null they assumed absent.")
        return (BREAKING, "graphql.change-field-type",
                "Changing a field's type breaks clients parsing the declared type.")
    if kind == "removed":
        return (BREAKING, "graphql.remove-type-or-field",
                "Operations naming the removed type/field fail validation; deprecate first.")
    if kind == "added":
        return (ADDITIVE, "graphql.add-type-or-field",
                "Clients request fields explicitly; unrequested additions are never sent.")
    return (BREAKING, "graphql.unknown", "Unclassified GraphQL delta; default to breaking.")


def classify_grpc(delta):
    kind = delta.get("kind")
    line = (str(delta.get("after") or delta.get("before") or "")).lower()
    if "reserved" in line:
        return (BEHAVIORAL, "grpc.reserved",
                "reserved keeps a number/name from reuse; wire-safe but consumers may read default.")
    # field-number reuse / change is the canonical foot-gun; line-diff heuristic
    if kind == "changed" and ("= " in line or "=" in line) and ("int" in line or "string" in line
                                                                 or "bool" in line or "bytes" in line):
        return (BREAKING, "grpc.change-field-number-or-type",
                "Changing a field's number or wire type mis-decodes old bytes (numbers are sacred).")
    if kind == "removed":
        if "rpc " in line:
            return (BREAKING, "grpc.remove-rpc", "Callers of a removed RPC get UNIMPLEMENTED.")
        return (BREAKING, "grpc.remove-field-without-reserved",
                "Removing a field without `reserved` frees the number for unsafe reuse.")
    if kind == "added":
        if "rpc " in line:
            return (ADDITIVE, "grpc.add-rpc", "New RPC; existing methods untouched.")
        return (ADDITIVE, "grpc.add-field",
                "New field with a fresh number; old binaries ignore unknown fields.")
    if kind == "changed" and "package" in line:
        return (BREAKING, "grpc.rename-package",
                "Renaming a package changes every fully-qualified path; all clients fail routing.")
    return (BREAKING, "grpc.unknown", "Unclassified gRPC delta; default to breaking.")


def _truthy(v):
    return v not in (None, False, "", 0)


# ---------------------------------------------------------------------------
# consumer resolution (change-classification-rules.md §4)
# ---------------------------------------------------------------------------
def resolve_operations(delta, protocol):
    """Best-effort operation id extraction from a delta path."""
    pth = delta.get("path") or ""
    if protocol == "rest" and pth.lower().startswith("paths."):
        # paths./v1/users.get.responses... -> "GET /v1/users"
        rest = pth[len("paths."):]
        # path segment is up to the first method token
        for m in ("get", "post", "put", "delete", "patch", "head", "options"):
            token = "." + m
            idx = rest.lower().find(token)
            if idx != -1:
                route = rest[:idx]
                return ["%s %s" % (m.upper(), route)]
        return [rest.split(".")[0]]
    return []  # graphql/grpc op resolution is best handled by the agent + registry


def find_api(reg, name):
    for api in reg.get("apis", []):
        if api.get("name") == name:
            return api
    return None


def resolve_consumers(api, affected_ops):
    consumers = api.get("consumers", []) if api else []
    if not consumers:
        return [UNKNOWN_CONSUMER], "low"
    hits, confidence = [], "high"
    aff = set(affected_ops)
    for c in consumers:
        uses = c.get("uses_operations") or []
        if not uses:
            hits.append(c.get("id"))   # unmapped usage => assume affected
            confidence = "low"
        elif not aff or (set(uses) & aff):
            hits.append(c.get("id"))
    if not aff:
        # we could not resolve operations for this delta; be conservative
        confidence = "low"
    return (sorted(set(filter(None, hits))) or [UNKNOWN_CONSUMER]), confidence


CLASSIFIERS = {"rest": classify_rest, "graphql": classify_graphql, "grpc": classify_grpc}


def main(argv):
    p = argparse.ArgumentParser(description="Classify deltas and run the compatibility gate.")
    p.add_argument("--deltas", default="-")
    p.add_argument("--registry", required=True)
    p.add_argument("--api", required=True)
    p.add_argument("--protocol", choices=["rest", "graphql", "grpc"],
                   help="Override protocol when the API is not yet in the registry.")
    p.add_argument("--change")
    p.add_argument("--write-registry", action="store_true")
    args = p.parse_args(argv)

    # load deltas
    if args.deltas in ("-", None):
        raw = sys.stdin.read()
    else:
        if not os.path.exists(args.deltas):
            fail("deltas file not found: %s" % args.deltas)
        with open(args.deltas, "r", encoding="utf-8") as f:
            raw = f.read()
    try:
        deltas = json.loads(raw) if raw.strip() else []
    except Exception as e:
        fail("could not parse deltas JSON: %s" % e)
    if not isinstance(deltas, list):
        fail("deltas must be a JSON list")

    # load registry
    if not os.path.exists(args.registry):
        fail("registry not found: %s (run snapshot_registry.py first)" % args.registry)
    try:
        with open(args.registry, "r", encoding="utf-8") as f:
            reg = json.load(f)
    except Exception as e:
        fail("could not parse registry: %s" % e)

    api = find_api(reg, args.api)
    if api is None:
        eprint("warning: api '%s' not in registry; consumers cannot be resolved "
               "(confidence will be low)." % args.api)
    protocol = args.protocol or (api.get("protocol") if api else None) or "rest"
    classifier = CLASSIFIERS.get(protocol, classify_rest)

    classified = []
    overall = ADDITIVE
    for d in deltas:
        sev, rule_id, rationale = classifier(d)
        ops = resolve_operations(d, protocol)
        if sev in (BREAKING, BEHAVIORAL):
            consumers, confidence = resolve_consumers(api, ops)
        else:
            consumers, confidence = [], ("medium" if not (api and api.get("consumers")) else "high")
        # invariant: breaking/behavioral must never have empty consumers
        if sev in (BREAKING, BEHAVIORAL) and not consumers:
            consumers, confidence = [UNKNOWN_CONSUMER], "low"
        classified.append({
            "path": d.get("path"),
            "kind": d.get("kind"),
            "position": d.get("position"),
            "severity": sev,
            "catalog_rule_id": rule_id,
            "modifiers_applied": [],
            "affected_operations": ops,
            "affected_consumers": consumers,
            "rationale": rationale,
            "confidence": confidence,
        })
        if SEV_RANK[sev] > SEV_RANK[overall]:
            overall = sev

    # ---- gate verdict (change-classification-rules.md §5) ----
    change = None
    if args.change and api:
        for ch in api.get("changes", []):
            if ch.get("id") == args.change:
                change = ch
                break
    migration_registered = bool(change and change.get("migration_path"))
    signoff_recorded = bool(change and change.get("approved_by"))

    if overall == ADDITIVE:
        verdict, exit_code = "pass", 0
    elif overall == BEHAVIORAL:
        if signoff_recorded:
            verdict, exit_code = "pass", 0
        else:
            verdict, exit_code = "hold", 3
    else:  # breaking
        if migration_registered:
            verdict, exit_code = "pass", 0
        else:
            verdict, exit_code = "block", 1

    report = {
        "api": args.api,
        "protocol": protocol,
        "overall_severity": overall,
        "gate_verdict": verdict,
        "exit_code": exit_code,
        "deltas": classified,
        "migration_path_registered": migration_registered,
        "human_signoff_required": overall == BEHAVIORAL,
        "human_signoff_recorded": signoff_recorded,
        "notes": [
            "Overall severity is the MAX across all deltas.",
            "Gate verdict is a pure function of overall_severity, "
            "migration_path_registered, and human_signoff_recorded.",
        ],
    }

    # ---- human summary to stderr ----
    eprint("COMPATIBILITY GATE: %s (overall=%s, exit=%d)"
           % (verdict.upper(), overall, exit_code))
    for c in classified:
        if c["severity"] != ADDITIVE:
            eprint("  [%s] %s -- ops=%s consumers=%s (%s)" % (
                c["severity"], c["path"], c["affected_operations"] or "-",
                c["affected_consumers"] or "-", c["catalog_rule_id"]))
    if exit_code == 1:
        eprint("MERGE BLOCKED: breaking change with no registered migration_path. "
               "Register a migration path (Phase 3) -- do not override this verdict.")
    elif exit_code == 3:
        eprint("HOLD: behavioral change needs human sign-off recorded in the registry "
               "(set changes[].approved_by), then re-run.")

    # ---- optional registry write (never destructive) ----
    if args.write_registry and args.change and api is not None:
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        api.setdefault("changes", [])
        if change is None:
            change = {"id": args.change, "history": []}
            api["changes"].append(change)
        change["severity"] = overall
        change["deltas"] = [
            {k: c[k] for k in ("path", "kind", "position", "severity",
                               "catalog_rule_id", "affected_operations",
                               "affected_consumers", "confidence")}
            for c in classified
        ]
        change["gate_verdict"] = verdict
        change.setdefault("history", []).append({
            "at": now, "event": "classified", "verdict": verdict,
            "overall_severity": overall,
        })
        tmp = args.registry + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(reg, f, indent=2, sort_keys=True, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, args.registry)
        eprint("registry updated: changes['%s'] severity=%s verdict=%s."
               % (args.change, overall, verdict))

    print(json.dumps(report, indent=2, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
