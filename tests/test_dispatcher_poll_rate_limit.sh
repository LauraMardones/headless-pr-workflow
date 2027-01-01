#!/usr/bin/env bash
# Checks the poll's [RATE LIMIT] line and exit code when GitHub's rate limit is used up.
#
# Issue #660: when the poll's read of the open pull requests fails because the
# GitHub rate limit is used up, it prints one `[RATE LIMIT]` line with the reset
# time, exits 1 as before and starts nothing. A failure that is not a rate limit
# (HTTP 502) prints no such line. A used-up limit whose /rate_limit read fails
# says `resets unknown`.
# Issue #838: the line is built by `hpw dispatcher rate-limit report` (#812) from the
# failed read's error text, so it carries the `next:` part. The fake `hpw` runs the
# real report function with a gateway that answers from MODE.
#
# Usage: bash tests/test_dispatcher_poll_rate_limit.sh
# Requires: bash 4+, jq

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
export WIP_LIMIT_IMPLEMENTATION=2 READY_BUFFER_MIN=3 READY_BUFFER_MAX=5

PASS=0
FAIL=0
GLOBAL_TMP=$(mktemp -d)
trap 'rm -rf "$GLOBAL_TMP"' EXIT
command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not available"; exit 0; }

FAKE_BIN=$(mktemp -d "$GLOBAL_TMP/bin.XXXXXX")
CALL_LOG="$GLOBAL_TMP/curl-calls.log"

# MODE=limit      open PRs: 403 (curl -f fails); /rate_limit: remaining 0, reset 1798200000
# MODE=limit-down open PRs: 403 naming the rate limit; /rate_limit cannot be read
# MODE=bad-gateway open PRs: 502; /rate_limit: remaining 5000
cat > "$FAKE_BIN/curl" << 'CURLMOCK'
#!/usr/bin/env bash
url="${@: -1}"
echo "$url" >> "$MOCK_CALL_LOG"
case "$url" in
    *"/pulls?state=open"*)
        case "$MODE" in
            limit) echo "curl: (22) The requested URL returned error: 403" >&2 ;;
            limit-down) echo "curl: (22) The requested URL returned error: 403 API rate limit exceeded" >&2 ;;
            *) echo "curl: (22) The requested URL returned error: 502" >&2 ;;
        esac
        exit 22 ;;
    *) echo '[]' ;;
esac
exit 0
CURLMOCK
chmod +x "$FAKE_BIN/curl"

# The one PO login read (#710) runs for real before the poll does any work; it reads the environment only.
PYTHON=$(command -v python3 || command -v python || true)
[[ -n "$PYTHON" ]] || { echo "SKIP: python not available"; exit 0; }
cat > "$FAKE_BIN/hpw" << HPWMOCK
#!/usr/bin/env bash
if [[ "\${1:-} \${2:-} \${3:-}" == "dispatcher marker po-login" ]]; then
    shift; PYTHONPATH="$REPO_ROOT/src" exec "$PYTHON" -m headless_pr_workflow.dispatcher "\$@"
fi
HPWMOCK
cat >> "$FAKE_BIN/hpw" << 'HPWMOCK'
if [[ "${1:-} ${2:-}" == "dispatcher rate-limit" ]]; then
    shift; PYTHONPATH="$HPW_SRC" exec "$HPW_PYTHON" -c '
import os, sys
from headless_pr_workflow.dispatcher.cli import main
class Gateway:
    def rate_limit_core(self):
        mode = os.environ["MODE"]
        return (None, None) if mode == "limit-down" else ((0 if mode == "limit" else 5000), 1798200000)
sys.exit(main(sys.argv[1:], gateway_factory=lambda repo: Gateway()))' "$@"
fi
echo "hpw called: $*" >> "$MOCK_CALL_LOG"
exit 1
HPWMOCK
chmod +x "$FAKE_BIN/hpw"

run_poll() {  # <mode> — sets OUT, ERR, RC
    : > "$CALL_LOG"
    RC=0
    OUT=$(PATH="$FAKE_BIN:$PATH" HPW_SRC="$REPO_ROOT/src" HPW_PYTHON="$PYTHON" MODE="$1" MOCK_CALL_LOG="$CALL_LOG" GH_TOKEN="fake-token" \
        HPW_BIN="$FAKE_BIN/hpw" bash "$REPO_ROOT/scripts/dispatcher-poll.sh" --repo "acme/example" 2>"$GLOBAL_TMP/err.log") || RC=$?
    ERR=$(cat "$GLOBAL_TMP/err.log")
}

check() {  # <name> <condition-exit-code>
    if [[ "$2" == "0" ]]; then echo "PASS: $1"; PASS=$(( PASS + 1 )); else echo "FAIL: $1"; echo "$ERR"; FAIL=$(( FAIL + 1 )); fi
}

run_poll limit
check "rate limit: one [RATE LIMIT] line with the reset time" \
    "$([[ "$(grep -c '^\[RATE LIMIT\]' <<< "$ERR")" == 1 ]] && grep -qF '[RATE LIMIT] read open pull requests: GitHub API rate limit used up; resets 2026-12-25T12:00:00Z; next: the first poll after the reset retries; no PO action needed' <<< "$ERR"; echo $?)"
check "rate limit: exit 1, nothing chosen or started" \
    "$([[ "$RC" == 1 && -z "$(jq -r '.next_issue // empty' <<< "$OUT" 2>/dev/null || true)" ]] && ! grep '^hpw called' "$CALL_LOG" | grep -qv 'marker whoami'; echo $?)"
check "rate limit: the existing unreadable lines stay" \
    "$(grep -qF 'Error: could not read the work in flight.' <<< "$ERR" && grep -qF '[IN-FLIGHT] unreadable:' <<< "$ERR"; echo $?)"

run_poll limit-down
check "rate limit with /rate_limit down: resets unknown" \
    "$(grep -qF 'GitHub API rate limit used up; resets unknown; next: the first poll after the reset retries; no PO action needed' <<< "$ERR"; echo $?)"
check "rate limit with /rate_limit down: exit 1" "$([[ "$RC" == 1 ]]; echo $?)"

run_poll bad-gateway
check "HTTP 502: no [RATE LIMIT] line" "$(grep -qF '[RATE LIMIT]' <<< "$ERR" && echo 1 || echo 0)"
check "HTTP 502: exit 1" "$([[ "$RC" == 1 ]]; echo $?)"

echo "Results: $PASS pass, $FAIL fail"
[[ "$FAIL" -eq 0 ]]
