#!/usr/bin/env bash
# Checks the Feature, Epic and Found under facts in the po_blocker Slack payload.
#
# Payload tests for the po_blocker event in scripts/slack-notify.sh (issue #1112).
# No network: curl is replaced by a stub that records the body.
#
# Usage: bash tests/test_slack_notify_po_blocker.sh
# Requires: bash 4+, jq

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NOTIFY_SCRIPT="$(cd "$SCRIPT_DIR/.." && pwd)/scripts/slack-notify.sh"

PASS=0
FAIL=0
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

check() {
    local label="$1"; shift
    if "$@"; then echo "PASS: $label"; PASS=$(( PASS + 1 ))
    else echo "FAIL: $label"; FAIL=$(( FAIL + 1 )); fi
}

mkdir -p "$TMP/bin"
cat > "$TMP/bin/curl" << 'STUB'
#!/usr/bin/env bash
while [[ $# -gt 0 ]]; do
    [[ "$1" == "--data" ]] && printf '%s' "$2" > "$CURL_BODY_FILE"
    shift
done
exit 0
STUB
chmod +x "$TMP/bin/curl"
export CURL_BODY_FILE="$TMP/body.json"

# texts <context-json> → every block text, one per line
texts() {
    rm -f "$CURL_BODY_FILE"
    PATH="$TMP/bin:$PATH" SLACK_WEBHOOK_URL="https://hooks.example.com/x" \
        bash "$NOTIFY_SCRIPT" po_blocker "$1" >/dev/null 2>&1 || return 1
    jq -r '.blocks[].text.text' "$CURL_BODY_FILE"
}

BASE='{"story_title":"S","issue_url":"https://github.com/o/r/issues/7","blocker_type":"external","unblocked_when":"when fixed","state":"pushed","next_step":"Next step: run `/unblock`"}'

t=$(texts "$(jq -c '. + {feature:"#10 Feature F", epic:"#5 Epic E", found_under:"none"}' <<< "$BASE")")
check "shows the Feature" grep -qF "*Feature:* #10 Feature F" <<< "$t"
check "shows the Epic" grep -qF "*Epic:* #5 Epic E" <<< "$t"
check "shows Found under" grep -qF "*Found under:* none" <<< "$t"

t=$(texts "$BASE")
check "a context without the facts shows unknown for each" \
    bash -c 'grep -qF "*Feature:* unknown" <<< "$1" && grep -qF "*Epic:* unknown" <<< "$1" && grep -qF "*Found under:* unknown" <<< "$1"' _ "$t"

t=$(texts "$(jq -c --arg f "$(printf 'F%.0s' $(seq 1 600))" '. + {feature:$f}' <<< "$BASE")")
check "a long fact is cut to 500 characters" \
    bash -c '[[ "$(grep -F "*Feature:*" <<< "$1" | wc -c)" -le 520 ]]' _ "$t"
check "the issue link and next step stay" bash -c 'grep -qF "<https://github.com/o/r/issues/7|View issue>" <<< "$1" && grep -qF "*Next step:*" <<< "$1"' _ "$t"

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
