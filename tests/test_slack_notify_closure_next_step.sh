#!/usr/bin/env bash
# Checks that the closure events of slack-notify.sh show the next step.
#
# Payload tests for the closure events of scripts/slack-notify.sh (issue #891):
# feature_closure_confirmation and epic_closure_approval show the next step,
# and "(unknown)" when a queued event carries none. No network: curl is a stub.
#
# Usage: bash tests/test_slack_notify_closure_next_step.sh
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

# send <event> <context-json> → payload on stdout
send() {
    rm -f "$CURL_BODY_FILE"
    PATH="$GLOBAL_TMP/bin:$PATH" SLACK_WEBHOOK_URL="https://hooks.example.com/x" \
        bash "$NOTIFY_SCRIPT" "$1" "$2" >/dev/null 2>&1 || return 1
    cat "$CURL_BODY_FILE"
}

texts() { jq -r '.blocks[].text.text' <<< "$1"; }
STEP='Next step: run `/verify-closure 891` in Claude Code or Codex; then the issue closes on the PO reply yes.'

for pair in "feature_closure_confirmation:feature_title:Feature" "epic_closure_approval:epic_title:Epic"; do
    IFS=: read -r event key kind <<< "$pair"
    with=$(jq -nc --arg k "$key" --arg s "$STEP" '{($k): "T", summary_url: "https://github.com/o/r/issues/891", issue: 891, next_step: $s}')
    without=$(jq -nc --arg k "$key" '{($k): "T", summary_url: "https://github.com/o/r/issues/891"}')

    out=$(send "$event" "$with")
    check "$event: the title is shown" grep -qF "*$kind:* T" <<< "$(texts "$out")"
    check "$event: the summary link is shown" grep -qF "View summary" <<< "$(texts "$out")"
    check "$event: the next step is shown" grep -qF "*Next step:* $STEP" <<< "$(texts "$out")"

    out=$(send "$event" "$without")
    check "$event: a queued event without a next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"
    out=$(send "$event" "$(jq -c '. + {next_step: 5}' <<< "$without")")
    check "$event: a non-string next step shows (unknown)" grep -qF "*Next step:* (unknown)" <<< "$(texts "$out")"
done

echo "Passed: $PASS, failed: $FAIL"
[[ $FAIL -eq 0 ]]
