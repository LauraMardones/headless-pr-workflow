#!/usr/bin/env bash
# Checks the Slack payloads of the catch_all_wait, catch_all_overdue and placement_list_missed events.
#
# Payload test for the catch_all_wait event of scripts/slack-notify.sh (issue #1014): the issue link, kind, since,
# days and next step are shown, and "(unknown)" when a queued event carries no next step. The two grouped events of
# issue #1180 show one line per row (link, days), the list link of the reminder and the next step. No network: curl is a stub.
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

ROWS='[{"issue":980,"title":"A","url":"https://github.com/o/r/issues/980","days":5,"since":"2026-12-16T11:59:00Z"},
    {"issue":981,"title":"B","url":"https://github.com/o/r/issues/981","days":6,"since":"2026-12-15T11:59:00Z"}]'
LIST=https://github.com/o/r/issues/538#issuecomment-1
OVERDUE_STEP='reply `#<n>: Decision <letter>` on #538 on GitHub; then the dispatcher'"'"'s next cycle posts a Placement answer on each issue you named.'
for event in catch_all_overdue placement_list_missed; do
    ctx=$(jq -nc --argjson r "$ROWS" --arg s "$OVERDUE_STEP" --arg l "$LIST" '{week: "2026-W51", list_url: $l, count: 2, rows: $r, next_step: $s}')
    out=$(send "$event" "$ctx") || out=""
    check "$event is a known event and posts" test -n "$out"
    check "$event: each row is a link with its days" grep -qF "<https://github.com/o/r/issues/981|#981 B>, 6 days" <<< "$(texts "$out")"
    check "$event: the first row too" grep -qF "<https://github.com/o/r/issues/980|#980 A>, 5 days" <<< "$(texts "$out")"
    check "$event: the rendered next step is shown" grep -qF "*Next step:* $OVERDUE_STEP" <<< "$(texts "$out")"
    out=$(send "$event" "$(jq -c 'del(.next_step)' <<< "$ctx")") || out=""
    check "$event: a missing next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"
done
out=$(send catch_all_overdue "$(jq -nc --argjson r "$ROWS" --arg l "$LIST" '{week: "2026-W51", list_url: $l, count: 2, rows: $r}')") || out=""
check "catch_all_overdue: the list link and week are shown" grep -qF "<$LIST|View the list on GitHub>" <<< "$(texts "$out")"
check "catch_all_overdue: the header names the count and the list week" grep -qF "2 of the list of week 2026-W51" <<< "$(texts "$out")"
out=$(send placement_list_missed "$(jq -nc --argjson r "$ROWS" '{week: "2026-W52", count: 2, rows: $r}')") || out=""
check "placement_list_missed: the header names the week and count, no list link" \
    bash -c '[[ "$1" == *"missed, week 2026-W52*: 2 not delivered"* && "$1" != *"View the list"* ]]' _ "$(texts "$out")"

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
