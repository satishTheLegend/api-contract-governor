#!/usr/bin/env bash
# =============================================================================
# discover_internal_consumers.sh  --  api-contract-governor  (Phase 0 / §3.5)
# -----------------------------------------------------------------------------
# PURPOSE
#   Discover *internal* consumers of an API by grepping a search root for a base
#   URL, path string, GraphQL operation name, or proto service import. Feeds the
#   registry's consumers[] list. Advisory only: it surfaces candidates; a human
#   confirms and registers them via snapshot_registry.py --consumers.
#
# USAGE
#   discover_internal_consumers.sh <search_root> <pattern> [pattern2 ...]
#
#   <search_root>  Directory to scan (e.g. an org monorepo checkout).
#   <pattern...>   One or more match strings, e.g.:
#                    "/v1/users"                 (REST path)
#                    "users.v1.UserService"      (gRPC service)
#                    "GetUser"                    (GraphQL op / RPC name)
#
#   Environment knobs (optional):
#     PROTOCOL=rest|graphql|grpc   Annotates output only.
#     EXCLUDE="dir1,dir2,*.min.js" Comma-separated globs/dirs to skip.
#     CONTEXT=0|1                  1 => print file:line:match (default 1).
#
# OUTPUT
#   stdout: candidate hits as "file:line:match", then a deduped summary of
#           candidate consumer directories (top-level dir under search_root).
#   stderr: a count and guidance.
#   Exit 0 ALWAYS (discovery is advisory; absence of hits is not an error).
#
# GUARANTEES
#   - No network, no secrets. Uses ripgrep if present, else grep -rIn.
#   - Read-only: never writes or modifies any file.
# =============================================================================

set -u

usage() {
  grep -E '^#( |$)' "$0" | sed -E 's/^# ?//'
  exit 0
}

if [ "$#" -lt 2 ] || [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  usage
fi

SEARCH_ROOT="$1"; shift
PATTERNS=("$@")
PROTOCOL="${PROTOCOL:-unspecified}"
CONTEXT="${CONTEXT:-1}"

if [ ! -d "$SEARCH_ROOT" ]; then
  echo "error: search root is not a directory: $SEARCH_ROOT" >&2
  exit 0   # advisory: still exit 0 so callers/CI treat discovery as non-fatal
fi

# Build exclude args.
RG_EXCLUDES=()
GREP_EXCLUDE_DIRS=()
GREP_EXCLUDE_GLOBS=()
DEFAULT_EXCLUDES=".git node_modules vendor dist build .venv __pycache__ target"
for d in $DEFAULT_EXCLUDES; do
  RG_EXCLUDES+=(--glob "!**/$d/**")
  GREP_EXCLUDE_DIRS+=(--exclude-dir="$d")
done
if [ -n "${EXCLUDE:-}" ]; then
  IFS=',' read -r -a USER_EXCL <<< "$EXCLUDE"
  for e in "${USER_EXCL[@]}"; do
    e="$(printf '%s' "$e" | tr -d '[:space:]')"
    [ -z "$e" ] && continue
    if printf '%s' "$e" | grep -q '[*?]'; then
      RG_EXCLUDES+=(--glob "!$e")
      GREP_EXCLUDE_GLOBS+=(--exclude="$e")
    else
      RG_EXCLUDES+=(--glob "!**/$e/**")
      GREP_EXCLUDE_DIRS+=(--exclude-dir="$e")
    fi
  done
fi

USE_RG=0
if command -v rg >/dev/null 2>&1; then
  USE_RG=1
fi

# Collect raw hits across all patterns into a temp file.
TMP_HITS="$(mktemp 2>/dev/null || echo /tmp/acg_hits.$$)"
trap 'rm -f "$TMP_HITS"' EXIT

for pat in "${PATTERNS[@]}"; do
  [ -z "$pat" ] && continue
  if [ "$USE_RG" -eq 1 ]; then
    # -F fixed string, -n line numbers, -I skip binary, --no-heading flat output
    rg -F -n -I --no-heading ${RG_EXCLUDES[@]+"${RG_EXCLUDES[@]}"} \
      -- "$pat" "$SEARCH_ROOT" >> "$TMP_HITS" 2>/dev/null
  else
    grep -rIn -F ${GREP_EXCLUDE_DIRS[@]+"${GREP_EXCLUDE_DIRS[@]}"} \
      ${GREP_EXCLUDE_GLOBS[@]+"${GREP_EXCLUDE_GLOBS[@]}"} \
      -- "$pat" "$SEARCH_ROOT" >> "$TMP_HITS" 2>/dev/null
  fi
done

# De-duplicate hits.
SORTED_HITS="$(sort -u "$TMP_HITS" 2>/dev/null)"
HIT_COUNT="$(printf '%s\n' "$SORTED_HITS" | grep -c . 2>/dev/null || echo 0)"

echo "# api-contract-governor: internal consumer discovery"
echo "# search_root: $SEARCH_ROOT"
echo "# protocol:    $PROTOCOL"
echo "# patterns:    ${PATTERNS[*]}"
echo "# tool:        $([ "$USE_RG" -eq 1 ] && echo ripgrep || echo grep)"
echo ""

if [ "$HIT_COUNT" -eq 0 ]; then
  echo "# (no candidate consumers found for the given patterns)"
  echo "candidates_found=0" >&2
  echo "note: zero hits is NOT proof of zero consumers -- partner/SDK/mobile" >&2
  echo "      consumers live outside this tree. Mark discovery confidence accordingly." >&2
  exit 0
fi

if [ "$CONTEXT" -eq 1 ]; then
  echo "## candidate hits (file:line:match)"
  printf '%s\n' "$SORTED_HITS"
  echo ""
fi

# Summarize candidate consumer directories: the path segment immediately under
# the search root, which usually maps to a service/repo in a monorepo.
echo "## candidate consumer dirs (top-level under search_root, with hit counts)"
ROOT_NORM="${SEARCH_ROOT%/}"
printf '%s\n' "$SORTED_HITS" \
  | sed -E "s#^${ROOT_NORM}/##" \
  | sed -E 's#(/[^/]+)?/[^/]+:[0-9]+:.*$##; s#/[^/]+:[0-9]+:.*$##; s#:[0-9]+:.*$##' \
  | awk -F/ 'NF>0 {print $1}' \
  | sort | uniq -c | sort -rn

echo ""
echo "candidates_found=$HIT_COUNT" >&2
echo "next: confirm these are real consumers, map each to the operations it uses," >&2
echo "      then register them: snapshot_registry.py --consumers consumers.json" >&2
exit 0
