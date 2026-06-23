#!/usr/bin/env python3
# =============================================================================
# check_sunset_ready.py  --  api-contract-governor  (Phase 7: Sunset Gate)
# -----------------------------------------------------------------------------
# PURPOSE
#   The retirement gate. Given a change id, verify that EVERY tracked consumer
#   for that change reports "migrated" AND today >= sunset_at. Only then may a
#   deprecated field/endpoint/version/message be retired. This is a deterministic
#   CI merge-blocker: exit 0 = ready to retire, exit 1 = retirement REFUSED.
#
# USAGE
#   python3 check_sunset_ready.py --registry <path> --api <name> \
#       --change <change_id> [--today YYYY-MM-DD] [--apply]
#
#   --registry  Path to contract-registry.json.
#   --api       API name the change belongs to.
#   --change    The change id to evaluate (e.g. chg-2026-01-rename-email).
#   --today     Override "today" for reproducible CI/eval runs (YYYY-MM-DD).
#               Defaults to the system UTC date.
#   --apply     On a READY (exit 0) verdict ONLY, transition the change
#               state -> "retired" and append an audit record. Without --apply
#               the script is read-only (no destructive default).
#
# OUTPUT
#   Human-readable verdict to stderr; machine JSON to stdout:
#     {ready, window_elapsed, all_migrated, sunset_at, today,
#      pending_consumers[], change_id, api}
#   Exit 0 = ready to retire; exit 1 = NOT ready; exit 2 = usage/lookup error.
#
# GUARANTEES
#   - No network, no secrets, stdlib only. Deterministic given --today.
#   - Read-only unless --apply is passed AND the verdict is ready.
#   - Never deletes registry history; --apply only appends/transitions state.
# =============================================================================

import argparse
import datetime
import json
import os
import sys

MIGRATED = "migrated"


def eprint(*a):
    print(*a, file=sys.stderr)


def fail(msg, code=2):
    eprint("error: " + msg)
    sys.exit(code)


def parse_date(s, what):
    try:
        return datetime.date.fromisoformat(s)
    except Exception:
        fail("invalid %s date %r (expected YYYY-MM-DD)" % (what, s))


def load_registry(path):
    if not os.path.exists(path):
        fail("registry not found: %s" % path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        fail("could not parse registry %s: %s" % (path, e))


def write_registry(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def find_api(reg, name):
    for api in reg.get("apis", []):
        if api.get("name") == name:
            return api
    return None


def find_change(api, change_id):
    for ch in api.get("changes", []):
        if ch.get("id") == change_id:
            return ch
    return None


def main(argv):
    p = argparse.ArgumentParser(description="Sunset/retirement gate for the contract registry.")
    p.add_argument("--registry", required=True)
    p.add_argument("--api", required=True)
    p.add_argument("--change", required=True)
    p.add_argument("--today")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args(argv)

    if args.today:
        today = parse_date(args.today, "today")
    else:
        today = datetime.datetime.now(datetime.timezone.utc).date()

    reg = load_registry(args.registry)
    api = find_api(reg, args.api)
    if api is None:
        fail("api '%s' not found in registry" % args.api)
    change = find_change(api, args.change)
    if change is None:
        fail("change '%s' not found under api '%s'" % (args.change, args.api))

    # --- window-elapsed check ---
    sunset_raw = change.get("sunset_at")
    if not sunset_raw:
        # No sunset date set => cannot possibly be ready to retire.
        verdict = {
            "api": args.api,
            "change_id": args.change,
            "ready": False,
            "window_elapsed": False,
            "all_migrated": False,
            "sunset_at": None,
            "today": today.isoformat(),
            "pending_consumers": [],
            "reasons": ["no sunset_at recorded for this change; set a sunset date first"],
        }
        eprint("SUNSET GATE: NOT READY -- change '%s' has no sunset_at." % args.change)
        print(json.dumps(verdict, indent=2, sort_keys=True))
        return 1
    sunset_at = parse_date(sunset_raw, "sunset_at")
    window_elapsed = today >= sunset_at

    # --- all-migrated check ---
    consumer_status = change.get("consumer_status", {}) or {}
    # Determine the set of consumers in scope. Prefer the change's own
    # consumer_status map; fall back to api-level consumers that use the
    # affected operations if the change tracks none explicitly.
    if not consumer_status:
        # Build from api consumers intersecting the change's affected operations.
        affected_ops = set(change.get("affected_operations", []))
        for c in api.get("consumers", []):
            uses = set(c.get("uses_operations", []))
            if not affected_ops or (uses & affected_ops) or not uses:
                consumer_status[c.get("id")] = c.get("status", "pending")

    pending = sorted(
        cid for cid, st in consumer_status.items()
        if st != MIGRATED and cid is not None
    )
    all_migrated = (len(pending) == 0) and (len(consumer_status) >= 0)
    # Guard: if there are literally zero tracked consumers, we cannot prove
    # safety. Treat unknown blast radius as NOT all-migrated.
    if len(consumer_status) == 0:
        all_migrated = False
        pending = ["<UNKNOWN -- no consumers tracked; discovery incomplete>"]

    ready = bool(window_elapsed and all_migrated)

    reasons = []
    if not window_elapsed:
        reasons.append("deprecation window not elapsed: today %s < sunset_at %s"
                       % (today.isoformat(), sunset_at.isoformat()))
    if not all_migrated:
        reasons.append("consumers not all migrated: %s still pending" % ", ".join(pending))
    if ready:
        reasons.append("all consumers migrated and window elapsed -- safe to retire")

    verdict = {
        "api": args.api,
        "change_id": args.change,
        "ready": ready,
        "window_elapsed": window_elapsed,
        "all_migrated": all_migrated,
        "sunset_at": sunset_at.isoformat(),
        "today": today.isoformat(),
        "pending_consumers": pending,
        "reasons": reasons,
    }

    if ready:
        eprint("SUNSET GATE: READY -- change '%s' may be retired "
               "(all consumers migrated, window elapsed on %s)."
               % (args.change, sunset_at.isoformat()))
    else:
        eprint("SUNSET GATE: NOT READY -- retirement REFUSED for change '%s'." % args.change)
        for r in reasons:
            eprint("  - " + r)
        eprint("Recommended action: chase pending consumers or extend the window "
               "(record the extension + approver in the registry).")

    # --apply only mutates on a ready verdict; otherwise it is a no-op.
    if args.apply and ready:
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        change["state"] = "retired"
        change.setdefault("history", []).append({
            "at": now,
            "event": "retired",
            "by": "check_sunset_ready.py",
            "today": today.isoformat(),
        })
        write_registry(args.registry, reg)
        eprint("registry updated: change '%s' state -> retired." % args.change)
    elif args.apply and not ready:
        eprint("note: --apply ignored; gate is NOT ready (no destructive default).")

    print(json.dumps(verdict, indent=2, sort_keys=True))
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
