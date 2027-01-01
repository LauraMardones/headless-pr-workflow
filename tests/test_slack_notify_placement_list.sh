#!/usr/bin/env bash
# Checks the Slack payload of the placement_list event.
#
# Payload test for the placement_list event of scripts/slack-notify.sh (issue #1171): the week, count, list link,
# one line per row, the reply instructions and the next step; "(unknown)" without a next step. No network: curl is a stub.
#
# Usage: bash tests/test_slack_notify_placement_list.sh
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
STEP=$("$REPO_ROOT/scripts/hpw" next-step render --command '#<n>: Decision <letter>' --number 538 --where "a reply on GitHub" \
    --then "the dispatcher's next cycle posts a Placement answer on each issue you named")
STEP=${STEP#Next step: }
URL="https://github.com/o/r/issues/538#issuecomment-1"
WITH=$(jq -nc --arg s "$STEP" --arg u "$URL" '{week: "2027-W01", count: 2, url: $u,
    rows: [{issue: 1148, title: "Task: Review criteria"}, {issue: 1168, title: "Story: Other"}],
    instructions: "Reply on this issue with one line `#<n>: Decision <letter>` per issue.", next_step: $s}')
WITHOUT=$(jq -c 'del(.next_step)' <<< "$WITH")

out=$(send placement_list "$WITH") || out=""
check "placement_list is a known event and posts" test -n "$out"
check "the week and count are shown" grep -qF "week 2027-W01*: 2 waiting" <<< "$(texts "$out")"
check "the list link is shown" grep -qF "<$URL|View the list on GitHub>" <<< "$(texts "$out")"
check "one line per row" bash -c 'grep -qxF "#1148 Task: Review criteria" <<< "$1" && grep -qxF "#1168 Story: Other" <<< "$1"' _ "$(texts "$out")"
check "the reply instructions are shown" grep -qF '*Reply:* Reply on this issue with one line `#<n>: Decision <letter>`' <<< "$(texts "$out")"
check "the next step rendered by hpw next-step render is shown" grep -qF "*Next step:* $STEP" <<< "$(texts "$out")"
check "the next step names the reply on #538" grep -qF 'reply `#<n>: Decision <letter>` on #538 on GitHub' <<< "$STEP"
out=$(send placement_list "$WITHOUT") || out=""
check "a missing next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"
check "the kind is in docs/NEXT-STEP-KINDS.md" grep -qF "| slack-placement-list | slack:placement_list |" "$REPO_ROOT/docs/NEXT-STEP-KINDS.md"

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
