#!/usr/bin/env python3
# =============================================================================
# snapshot_registry.py  --  api-contract-governor  (Phase 0: Inventory & Baseline)
# -----------------------------------------------------------------------------
# PURPOSE
#   Initialize or update the checked-in contract registry baseline for one API.
#   Computes a sha256 over the *normalized* spec, records current_version,
#   baseline_hash, baseline_spec_path, and merges in discovered consumers.
#   This is the Phase 0 exit gate: after a successful run the registry contains
#   a baseline entry (hash + version + consumer list) for the target API.
#
# USAGE
#   python3 snapshot_registry.py --registry <path> --api <name> --spec <path> \
#       --protocol {rest,graphql,grpc} [--consumers consumers.json] \
#       [--version vX] [--derived] [--note "..."]
#
#   --registry    Path to contract-registry.json (created if absent).
#   --api         Logical API name (e.g. "users").
#   --spec        Path to the current/baseline spec file.
#   --protocol    rest | graphql | grpc (auto-detected from extension if omitted).
#   --consumers   Optional JSON file: a list of consumer objects to merge in.
#   --version     Optional version id; defaults to existing or "v1".
#   --derived     Mark the baseline as derived-from-code (lower confidence).
#   --note        Optional free-text note recorded on the baseline.
#
# OUTPUT
#   Writes/updates contract-registry.json (pretty-printed, stable key order).
#   Prints the new/updated baseline entry as JSON to stdout.
#   Exit 0 on successful write; exit 2 on usage / input error.
#
# GUARANTEES
#   - Never deletes existing history; appends/updates in place.
#   - No network, no secrets, stdlib only. Deterministic given the same inputs.
#   - YAML specs are normalized via a structural reader when PyYAML is present;
#     otherwise the raw bytes are hashed (still deterministic) with a warning.
# =============================================================================

import argparse
import datetime
import hashlib
import json
import os
import sys


def eprint(*a):
    print(*a, file=sys.stderr)


def fail(msg, code=2):
    eprint("error: " + msg)
    sys.exit(code)


def detect_protocol(spec_path):
    ext = os.path.splitext(spec_path)[1].lower()
    if ext in (".graphql", ".gql", ".graphqls", ".sdl"):
        return "graphql"
    if ext == ".proto":
        return "grpc"
    # default to REST for json/yaml/yml and unknown
    return "rest"


def load_structured(spec_path):
    """Return a Python object for json/yaml specs, or None for text specs."""
    ext = os.path.splitext(spec_path)[1].lower()
    with open(spec_path, "rb") as f:
        raw = f.read()
    if ext == ".json":
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception as e:
            fail("could not parse JSON spec %s: %s" % (spec_path, e))
    if ext in (".yaml", ".yml"):
        try:
            import yaml  # optional; not required
            return yaml.safe_load(raw.decode("utf-8"))
        except ImportError:
            eprint("warning: PyYAML not installed; hashing raw YAML bytes "
                   "(still deterministic, but whitespace-sensitive). "
                   "Convert to JSON for canonical hashing.")
            return None
        except Exception as e:
            fail("could not parse YAML spec %s: %s" % (spec_path, e))
    # graphql / proto / unknown: treat as text
    return None


