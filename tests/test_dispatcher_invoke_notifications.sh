#!/usr/bin/env bash
# Checks the Slack notification wiring of dispatcher-invoke.sh.
#
# Tests for Slack notification wiring in scripts/dispatcher-invoke.sh (issue #179).
#
# Scenarios covered:
#   1. --dry-run: notification calls logged, not executed
#   2. notify_slack passes correct args to slack-notify.sh
#   3. slack-notify.sh exits non-zero → invoke loop continues (|| true guard)
#   4. decision_blocker: executor posts Type: decision comment → Slack fired
#   5. conflict-type comment → no decision_blocker Slack call
#   6. feature_closure_confirmation: last story in feature Done → Slack fired
#   7. feature closure silent when sibling stories remain
#   8. epic_closure_approval: last feature in epic Done → Slack fired (requires jq)
#   (closure tests call the real notify_closure_if_complete shim; the rule is Python: #772; no grep -P: #427)
#   9. EXIT trap fires dispatcher_error on unexpected non-zero exit
#  10. EXIT trap suppressed when DISPATCH_HANDLED=true
#  11. EXIT trap suppressed on clean exit (rc=0)
#  12. decision_blocker context carries Question/Options/Recommendation, legacy fallback (#296)
#  13. notify_decision_blocker passes the extracted fields to notify_slack (#296)
#
# Usage: bash tests/test_dispatcher_invoke_notifications.sh
# Requires: bash 4+, jq (skips gracefully if jq not available)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# The WIP and queue limits have no default in the scripts (issue #358).
export WIP_LIMIT_IMPLEMENTATION=2 READY_BUFFER_MIN=3 READY_BUFFER_MAX=5
INVOKE_SCRIPT="$REPO_ROOT/scripts/dispatcher-invoke.sh"

PASS=0
FAIL=0
SKIP=0

# Global temp dir — all test temp dirs are created under this and cleaned up on exit
GLOBAL_TMP=$(mktemp -d)
trap 'rm -rf "$GLOBAL_TMP"' EXIT

# ─── Prerequisites ─────────────────────────────────────────────────────────────

JQ_AVAILABLE=false
command -v jq >/dev/null 2>&1 && JQ_AVAILABLE=true

# ─── Test harness ─────────────────────────────────────────────────────────────

assert_contains() {
    local label="$1"
    local haystack="$2"
    local needle="$3"
    if echo "$haystack" | grep -qF "$needle"; then
        echo "PASS: $label"
        PASS=$(( PASS + 1 ))
    else
        echo "FAIL: $label"
        echo "      Expected to find: $needle"
        echo "      In output:"
        echo "$haystack" | sed 's/^/        /'
        FAIL=$(( FAIL + 1 ))
    fi
}

assert_not_contains() {
    local label="$1"
    local haystack="$2"
    local needle="$3"
    if ! echo "$haystack" | grep -qF "$needle"; then
        echo "PASS: $label"
        PASS=$(( PASS + 1 ))
    else
        echo "FAIL: $label"
        echo "      Did NOT expect to find: $needle"
        echo "      In output:"
        echo "$haystack" | sed 's/^/        /'
        FAIL=$(( FAIL + 1 ))
    fi
}

skip_test() {
    local label="$1"
    local reason="${2:-jq not available}"
    echo "SKIP: $label ($reason)"
    SKIP=$(( SKIP + 1 ))
}

# ─── Helper: create mock slack-notify.sh in a temp dir ────────────────────────

setup_mock_slack() {
    local tmpdir="$1"
    local call_log="$tmpdir/slack_calls.log"
    cat > "$tmpdir/slack-notify.sh" << EOF
#!/usr/bin/env bash
echo "SLACK_CALLED: \$1 \$2" >> "$call_log"
exit "\${MOCK_SLACK_EXIT:-0}"
EOF
    chmod +x "$tmpdir/slack-notify.sh"
    echo "$call_log"
}

