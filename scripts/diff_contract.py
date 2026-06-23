#!/usr/bin/env python3
# =============================================================================
# diff_contract.py  --  api-contract-governor  (Phase 1: structural diff)
# -----------------------------------------------------------------------------
# PURPOSE
#   Produce a normalized, *structural* diff between a baseline spec and a
#   proposed spec. This script does NOT classify severity -- it only emits the
#   raw deltas that classify_changes.py consumes. It COMPOSES with existing
#   tools: if `oasdiff` (REST) or `buf` (gRPC) is on PATH it shells out to them;
#   otherwise it falls back to an internal structural diff so the skill is never
#   dead without external tools.
#
# USAGE
#   python3 diff_contract.py --baseline <path> --proposed <path> \
#       [--protocol {rest,graphql,grpc}] [--tool {auto,oasdiff,buf,builtin}]
#
#   --baseline  Path to the baseline (old) spec.
#   --proposed  Path to the proposed (new) spec.
#   --protocol  rest | graphql | grpc (auto-detected from extension if omitted).
#   --tool      auto (default) prefers oasdiff/buf when present, else builtin.
#               Force builtin to stay offline / for deterministic eval runs.
#
# OUTPUT
#   JSON list of deltas to stdout, each:
#     {"path","kind"(added|removed|changed),"position","before","after"}
#   "position" hints request/response/schema/transport so the classifier can
#   apply the catalog's position rules. Exit 0 on success, 2 on usage error.
#
# GUARANTEES
#   - No network, no secrets, stdlib only (external tools optional).
#   - Pure structural diff; no severity judgement here.
#   - YAML supported only when PyYAML is installed; otherwise pass JSON.
# =============================================================================

import argparse
import json
import os
import shutil
import subprocess
import sys


def eprint(*a):
    print(*a, file=sys.stderr)


def fail(msg, code=2):
    eprint("error: " + msg)
    sys.exit(code)


def detect_protocol(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".graphql", ".gql", ".graphqls", ".sdl"):
        return "graphql"
    if ext == ".proto":
        return "grpc"
    return "rest"


def load_doc(path):
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as f:
        raw = f.read()
    if ext == ".json":
        return json.loads(raw.decode("utf-8"))
    if ext in (".yaml", ".yml"):
        try:
            import yaml
            return yaml.safe_load(raw.decode("utf-8"))
        except ImportError:
            fail("PyYAML not installed; convert %s to JSON or install pyyaml" % path)
    fail("structured load not supported for %s; use builtin text diff" % path)


# ---------------------------------------------------------------------------
# position inference for REST/OpenAPI dotted paths
# ---------------------------------------------------------------------------
def infer_position(dotted):
    d = dotted.lower()
    if ".responses." in d or ".response" in d:
        if ".headers." in d:
            return "response"  # response header
        return "response.schema.property" if ".properties." in d else "response"
    if ".requestbody" in d or ".parameters" in d or ".request" in d:
        if ".required" in d:
            return "request.param.required"
        return "request.schema.property" if ".properties." in d else "request"
    if d.startswith("paths.") and (".get" in d or ".post" in d or ".put" in d
                                   or ".delete" in d or ".patch" in d):
        return "transport"
    if d.startswith("paths."):
        return "transport"
    if ".enum" in d:
        return "schema.enum"
    if ".components." in d or ".definitions." in d:
        return "schema"
    return "schema"


# ---------------------------------------------------------------------------
# generic recursive structural diff over JSON-like objects
# ---------------------------------------------------------------------------
def walk_diff(base, prop, path, out):
    if isinstance(base, dict) and isinstance(prop, dict):
        for k in base:
            child = path + ("." if path else "") + str(k)
            if k not in prop:
                out.append({"path": child, "kind": "removed",
                            "before": base[k], "after": None})
            else:
                walk_diff(base[k], prop[k], child, out)
        for k in prop:
            if k not in base:
                child = path + ("." if path else "") + str(k)
                out.append({"path": child, "kind": "added",
                            "before": None, "after": prop[k]})
    elif isinstance(base, list) and isinstance(prop, list):
        # Treat lists as sets-of-scalars where possible (enum values, required[]).
        if all(not isinstance(x, (dict, list)) for x in base + prop):
            bset, pset = set(map(_hashable, base)), set(map(_hashable, prop))
            for v in base:
                if _hashable(v) not in pset:
                    out.append({"path": path + "[]", "kind": "removed",
                                "before": v, "after": None})
            for v in prop:
                if _hashable(v) not in bset:
                    out.append({"path": path + "[]", "kind": "added",
                                "before": None, "after": v})
        else:
            n = max(len(base), len(prop))
            for i in range(n):
                child = "%s[%d]" % (path, i)
                if i >= len(base):
                    out.append({"path": child, "kind": "added",
                                "before": None, "after": prop[i]})
                elif i >= len(prop):
                    out.append({"path": child, "kind": "removed",
                                "before": base[i], "after": None})
                else:
                    walk_diff(base[i], prop[i], child, out)
    else:
        if base != prop:
            out.append({"path": path, "kind": "changed",
                        "before": base, "after": prop})


