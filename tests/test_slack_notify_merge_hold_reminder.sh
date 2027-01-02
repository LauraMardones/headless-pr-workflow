#!/usr/bin/env bash
# Checks the Slack payload of the merge_hold_reminder event of scripts/slack-notify.sh (issue #1226, Feature #1202 → F3.3).
#
# The message names the holding issue (linked), the time the hold was set with its hours, the held PRs and the next
# step; "(unknown)" when a queued event carries no next step; a malformed context exits non-zero, as for the other
# events. No network: curl is a stub.
#
# Usage: bash tests/test_slack_notify_merge_hold_reminder.sh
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
STEP="run \`gh issue edit 1202 --repo o/r --remove-label merge-hold\` in a terminal; then the dispatcher's next merge pass merges the held PR."
CTX=$(jq -nc --arg s "$STEP" '{issue: 1202, issue_title: "Feature: merge hold", issue_url: "https://github.com/o/r/issues/1202",
    since: "2027-01-02T08:00:00Z", hours: 5, prs: [77, 78], next_step: $s}')

check "merge_hold_reminder is in KNOWN_EVENTS" grep -qE '^KNOWN_EVENTS=".*\bmerge_hold_reminder\b' "$NOTIFY_SCRIPT"
out=$(send merge_hold_reminder "$CTX") || out=""
check "merge_hold_reminder posts" test -n "$out"
check "the heading is shown" grep -qF "*Merge hold still on*" <<< "$(texts "$out")"
check "the issue link is shown" grep -qF "<https://github.com/o/r/issues/1202|#1202 Feature: merge hold>" <<< "$(texts "$out")"
check "the time the hold was set and its hours are shown" grep -qF "*Hold set:* 2027-01-02T08:00:00Z (5 hours ago)" <<< "$(texts "$out")"
check "the held PRs are shown" grep -qF "*Held PRs:* #77, #78" <<< "$(texts "$out")"
check "the next step is shown" grep -qF "*Next step:* $STEP" <<< "$(texts "$out")"
out=$(send merge_hold_reminder "$(jq -c 'del(.next_step)' <<< "$CTX")") || out=""
check "a missing next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"
rejects() {  # rejects <context-json>: slack-notify.sh exits non-zero and no request is made
    rm -f "$CURL_BODY_FILE"
    ! PATH="$GLOBAL_TMP/bin:$PATH" SLACK_WEBHOOK_URL="https://hooks.example.com/x" \
        bash "$NOTIFY_SCRIPT" merge_hold_reminder "$1" >/dev/null 2>&1 && [[ ! -e "$CURL_BODY_FILE" ]]
}
check "a malformed context exits non-zero and sends nothing" rejects 'not json'
check "a context that is not an object exits non-zero and sends nothing" rejects '[1]'

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