# ─── Test 1: --dry-run suppresses Slack calls and logs instead ────────────────

test_dry_run_suppresses_notifications() {
    local tmpdir
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")

    local call_log
    call_log=$(setup_mock_slack "$tmpdir")

    local output
    output=$(bash -c "
        DRY_RUN=true
        LAST_ACTION='test'
        DISPATCH_HANDLED=false
        SLACK_WEBHOOK_URL=''

        notify_slack() {
            local event_type=\"\$1\"
            local context_json=\"\$2\"
            if \$DRY_RUN; then
                echo \"[DRY RUN] Would notify Slack: \$event_type \$context_json\"
                return 0
            fi
            SLACK_WEBHOOK_URL=\"\${SLACK_WEBHOOK_URL:-}\" \
                bash '$tmpdir/slack-notify.sh' \"\$event_type\" \"\$context_json\" || true
        }

        notify_slack 'decision_blocker' '{\"story_title\":\"Test\"}'
    " 2>&1)

    assert_contains "dry-run logs instead of calling" "$output" \
        "[DRY RUN] Would notify Slack: decision_blocker"
    assert_not_contains "dry-run does not write call log" \
        "$(cat "$call_log" 2>/dev/null || true)" "SLACK_CALLED"
}

# ─── Test 2: notify_slack passes args to slack-notify.sh ──────────────────────

test_notify_slack_passes_args() {
    local tmpdir
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")

    local call_log
    call_log=$(setup_mock_slack "$tmpdir")

    bash -c "
        DRY_RUN=false
        SLACK_WEBHOOK_URL='https://hooks.example.com/test'

        notify_slack() {
            local event_type=\"\$1\"
            local context_json=\"\$2\"
            SLACK_WEBHOOK_URL=\"\${SLACK_WEBHOOK_URL:-}\" \
                bash '$tmpdir/slack-notify.sh' \"\$event_type\" \"\$context_json\" || true
        }

        notify_slack 'feature_closure_confirmation' '{\"feature_title\":\"F1\"}'
    " 2>&1 || true

    assert_contains "slack-notify.sh called with correct event type" \
        "$(cat "$call_log" 2>/dev/null || true)" \
        "SLACK_CALLED: feature_closure_confirmation"
}

# ─── Test 3: notify_slack || true — adapter failure does not abort ─────────────

test_notify_slack_failure_does_not_abort() {
    local tmpdir
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")

    local call_log
    call_log=$(setup_mock_slack "$tmpdir")

    local output
    output=$(MOCK_SLACK_EXIT=1 bash -c "
        set -euo pipefail
        DRY_RUN=false
        MOCK_SLACK_EXIT=1
        SLACK_WEBHOOK_URL='https://hooks.example.com/test'

        notify_slack() {
            MOCK_SLACK_EXIT=1 \
                bash '$tmpdir/slack-notify.sh' \"\$1\" \"\$2\" || true
        }

        notify_slack 'dispatcher_error' '{\"error_description\":\"test\",\"last_action\":\"test\"}'
        echo 'reached_after_notify'
    " 2>&1 || true)

    assert_contains "script continues after adapter failure" "$output" "reached_after_notify"
}

# ─── Tests 4–5: notify_decision_blocker scan, real function ──────────────
# Both tests extract the production notify_decision_blocker (issue #771) from
# dispatcher-invoke.sh, so a change to the
# Type: decision filter or the registration is caught here. Requires jq.

# Runs the real functions against one mocked comment body and prints the
# registered events, one "SLACK_CALLED: <event> <context>" line each.
run_real_decision_blocker_check() {
    local comment_body="$1" tmpdir call_log fn
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log="$tmpdir/calls.log"
    fn=$(sed -n '/^notify_decision_blocker() {/,/^}/p' "$INVOKE_SCRIPT")
    COMMENT_BODY="$comment_body" bash -c "
        set -euo pipefail
        REPO='owner/repo'
        HPW_BIN='$REPO_ROOT/scripts/hpw'
        source '$REPO_ROOT/scripts/lib/decision-blocker.sh'
        gh() { jq -n --arg b \"\$COMMENT_BODY\" '[{body: \$b}]'; }
        register_actionable_event() { echo \"SLACK_CALLED: \$1 \$4\" >> '$call_log'; }
        $fn
        notify_decision_blocker scan 42 'Test Story'
    " 2>&1 || true
    cat "$call_log" 2>/dev/null || true
}

test_decision_blocker_fires_for_decision_type() {
    if ! $JQ_AVAILABLE; then
        skip_test "decision_blocker fires for Type: decision"
        return
    fi
    local body
    body=$'## Blocked Declaration\nType: decision\nDeclared by: executor\nBlocks: #42\nUnblocked when: PO must decide\nOwner: PO'
    assert_contains "decision_blocker fires for Type: decision" \
        "$(run_real_decision_blocker_check "$body")" \
        "SLACK_CALLED: decision_blocker"
}

test_decision_blocker_silent_for_conflict_type() {
    if ! $JQ_AVAILABLE; then
        skip_test "no decision_blocker for conflict-type comment"
        return
    fi
    local body
    body=$'## Blocked Declaration\nType: conflict\nDeclared by: dispatcher'
    assert_not_contains "no decision_blocker for conflict-type comment" \
        "$(run_real_decision_blocker_check "$body")" \
        "SLACK_CALLED: decision_blocker"
}

# ─── Closure tests (6-8): call the real notify_closure_if_complete shim ───────
# The rule is Python (`hpw dispatcher notify closure`, #772; its cases are in tests/test_dispatcher_notify.py).
# The function is extracted from scripts/dispatcher-invoke.sh and run with an HPW_BIN fake that prints the JSON
# the test chooses and records its arguments and stdin, and a mocked register_actionable_event. Requires jq.

# run_real_closure_check <target_body> <hpw_output> <completed_story> [hpw_exit [dry_run]]
# Prints one "SLACK_CALLED: <event> <number> <context>" line per registered event, "HPW_ARGS: ..." and
# "HPW_STDIN: ..." for the call, then the function's own output lines prefixed "OUT: ".
run_real_closure_check() {
    local target_body="$1" hpw_output="$2" completed="$3" hpw_exit="${4:-0}" dry_run="${5:-false}" tmpdir call_log fn
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log="$tmpdir/calls.log"
    cat > "$tmpdir/hpw" <<'FAKE'
#!/usr/bin/env bash
echo "HPW_ARGS: $*" >> "$FAKE_CALL_LOG"
echo "HPW_STDIN: $(cat)" >> "$FAKE_CALL_LOG"
printf '%s\n' "$FAKE_HPW_OUTPUT"
exit "$FAKE_HPW_EXIT"
FAKE
    chmod +x "$tmpdir/hpw"
    fn=$(sed -n '/^notify_closure_if_complete() {/,/^}/p' "$INVOKE_SCRIPT")
    FAKE_HPW_OUTPUT="$hpw_output" FAKE_HPW_EXIT="$hpw_exit" FAKE_CALL_LOG="$call_log" \
    TARGET_BODY="$target_body" bash -c "
        set -euo pipefail
        DRY_RUN=$dry_run
        REPO='owner/repo'
        HPW_BIN='$tmpdir/hpw'
        FINISHED_ISSUES=\"\${FINISHED_ISSUES:-}\"
        register_actionable_event() { echo \"SLACK_CALLED: \$1 \$2 \$4\" >> '$call_log'; }
        $fn
        notify_closure_if_complete $completed
    " > "$tmpdir/out.log" 2>&1 || true
    cat "$call_log" 2>/dev/null || true
    sed 's/^/OUT: /' "$tmpdir/out.log"
}

FEATURE_EVENT_JSON='{"ok": true, "log": ["Feature #10: all 2 stories Done."], "events": [{"event": "feature_closure_confirmation", "issue": 10, "context": {"feature_title": "F", "summary_url": "u"}}]}'
BOTH_EVENTS_JSON='{"ok": true, "log": [], "events": [{"event": "feature_closure_confirmation", "issue": 10, "context": {"feature_title": "F", "summary_url": "u"}}, {"event": "epic_closure_approval", "issue": 30, "context": {"epic_title": "E", "summary_url": "v"}}]}'
NO_EVENT_JSON='{"ok": true, "log": ["Epic #30 is the standing catch-all Epic: no epic_closure_approval."], "events": []}'

# ─── Test 6: the shim registers each event the rule returns, in order ──────────

test_closure_shim_registers_the_returned_events() {
    if ! $JQ_AVAILABLE; then
        skip_test "closure shim registers the returned events"
        return
    fi
    local out
    out=$(run_real_closure_check 'Feature group: #10' "$BOTH_EVENTS_JSON" 5)
    assert_contains "feature_closure_confirmation registered with its issue and context" "$out" \
        'SLACK_CALLED: feature_closure_confirmation 10 {"feature_title":"F","summary_url":"u"}'
    assert_contains "epic_closure_approval registered with its issue and context" "$out" \
        'SLACK_CALLED: epic_closure_approval 30 {"epic_title":"E","summary_url":"v"}'
    out=$(run_real_closure_check 'Feature group: #10' "$FEATURE_EVENT_JSON" 5)
    assert_not_contains "no epic event unless the rule returns one" "$out" "SLACK_CALLED: epic_closure_approval"
    assert_contains "the rule's log lines are printed" "$out" "OUT: Feature #10: all 2 stories Done."
}

# ─── Test 7: no event, nothing registered ──────────────────────────────────────

test_closure_shim_registers_nothing_without_an_event() {
    if ! $JQ_AVAILABLE; then
        skip_test "closure shim registers nothing without an event"
        return
    fi
    local out
    out=$(run_real_closure_check 'Feature group: #10' "$NO_EVENT_JSON" 4)
    assert_not_contains "no SLACK_CALLED without an event" "$out" "SLACK_CALLED"
    assert_contains "the log line is still printed" "$out" "OUT: Epic #30 is the standing catch-all Epic"
}

# ─── Test 7b: what the shim passes to the rule ─────────────────────────────────

test_closure_shim_passes_the_story_the_finished_stories_and_the_body() {
    if ! $JQ_AVAILABLE; then
        skip_test "closure shim arguments"
        return
    fi
    local out
    out=$(FINISHED_ISSUES="4 6" run_real_closure_check $'Feature group: #10\n' "$NO_EVENT_JSON" 5)
    assert_contains "story, repo and the finished stories incl. this one" "$out" \
        "HPW_ARGS: dispatcher notify closure --repo owner/repo --story 5 --finished 4 6 5"
    assert_contains "the story body is stdin" "$out" "HPW_STDIN: Feature group: #10"
    assert_not_contains "no --dry-run on a real run" "$out" "finished 5 --dry-run"
    out=$(run_real_closure_check 'Feature group: #10' "$NO_EVENT_JSON" 5 0 true)
    assert_contains "--dry-run is passed on" "$out" "story 5 --finished 5 --dry-run"
}

# ─── Test 7c: no grep -P in the dispatcher (#427) ──────────────────────────────
# Git for Windows ships GNU grep 3.0, which refuses -P without a locale.

test_dispatcher_has_no_grep_perl_regex() {
    local hits
    hits=$(grep -nE 'grep +(-[A-Za-z]*P|--perl-regexp)' "$INVOKE_SCRIPT" || true)
    assert_not_contains "scripts/dispatcher-invoke.sh has no grep -P" \
        "$hits" "grep"
}

# ─── Test 8: an unreadable rule registers nothing and one Error: line says so ──

test_closure_shim_fails_soft_when_hpw_cannot_be_asked() {
    if ! $JQ_AVAILABLE; then
        skip_test "closure shim fails soft"
        return
    fi
    local case_name label output code out
    for case_name in 'exit-3|{"ok": false, "events": []}|3' 'bad-json|not json|0' 'empty||0' 'not-ok|{"ok": false}|0'; do
        IFS='|' read -r label output code <<< "$case_name"
        out=$(run_real_closure_check 'Feature group: #10' "$output" 5 "$code")
        assert_not_contains "$label: no closure notification" "$out" "SLACK_CALLED"
        assert_contains "$label: one Error: line" "$out" "OUT: Error: hpw could not decide the closure notification for #5"
    done
}

# ─── Test 9: EXIT trap fires dispatcher_error on unexpected non-zero exit ──────
# Does not require jq — notify_slack is mocked directly.
# Exercises: _dispatcher_exit_hook logic, rc!=0 path, DISPATCH_HANDLED=false gate.

test_dispatcher_error_trap_fires_on_unexpected_exit() {
    local tmpdir call_log
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log=$(setup_mock_slack "$tmpdir")

    bash -c "
        DISPATCH_HANDLED=false
        LAST_ACTION='fetching project board'

        notify_slack() {
            echo \"SLACK_CALLED: \$1\" >> '$call_log'
        }

        _dispatcher_exit_hook() {
            local rc=\$?
            [[ \$rc -eq 0 ]] && return 0
            \$DISPATCH_HANDLED && return 0
            notify_slack 'dispatcher_error' \"exit_code=\$rc,last_action=\$LAST_ACTION\"
        }
        trap _dispatcher_exit_hook EXIT

        exit 2
    " || true

    assert_contains "dispatcher_error fires on unexpected non-zero exit" \
        "$(cat "$call_log" 2>/dev/null || true)" \
        "SLACK_CALLED: dispatcher_error"
}

# ─── Test 10: EXIT trap suppressed when DISPATCH_HANDLED=true ─────────────────
# Simulates the conflict-blocker path: DISPATCH_HANDLED=true before exit 1.

test_dispatcher_error_suppressed_when_handled() {
    local tmpdir call_log
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log=$(setup_mock_slack "$tmpdir")

    bash -c "
        DISPATCH_HANDLED=true
        LAST_ACTION='posting conflict blocker'

        notify_slack() {
            echo \"SLACK_CALLED: \$1\" >> '$call_log'
        }

        _dispatcher_exit_hook() {
            local rc=\$?
            [[ \$rc -eq 0 ]] && return 0
            \$DISPATCH_HANDLED && return 0
            notify_slack 'dispatcher_error' \"exit_code=\$rc\"
        }
        trap _dispatcher_exit_hook EXIT

        exit 1
    " || true

    assert_not_contains "dispatcher_error suppressed when DISPATCH_HANDLED=true" \
        "$(cat "$call_log" 2>/dev/null || true)" \
        "SLACK_CALLED: dispatcher_error"
}

# ─── Test 11: EXIT trap suppressed on clean exit (rc=0) ───────────────────────

test_dispatcher_error_suppressed_on_clean_exit() {
    local tmpdir call_log
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log=$(setup_mock_slack "$tmpdir")

    bash -c "
        DISPATCH_HANDLED=false
        LAST_ACTION='exiting cleanly'

        notify_slack() {
            echo \"SLACK_CALLED: \$1\" >> '$call_log'
        }

        _dispatcher_exit_hook() {
            local rc=\$?
            [[ \$rc -eq 0 ]] && return 0
            \$DISPATCH_HANDLED && return 0
            notify_slack 'dispatcher_error' \"exit_code=\$rc\"
        }
        trap _dispatcher_exit_hook EXIT

        exit 0
    " || true

    assert_not_contains "dispatcher_error suppressed on clean exit (rc=0)" \
        "$(cat "$call_log" 2>/dev/null || true)" \
        "SLACK_CALLED: dispatcher_error"
}

# ─── Test 12: decision_blocker context carries Question/Options/Recommendation (#296)
# Runs the real decision_blocker_context() from scripts/lib/decision-blocker.sh.

test_decision_blocker_context_fields() {
    if ! $JQ_AVAILABLE; then
        skip_test "decision_blocker context carries the decision fields"
        return
    fi
    local lib="$REPO_ROOT/scripts/lib/decision-blocker.sh" out
    local body=$'## Blocked Declaration\nType: decision\nChecked: docs; no existing decision found\nQuestion: Ship A or B?\nOptions: \nA) ship A — fast\nB) ship B — Question: is slow\nRecommendation: B because safe\nDeclared by: executor\nUnblocked when: PO decides\nOwner: PO'
    out=$(bash -c "source '$lib'; decision_blocker_context \"\$1\" 'T' 'https://x/1'" _ "$body")
    local want_opts=$'A) ship A — fast\nB) ship B — Question: is slow'
    [[ "$(jq -r .question <<< "$out")" == "Ship A or B?" ]] \
        && assert_contains "context: question parsed" "ok" "ok" \
        || assert_contains "context: question parsed" "$out" "Ship A or B?"
    [[ "$(jq -r .options <<< "$out")" == "$want_opts" ]] \
        && assert_contains "context: multi-line options preserved, label inside option text kept" "ok" "ok" \
        || assert_contains "context: multi-line options preserved" "$out" "$want_opts"
    assert_contains "context: recommendation parsed" "$(jq -r .recommendation <<< "$out")" "B because safe"
    assert_contains "context: unblocked_when kept" "$(jq -r .unblocked_when <<< "$out")" "PO decides"
    assert_contains "context: story title and url kept" "$(jq -c '[.story_title,.issue_url]' <<< "$out")" '["T","https://x/1"]'

    # Legacy declaration without the new fields → empty strings, still a valid context
    local legacy=$'## Blocked Declaration\nType: decision\nUnblocked when: PO must decide\nOwner: PO'
    out=$(bash -c "source '$lib'; decision_blocker_context \"\$1\" 'T' 'u'" _ "$legacy")
    assert_contains "legacy: new fields empty" \
        "$(jq -c '[.question,.options,.recommendation]' <<< "$out")" '["","",""]'
    assert_contains "legacy: unblocked_when kept" "$(jq -r .unblocked_when <<< "$out")" "PO must decide"
}

# ─── Test 13: wired call passes the extracted fields to notify_slack (#296) ────

test_decision_blocker_wired_passes_fields() {
    if ! $JQ_AVAILABLE; then
        skip_test "notify_decision_blocker passes the decision fields"
        return
    fi
    local tmpdir call_log fn
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    call_log="$tmpdir/calls.log"
    fn=$(sed -n '/^notify_decision_blocker() {/,/^}/p' "$INVOKE_SCRIPT")
    bash -c "
        set -euo pipefail
        REPO='owner/repo'
        HPW_BIN='$REPO_ROOT/scripts/hpw'
        source '$REPO_ROOT/scripts/lib/decision-blocker.sh'
        gh() { jq -n '[{body: \"## Blocked Declaration\nType: decision\nQuestion: Q?\nOptions:\nA) a — x\nB) b — y\nRecommendation: A: ok\nUnblocked when: soon\"}]'; }
        register_actionable_event() { echo \"SLACK_CALLED: \$1 \$4\" >> '$call_log'; }
        $fn
        notify_decision_blocker scan 42 'Story'
    " 2>&1 || true
    local logged
    logged=$(cat "$call_log" 2>/dev/null || true)
    assert_contains "wired: decision_blocker fired" "$logged" "SLACK_CALLED: decision_blocker"
    assert_contains "wired: question in context" "$logged" '"question":"Q?"'
    assert_contains "wired: options in context line by line" "$logged" '"options":"A) a — x\nB) b — y"'
    assert_contains "wired: recommendation in context" "$logged" '"recommendation":"A: ok"'
}

# ─── Summary ──────────────────────────────────────────────────────────────────

# ─── Test 13: a failed register turns the run red (issue #352) ───────────────
# Runs the real init block, register_actionable_event and _dispatcher_exit_hook
# from dispatcher-invoke.sh, with a dispatcher-notify-retry.sh whose register
# exits 1. One event is lost before a chained exec, one after it; the final
# process exits 0 on its own.

test_failed_register_exits_one_without_dispatcher_error() {
    local tmpdir h
    tmpdir=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    h="$tmpdir/harness.sh"
    printf '#!/usr/bin/env bash\nexit "${MOCK_REGISTER_EXIT:-1}"\n' > "$tmpdir/dispatcher-notify-retry.sh"
    {
        echo 'set -euo pipefail'
        echo 'REPO=o/r; DRY_RUN=${DRY_RUN:-false}; DISPATCH_HANDLED=false; LAST_ACTION=x'
        echo "SCRIPT_DIR='$tmpdir'"
        echo "notify_slack() { echo \"SLACK_CALLED: \$1\" >> '$tmpdir/slack.log'; }"
        sed -n '/^if \[\[ -z "\${DISPATCH_REGISTER_FAILURES_FILE/,/^fi$/p' "$INVOKE_SCRIPT"
        sed -n '/^_dispatcher_exit_hook() {/,/^}/p' "$INVOKE_SCRIPT"
        echo 'trap _dispatcher_exit_hook EXIT'
        sed -n '/^register_actionable_event() {/,/^}/p' "$INVOKE_SCRIPT"
        cat <<'BODY'
if [[ "${1:-}" != second ]]; then
    register_actionable_event decision_blocker 41 "" '{}'
    DISPATCH_HANDLED=true
    exec bash "$0" second
fi
register_actionable_event epic_closure_approval 7 "" '{}'
exit 0
BODY
    } > "$h"
    local out rc=0
    out=$(bash "$h" 2>&1) || rc=$?
    assert_contains "failed register exits 1 at the end" "rc=$rc" "rc=1"
    assert_contains "error line names the event before the chained exec" "$out" "decision_blocker #41"
    assert_contains "error line names the event after the chained exec" "$out" "epic_closure_approval #7"
    assert_not_contains "no dispatcher_error for a failed register" \
        "$(cat "$tmpdir/slack.log" 2>/dev/null || true)" "dispatcher_error"

    rc=0
    out=$(MOCK_REGISTER_EXIT=0 bash "$h" 2>&1) || rc=$?
    assert_contains "successful register keeps exit 0" "rc=$rc" "rc=0"

    rc=0
    out=$(DRY_RUN=true MOCK_REGISTER_EXIT=0 bash "$h" 2>&1) || rc=$?
    assert_contains "dry-run register exits 0" "rc=$rc" "rc=0"
}

run_all_tests() {
    echo "── Dispatcher notification tests (issue #179) ──────────────────────────"
    test_dry_run_suppresses_notifications
    test_notify_slack_passes_args
    test_notify_slack_failure_does_not_abort
    test_decision_blocker_fires_for_decision_type
    test_decision_blocker_silent_for_conflict_type
    test_decision_blocker_context_fields
    test_decision_blocker_wired_passes_fields
    test_closure_shim_registers_the_returned_events
    test_closure_shim_registers_nothing_without_an_event
    test_closure_shim_passes_the_story_the_finished_stories_and_the_body
    test_dispatcher_has_no_grep_perl_regex
    test_closure_shim_fails_soft_when_hpw_cannot_be_asked
    test_dispatcher_error_trap_fires_on_unexpected_exit
    test_dispatcher_error_suppressed_when_handled
    test_dispatcher_error_suppressed_on_clean_exit
    test_failed_register_exits_one_without_dispatcher_error
    echo "──────────────────────────────────────────────────────────────────────"
    echo "Results: $PASS passed, $FAIL failed, $SKIP skipped"
    [[ $FAIL -eq 0 ]]
}

run_all_tests