def _hashable(v):
    try:
        hash(v)
        return v
    except TypeError:
        return json.dumps(v, sort_keys=True)


def builtin_structured_diff(baseline, proposed):
    base = load_doc(baseline)
    prop = load_doc(proposed)
    raw = []
    walk_diff(base, prop, "", raw)
    deltas = []
    for d in raw:
        d["position"] = infer_position(d["path"])
        deltas.append(d)
    return deltas


# ---------------------------------------------------------------------------
# text diff for graphql / proto when no structured form is available
# ---------------------------------------------------------------------------
def builtin_text_diff(baseline, proposed, protocol):
    import difflib

    def read(p):
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return [ln.rstrip() for ln in f.read().splitlines()]

    a, b = read(baseline), read(proposed)
    deltas = []
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            # Pair up replaced lines 1:1 so a single edited declaration surfaces
            # as a "changed" delta (lets the classifier apply the nullability
            # asymmetry rule) rather than an unrelated remove+add pair.
            la, lb = i2 - i1, j2 - j1
            paired = min(la, lb)
            for n in range(paired):
                deltas.append({"path": "L%d" % (j1 + n + 1), "kind": "changed",
                               "position": "schema",
                               "before": a[i1 + n], "after": b[j1 + n]})
            for k in range(i1 + paired, i2):
                deltas.append({"path": "L%d" % (k + 1), "kind": "removed",
                               "position": "schema", "before": a[k], "after": None})
            for k in range(j1 + paired, j2):
                deltas.append({"path": "L%d" % (k + 1), "kind": "added",
                               "position": "schema", "before": None, "after": b[k]})
        elif tag == "delete":
            for k in range(i1, i2):
                deltas.append({"path": "L%d" % (k + 1), "kind": "removed",
                               "position": "schema", "before": a[k], "after": None})
        elif tag == "insert":
            for k in range(j1, j2):
                deltas.append({"path": "L%d" % (k + 1), "kind": "added",
                               "position": "schema", "before": None, "after": b[k]})
    eprint("note: %s diff is line-based (text fallback). For precise SDL/proto "
           "deltas install graphql-inspector / buf and let classify_changes.py "
           "apply policy to their output." % protocol)
    return deltas


# ---------------------------------------------------------------------------
# external tool wrappers (compose, do not duplicate)
# ---------------------------------------------------------------------------
def try_oasdiff(baseline, proposed):
    if not shutil.which("oasdiff"):
        return None
    try:
        # oasdiff "changelog" / "diff" output as JSON; format flags vary by
        # version, so we capture raw JSON and pass it through under a wrapper.
        res = subprocess.run(
            ["oasdiff", "diff", baseline, proposed, "--format", "json"],
            capture_output=True, text=True, timeout=120)
    except Exception as e:
        eprint("warning: oasdiff invocation failed (%s); falling back to builtin." % e)
        return None
    if res.returncode not in (0, 1):
        eprint("warning: oasdiff exited %d; falling back to builtin." % res.returncode)
        return None
    out = res.stdout.strip()
    if not out:
        return []
    try:
        parsed = json.loads(out)
    except Exception:
        eprint("warning: could not parse oasdiff JSON; falling back to builtin.")
        return None
    return [{"path": "<oasdiff>", "kind": "changed", "position": "schema",
             "before": None, "after": parsed, "tool": "oasdiff"}]


def try_buf(baseline, proposed):
    # buf breaking compares a module against a git ref; for two files we can
    # only advise. We do not fabricate a diff -- we report tool availability.
    if not shutil.which("buf"):
        return None
    eprint("note: `buf` is available. For gRPC, prefer: "
           "`buf breaking --against '.git#branch=main'` in CI. "
           "diff_contract.py falls back to a line diff for two .proto files.")
    return None


def main(argv):
    p = argparse.ArgumentParser(description="Structural diff between two API specs.")
    p.add_argument("--baseline", required=True)
    p.add_argument("--proposed", required=True)
    p.add_argument("--protocol", choices=["rest", "graphql", "grpc"])
    p.add_argument("--tool", choices=["auto", "oasdiff", "buf", "builtin"], default="auto")
    args = p.parse_args(argv)

    for path in (args.baseline, args.proposed):
        if not os.path.exists(path):
            fail("spec not found: %s" % path)

    protocol = args.protocol or detect_protocol(args.proposed)
    deltas = None

    if args.tool in ("auto", "oasdiff") and protocol == "rest":
        deltas = try_oasdiff(args.baseline, args.proposed)
        if deltas is not None:
            eprint("diff via oasdiff (composed external tool).")

    if deltas is None and args.tool in ("auto", "buf") and protocol == "grpc":
        try_buf(args.baseline, args.proposed)  # advisory only

    if deltas is None:
        # builtin fallback
        ext = os.path.splitext(args.proposed)[1].lower()
        if protocol == "rest" and ext in (".json", ".yaml", ".yml"):
            deltas = builtin_structured_diff(args.baseline, args.proposed)
        else:
            deltas = builtin_text_diff(args.baseline, args.proposed, protocol)

    eprint("diff: %d delta(s) (%s, tool=%s)." % (len(deltas), protocol, args.tool))
    print(json.dumps(deltas, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
