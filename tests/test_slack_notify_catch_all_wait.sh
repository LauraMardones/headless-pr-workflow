#!/usr/bin/env bash
# Checks the Slack payload of the catch_all_wait event.
#
# Payload test for the catch_all_wait event of scripts/slack-notify.sh (issue #1014): the issue link, kind, since,
# days and next step are shown, and "(unknown)" when a queued event carries no next step. No network: curl is a stub.
#
# Usage: bash tests/test_slack_notify_catch_all_wait.sh
# Requires: bash 4+, jq

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
NOTIFY_SCRIPT="$REPO_ROOT/scripts/slack-notify.sh"

PASS=0
FAIL=0
GLOBAL_TMP=$(mktemp -d)
trap 'rm -rf "$GLOBAL_TMP"' EXIT

check() {
    local label="$1"; shift
    if "$@"; then
        echo "PASS: $label"; PASS=$(( PASS + 1 ))
    else
        echo "FAIL: $label"; FAIL=$(( FAIL + 1 ))
    fi
}

mkdir -p "$GLOBAL_TMP/bin"
cat > "$GLOBAL_TMP/bin/curl" << 'STUB'
#!/usr/bin/env bash
while [[ $# -gt 0 ]]; do
    [[ "$1" == "--data" ]] && printf '%s' "$2" > "$CURL_BODY_FILE"
    shift
done
exit 0
STUB
chmod +x "$GLOBAL_TMP/bin/curl"
export CURL_BODY_FILE="$GLOBAL_TMP/body.json"

send() {  # send <event> <context-json> → payload on stdout
    rm -f "$CURL_BODY_FILE"
    PATH="$GLOBAL_TMP/bin:$PATH" SLACK_WEBHOOK_URL="https://hooks.example.com/x" \
        bash "$NOTIFY_SCRIPT" "$1" "$2" >/dev/null 2>&1 || return 1
    cat "$CURL_BODY_FILE"
}

texts() { jq -r '.blocks[].text.text' <<< "$1"; }
STEP='run `/unblock 823` in a reply; then the dispatcher starts /refine 823'
WITH=$(jq -nc --arg s "$STEP" '{issue: 823, issue_title: "T", issue_url: "https://github.com/o/r/issues/823", kind: "unanswered",
    since: "2026-12-14T10:00:00Z", days: 7, next_step: $s}')
WITHOUT='{"issue":823,"issue_title":"T","issue_url":"https://github.com/o/r/issues/823","kind":"unanswered","since":"2026-12-14T10:00:00Z","days":7}'

out=$(send catch_all_wait "$WITH") || out=""
check "catch_all_wait is a known event and posts" test -n "$out"
check "the issue link is shown" grep -qF "<https://github.com/o/r/issues/823|#823 T>" <<< "$(texts "$out")"
check "kind, days and since are shown" grep -qF "unanswered, 7 days since 2026-12-14T10:00:00Z" <<< "$(texts "$out")"
check "the next step is shown" grep -qF "*Next step:* $STEP" <<< "$(texts "$out")"
out=$(send catch_all_wait "$WITHOUT") || out=""
check "a missing next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