def normalized_hash(spec_path):
    """sha256 over a canonical form of the spec.

    Structured specs (json/yaml) are serialized with sorted keys so cosmetic
    reordering does not change the hash. Text specs (graphql/proto) are
    normalized by stripping trailing whitespace per line and collapsing blank
    runs, so reformatting alone does not churn the baseline.
    """
    obj = load_structured(spec_path)
    if obj is not None:
        canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()
    # text fallback
    with open(spec_path, "r", encoding="utf-8", errors="replace") as f:
        lines = [ln.rstrip() for ln in f.read().splitlines()]
    # collapse 2+ consecutive blank lines to a single blank line
    out = []
    blank = False
    for ln in lines:
        if ln == "":
            if not blank:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    canonical = ("\n".join(out)).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def load_registry(path):
    if not os.path.exists(path):
        return {"version": 1, "apis": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        fail("could not parse existing registry %s: %s" % (path, e))
    if not isinstance(data, dict) or "apis" not in data:
        fail("registry %s is not a valid contract registry (missing 'apis')" % path)
    return data


def write_registry(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def find_api(reg, name):
    for api in reg["apis"]:
        if api.get("name") == name:
            return api
    return None


def merge_consumers(existing, incoming):
    """Merge incoming consumer objects into existing list by id (no deletes)."""
    by_id = {c.get("id"): c for c in existing if isinstance(c, dict) and c.get("id")}
    for c in incoming:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = c["id"]
        if cid in by_id:
            by_id[cid].update(c)  # update fields, never drop the consumer
        else:
            # apply field defaults
            c.setdefault("type", "internal")
            c.setdefault("uses_operations", [])
            c.setdefault("hard_to_migrate", False)
            c.setdefault("status", "active")
            by_id[cid] = c
    return list(by_id.values())


def main(argv):
    p = argparse.ArgumentParser(description="Snapshot/update the contract registry baseline.")
    p.add_argument("--registry", required=True)
    p.add_argument("--api", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--protocol", choices=["rest", "graphql", "grpc"])
    p.add_argument("--consumers")
    p.add_argument("--version")
    p.add_argument("--derived", action="store_true")
    p.add_argument("--note")
    args = p.parse_args(argv)

    if not os.path.exists(args.spec):
        fail("spec not found: %s" % args.spec)

    protocol = args.protocol or detect_protocol(args.spec)
    spec_hash = normalized_hash(args.spec)

    incoming_consumers = []
    if args.consumers:
        if not os.path.exists(args.consumers):
            fail("consumers file not found: %s" % args.consumers)
        try:
            with open(args.consumers, "r", encoding="utf-8") as f:
                incoming_consumers = json.load(f)
        except Exception as e:
            fail("could not parse consumers file: %s" % e)
        if isinstance(incoming_consumers, dict) and "consumers" in incoming_consumers:
            incoming_consumers = incoming_consumers["consumers"]
        if not isinstance(incoming_consumers, list):
            fail("consumers file must be a JSON list (or {'consumers': [...]})")

    reg = load_registry(args.registry)
    api = find_api(reg, args.api)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if api is None:
        api = {
            "name": args.api,
            "protocol": protocol,
            "current_version": args.version or "v1",
            "baseline_hash": spec_hash,
            "baseline_spec_path": args.spec,
            "baseline_derived": bool(args.derived),
            "consumers": [],
            "changes": [],
            "history": [],
            "created_at": now,
            "updated_at": now,
        }
        reg["apis"].append(api)
        action = "created"
    else:
        # update baseline but preserve history (append an audit record)
        api.setdefault("history", [])
        prev_hash = api.get("baseline_hash")
        if prev_hash and prev_hash != spec_hash:
            api["history"].append({
                "at": now,
                "event": "baseline_updated",
                "from_hash": prev_hash,
                "to_hash": spec_hash,
            })
        api["protocol"] = protocol
        if args.version:
            api["current_version"] = args.version
        api.setdefault("current_version", "v1")
        api["baseline_hash"] = spec_hash
        api["baseline_spec_path"] = args.spec
        api["baseline_derived"] = bool(args.derived)
        api["updated_at"] = now
        action = "updated"

    if incoming_consumers:
        api["consumers"] = merge_consumers(api.get("consumers", []), incoming_consumers)

    if args.note:
        api.setdefault("history", []).append({"at": now, "event": "note", "text": args.note})

    write_registry(args.registry, reg)

    summary = {
        "action": action,
        "api": api["name"],
        "protocol": api["protocol"],
        "current_version": api["current_version"],
        "baseline_hash": api["baseline_hash"],
        "baseline_spec_path": api["baseline_spec_path"],
        "baseline_derived": api["baseline_derived"],
        "consumer_count": len(api.get("consumers", [])),
        "consumers": [c.get("id") for c in api.get("consumers", [])],
    }
    eprint("registry %s: baseline %s for api '%s' (%s, %s, hash %s, %d consumers)" % (
        action, action, summary["api"], summary["protocol"],
        summary["current_version"], summary["baseline_hash"][:12],
        summary["consumer_count"]))
    if summary["baseline_derived"]:
        eprint("note: baseline is DERIVED from code; mark confidence accordingly.")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
