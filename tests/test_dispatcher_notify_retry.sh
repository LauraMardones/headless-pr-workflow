#!/usr/bin/env bash
# Checks the retry of PO-action Slack notifications by dispatcher-notify-retry.sh.
#
# Tests for scripts/dispatcher-notify-retry.sh (issue #295): retry of the
# Slack notifications that need PO action, with a fake slack-notify.sh that
# fails then succeeds and a fake gh.
#
# Usage: bash tests/test_dispatcher_notify_retry.sh

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PASS=0
FAIL=0

GLOBAL_TMP=$(mktemp -d)
trap 'rm -rf "$GLOBAL_TMP"' EXIT

command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not available"; exit 0; }

check() {  # check <label> <condition-result 0|1>
    if [[ "$2" == 0 ]]; then echo "PASS: $1"; PASS=$(( PASS + 1 ))
    else echo "FAIL: $1"; FAIL=$(( FAIL + 1 )); fi
}

# Fresh sandbox: a copy of the script next to a fake slack-notify.sh, a fake gh
# on PATH, and a state directory shared by every run of one test.
setup() {
    T=$(mktemp -d "$GLOBAL_TMP/XXXXXX")
    mkdir -p "$T/scripts" "$T/bin" "$T/gh" "$T/state"
    cp "$REPO_ROOT/scripts/dispatcher-notify-retry.sh" "$T/scripts/"
    cat > "$T/scripts/slack-notify.sh" <<FAKE
#!/usr/bin/env bash
echo "\$1 \$2" >> "$T/slack.log"
[[ -e "$T/slack-fail" ]] && exit 1
# slack-hold: signal the start of a delivery and wait for slack-release (issue #1220)
if [[ -e "$T/slack-hold" ]]; then touch "$T/slack-started"; while [[ ! -e "$T/slack-release" ]]; do sleep 0.02; done; fi
exit 0
FAKE
    cat > "$T/bin/gh" <<FAKE
#!/usr/bin/env bash
# fake gh: only "gh api [--paginate] <path> [-X POST -f body=...] [--jq ...]"
shift
path=""; post=false; jq=""
while [[ \$# -gt 0 ]]; do
    case "\$1" in
        --paginate) shift ;;
        -X) post=true; shift 2 ;;
        -f) echo "\$path :: \$2" >> "$T/gh/posts.log"; shift 2 ;;
        --jq) jq="\$2"; shift 2 ;;
        *) path="\$1"; shift ;;
    esac
done
n=\$(echo "\$path" | sed -E 's#^repos/[^/]+/[^/]+/issues/([0-9]+).*#\1#')
if [[ "\$path" == user ]]; then
    echo "dispatcher-bot"
elif [[ "\$path" == */comments* ]]; then
    \$post && exit 0
    [[ -e "$T/gh/comments_fail_\$n" ]] && exit 1
    cat "$T/gh/comments_\$n.json" 2>/dev/null || echo '[]'
else
    cat "$T/gh/state_\$n" 2>/dev/null || echo open
fi
FAKE
    # fake hpw next to the script (its default HPW_BIN): the verified write of
    # issue #432 reaches the fake gh the way the script's old direct call did.
    cat > "$T/scripts/hpw" <<'FAKE'
#!/usr/bin/env bash
if [[ "$1 $2 $3" == "dispatcher marker po-login" || "$1 $2 $3" == "dispatcher marker po-unblock" ]]; then
    # The one PO login read (#710) and the one /unblock rule (#1121): the real blocks, which read no GitHub.
    shift
    PYTHONPATH="$HPW_TEST_REPO_ROOT/src" exec "$HPW_TEST_PYTHON" -m headless_pr_workflow.dispatcher "$@"
fi
if [[ "$1 $2" == "dispatcher state" ]]; then
    # Block 3 (issue #434): the real state block. $T/unreadable makes the actionable-events file
    # unreadable (chmod 000 does not block root or Windows Git Bash).
    here="$(cd "$(dirname "$0")/.." && pwd)"
    echo "$3" >> "$here/state.calls"   # the operation, so a test can wait for a lock call (issue #1220)
    if [[ -e "$here/unreadable" && "$3 $4 $5" == "read --name actionable-events" ]]; then
        echo '{"ok": false, "block": "state", "operation": "read", "result": "unreadable", "name": "actionable-events", "reason": "read-failed", "data": [], "error": "read: Input/output error"}'
        exit 3
    fi
    shift
    PYTHONPATH="$HPW_TEST_REPO_ROOT/src" exec "$HPW_TEST_PYTHON" -m headless_pr_workflow.dispatcher "$@"
fi
if [[ "$1 $2 $3" == "dispatcher marker list" ]]; then
    # Block 2 (issue #433): the comments of the dispatcher's own account (the fake gh's login).
    shift 3
    repo="" number="" marker=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --repo) repo="$2"; shift 2 ;;
            --number) number="$2"; shift 2 ;;
            --marker=*) marker="${1#--marker=}"; shift ;;
            *) shift ;;
        esac
    done
    bot=$(gh api user --jq '.login') && [[ -n "$bot" ]] || exit 3
    comments=$(gh api --paginate "repos/$repo/issues/$number/comments?per_page=100" | jq -s 'add // []') || exit 3
    jq -c --arg bot "$bot" --arg m "$marker" '{ok: true, block: "marker", operation: "list", result: "read", error: null,
        comments: [.[] | select((.user.login // "") == $bot and ((.body // "") | contains($m)))
                       | {id: (.id // 0), created_at: (.created_at // ""), body: (.body // "")}]}' <<< "$comments"
    exit 0
fi
if [[ "$1 $2" == "dispatcher catch-all-age" ]]; then
    # Issue #1014: the resolution read; $T/age.json is its answer, $T/age-fail makes the command fail, age.calls counts reads.
    here="$(cd "$(dirname "$0")/.." && pwd)"
    echo "$*" >> "$here/age.calls"
    [[ -e "$here/age-fail" ]] && exit 3
    cat "$here/age.json"
    exit 0
fi
if [[ "$1 $2 $3" == "dispatcher merge-step hold" ]]; then
    # Issue #1226: the resolution read of merge_hold_reminder; $T/hold.json is its answer, $T/hold-fail makes it fail.
    here="$(cd "$(dirname "$0")/.." && pwd)"
    echo "$*" >> "$here/hold.calls"
    [[ -e "$here/hold-fail" ]] && exit 3
    cat "$here/hold.json"
    exit 0
fi
[[ "$1 $2 $3" == "dispatcher write comment" ]] || { echo "fake hpw: unsupported: $*" >&2; exit 2; }
shift 3
repo="" number="" file=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo) repo="$2"; shift 2 ;;
        --number) number="$2"; shift 2 ;;
        --body-file) file="$2"; shift 2 ;;
        *) shift ;;
    esac
done
if gh api "repos/$repo/issues/$number/comments" -X POST -f body="$(cat "$file")" >/dev/null 2>&1; then
    echo '{"ok": true, "block": "write", "operation": "comment", "result": "written", "error": null}'
    exit 0
fi
echo '{"ok": false, "block": "write", "operation": "comment", "result": "failed", "error": "write comment: refused"}'
exit 1
FAKE
    chmod +x "$T/scripts/"*.sh "$T/scripts/hpw" "$T/bin/gh"
    export PATH="$T/bin:$PATH" DISPATCHER_STATE_DIR="$T/state"
    export HPW_TEST_REPO_ROOT="$REPO_ROOT" HPW_TEST_PYTHON="${HPW_TEST_PYTHON:-$(command -v python3 || command -v python)}"
    export SLACK_WEBHOOK_URL=x
    unset HPW_BIN  # the script then uses the fake hpw next to it, whatever the caller exported
}

retry() { bash "$T/scripts/dispatcher-notify-retry.sh" "$@" 2>"$T/stderr"; }
reg_decision() {  # reg_decision <issue> <since>
    retry register --repo o/r --event decision_blocker --issue "$1" --since "$2" --context '{"story_title":"S"}'
}
reg_stop() {  # reg_stop <issue> <since>
    retry register --repo o/r --event failure_stop --issue "$1" --since "$2" --context '{"threshold":3}'
}
slack_count() { [[ -e "$T/slack.log" ]] && wc -l < "$T/slack.log" || echo 0; }
STATE() { echo "$T/state/o/r/actionable-events"; }

test_fail_then_succeed_delivers_once() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    touch "$T/slack-fail"
    retry run --repo o/r; rc1=$?
    rm "$T/slack-fail"
    retry run --repo o/r; rc2=$?
    retry run --repo o/r
    check "first failing cycle exits 0 (within bound)" $(( rc1 ))
    check "second cycle succeeds" $(( rc2 ))
    check "attempts: 1 failed + 1 delivered, none on third run" $(( $(slack_count) == 2 ? 0 : 1 ))
    check "recorded as delivered once" $(( $(jq -s '[.[]|select(.delivered)]|length' "$(STATE)") == 1 ? 0 : 1 ))
}

test_delivered_event_not_resent_when_registered_again() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    retry run --repo o/r
    reg_decision 7 2026-10-14T10:00:00Z
    retry run --repo o/r
    check "re-registering a delivered unresolved blocker sends nothing" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_closure_events_retried() {
    setup
    touch "$T/slack-fail"
    retry register --repo o/r --event feature_closure_confirmation --issue 10 --context '{"feature_title":"F"}'
    retry register --repo o/r --event epic_closure_approval --issue 20 --context '{"epic_title":"E"}'
    retry run --repo o/r
    rm "$T/slack-fail"; : > "$T/slack.log"
    retry run --repo o/r
    retry run --repo o/r
    check "both closure events sent once after recovery" $(( $(slack_count) == 2 ? 0 : 1 ))
    check "both recorded delivered" $(( $(jq -s '[.[]|select(.delivered)]|length' "$(STATE)") == 2 ? 0 : 1 ))
    check "state is per event" $(( $(jq -s '[.[].key]|unique|length' "$(STATE)") == 2 ? 0 : 1 ))
}

test_unblock_stops_retry_even_if_undelivered() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    echo '[{"user":{"login":"LauraMardones"},"created_at":"2026-10-14T11:00:00Z","body":"ok\n/unblock\n"}]' > "$T/gh/comments_7.json"
    touch "$T/slack-fail"
    retry run --repo o/r; rc=$?
    check "resolved by /unblock: exit 0" $(( rc ))
    check "resolved by /unblock: no attempt" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "resolved by /unblock: record dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_unblock_by_someone_else_or_before_blocker_does_not_resolve() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    echo '[{"user":{"login":"other"},"created_at":"2026-10-14T11:00:00Z","body":"/unblock"},
          {"user":{"login":"LauraMardones"},"created_at":"2026-10-14T09:00:00Z","body":"/unblock"},
          {"user":{"login":"LauraMardones"},"created_at":"2026-10-14T11:00:00Z","body":"please do not /unblock yet"}]' > "$T/gh/comments_7.json"
    retry run --repo o/r
    check "only a PO standalone /unblock after the blocker resolves" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_closed_issue_stops_retry() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    retry register --repo o/r --event feature_closure_confirmation --issue 10 --context '{}'
    reg_stop 8 2026-10-14T10:00:00Z
    echo closed > "$T/gh/state_7"; echo closed > "$T/gh/state_10"; echo closed > "$T/gh/state_8"
    touch "$T/slack-fail"
    retry run --repo o/r
    check "closed issue/Feature: only the failure_stop is attempted" $(( $(slack_count) == 1 ? 0 : 1 ))
    check "closed issue/Feature: records dropped, the failure_stop kept (#1107)" \
        $(jq -se '[.[].event] == ["failure_stop"]' "$(STATE)" >/dev/null; echo $?)
}

# Issue #1107: a closed issue never ends a failure stop, so its alert is sent once and kept until the PO's /unblock.
test_failure_stop_on_a_closed_issue_is_sent_once_and_kept_until_the_po_unblock() {
    setup
    reg_stop 8 2026-10-14T10:00:00Z
    echo closed > "$T/gh/state_8"
    retry run --repo o/r; rc=$?
    retry run --repo o/r
    check "failure_stop closed issue: exit 0" $(( rc ))
    check "failure_stop closed issue: sent once" $(( $(slack_count) == 1 ? 0 : 1 ))
    check "failure_stop closed issue: record kept" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    echo '[{"user":{"login":"other"},"created_at":"2026-10-14T11:00:00Z","body":"/unblock"},
          {"user":{"login":"LauraMardones"},"created_at":"2026-10-14T09:00:00Z","body":"/unblock"}]' > "$T/gh/comments_8.json"
    retry run --repo o/r
    check "failure_stop closed issue: another author's or an earlier /unblock keeps it" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    echo '[{"user":{"login":"LauraMardones"},"created_at":"2026-10-14T11:00:00Z","body":"/unblock"}]' > "$T/gh/comments_8.json"
    touch "$T/gh/comments_fail_8"
    retry run --repo o/r
    check "failure_stop closed issue: unreadable comments keep it" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    rm "$T/gh/comments_fail_8"
    retry run --repo o/r
    check "failure_stop closed issue: dropped after the PO's /unblock" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
    check "failure_stop closed issue: logged as resolved" $(grep -q 'Resolved, dropping: failure_stop:8' "$T/stderr"; echo $?)
    check "failure_stop closed issue: still sent only once" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_new_blocker_after_resolved_one_notifies_once() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    retry run --repo o/r
    echo '[{"user":{"login":"LauraMardones"},"created_at":"2026-10-14T11:00:00Z","body":"/unblock"}]' > "$T/gh/comments_7.json"
    retry run --repo o/r   # resolved: dropped
    reg_decision 7 2026-10-14T12:00:00Z
    retry run --repo o/r
    retry run --repo o/r
    check "first blocker + new blocker = two deliveries" $(( $(slack_count) == 2 ? 0 : 1 ))
}

test_po_blocker_is_delivered_with_the_facts_of_its_declaration_comment() {
    setup
    local since=2026-10-14T10:00:00Z decl
    decl=$'## Blocked Declaration\nType: external\nFeature: #10 Feature F\nEpic: #5 Epic E\nFound under: none'
    jq -n --arg b "$decl" --arg s "$since" '[{"user":{"login":"dispatcher-bot"},"created_at":$s,"body":$b}]' > "$T/gh/comments_7.json"
    retry register --repo o/r --event po_blocker --issue 7 --since "$since" --context '{"story_title":"S","next_step":"n"}'
    retry run --repo o/r
    check "po_blocker context carries the facts of the posted declaration" \
        $(grep '^po_blocker ' "$T/slack.log" | cut -d' ' -f2- | jq -e '.feature == "#10 Feature F" and .epic == "#5 Epic E" and .found_under == "none" and .story_title == "S"' >/dev/null; echo $?)
}

test_po_blocker_with_an_unreadable_comment_list_is_still_delivered() {
    setup
    touch "$T/gh/comments_fail_7"
    retry register --repo o/r --event po_blocker --issue 7 --since 2026-10-14T10:00:00Z --context '{"story_title":"S"}'
    retry run --repo o/r
    check "delivered once with empty facts" \
        $(( $(slack_count) == 1 ? 0 : 1 ))
    check "the facts are empty strings" \
        $(grep '^po_blocker ' "$T/slack.log" | cut -d' ' -f2- | jq -e '(.feature // "") == "" and (.epic // "") == "" and (.found_under // "") == ""' >/dev/null; echo $?)
}

test_po_blocker_without_a_matching_declaration_gets_empty_facts() {
    setup
    echo '[{"user":{"login":"dispatcher-bot"},"created_at":"2026-10-14T09:00:00Z","body":"## Blocked Declaration\nFeature: #1 Old"}]' > "$T/gh/comments_7.json"
    retry register --repo o/r --event po_blocker --issue 7 --since 2026-10-14T10:00:00Z --context '{"story_title":"S"}'
    retry run --repo o/r
    check "a declaration at another time is not used" \
        $(grep '^po_blocker ' "$T/slack.log" | cut -d' ' -f2- | jq -e '(.feature // "") == ""' >/dev/null; echo $?)
}

test_persistent_failure_is_red_and_comments_once() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    touch "$T/slack-fail"
    retry run --repo o/r; r1=$?
    retry run --repo o/r; r2=$?
    check "cycles 1 and 2 stay within the bound (exit 0)" $(( r1 + r2 ))
    check "no comment before the bound" $(( $(cat "$T/gh/posts.log" 2>/dev/null | wc -l) == 0 ? 0 : 1 ))
    retry run --repo o/r; r3=$?
    retry run --repo o/r; r4=$?
    check "cycle 3 ends red" $(( r3 == 1 ? 0 : 1 ))
    check "later failing cycles stay red" $(( r4 == 1 ? 0 : 1 ))
    check "exactly one comment" $(( $(grep -c " :: " "$T/gh/posts.log") == 1 ? 0 : 1 ))
    check "comment names event, issue and first failure" \
        $(grep -q 'decision_blocker.*#7.*first failed attempt: 20' "$T/gh/posts.log"; echo $?)
    check "stdout stays empty" $(( $(retry run --repo o/r | wc -c) == 0 ? 0 : 1 ))
    rm "$T/slack-fail"
    retry run --repo o/r; r5=$?
    check "recovery delivers and exits 0" $(( r5 + ($(slack_count) == 6 ? 0 : 1) ))
}

test_drain_delivers_without_counting_failures() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    touch "$T/slack-fail"
    for _ in 1 2 3 4; do retry run --repo o/r --drain; rc=$?; done
    check "failing drains never exit red" $(( rc ))
    check "failing drains post no comment" $(( $(cat "$T/gh/posts.log" 2>/dev/null | wc -l) == 0 ? 0 : 1 ))
    check "failing drains leave failed_cycles at 0" $(( $(jq -s '.[0].failed_cycles' "$(STATE)") == 0 ? 0 : 1 ))
    rm "$T/slack-fail"
    retry run --repo o/r --drain
    check "a drain delivers and records the event" $(( $(jq -s '[.[]|select(.delivered)]|length' "$(STATE)") == 1 ? 0 : 1 ))
    retry run --repo o/r
    check "the cycle's own run sends nothing more" $(( $(slack_count) == 5 ? 0 : 1 ))
}

test_invoke_drains_before_every_chained_exec() {
    local f="$REPO_ROOT/scripts/dispatcher-invoke.sh" n bad=0
    n=$(grep -c '^ *exec bash "\$SCRIPT_DIR/dispatcher-invoke.sh"' "$f")
    while IFS=: read -r ln _; do
        sed -n "$((ln - 1))p" "$f" | grep -q 'drain_actionable_events' || bad=1
    done < <(grep -n '^ *exec bash "\$SCRIPT_DIR/dispatcher-invoke.sh"' "$f")
    check "invoke has chained exec sites" $(( n >= 2 ? 0 : 1 ))
    check "each chained exec is preceded by drain_actionable_events" $bad
}

test_bad_state_warns_and_continues() {
    local kind
    for kind in malformed unreadable; do
        setup
        mkdir -p "$T/state/o/r"
        if [[ $kind == malformed ]]; then
            echo 'not json' > "$(STATE)"
        else
            mkdir "$(STATE)"   # a directory cannot be copied as a file
        fi
        retry run --repo o/r; rc=$?
        check "$kind state: does not abort" $(( rc ))
        check "$kind state: warns" $(grep -q 'Warning' "$T/stderr"; echo $?)
    done
    setup
    mkdir -p "$T/state/o/r"; echo '{"key":"k"}' > "$(STATE)"
    retry run --repo o/r; rc=$?
    check "object missing fields is malformed, not fatal" $(( rc ))
    setup
    retry run --repo o/r; rc=$?
    check "missing state: exit 0, no warning" $(( rc + $(grep -c Warning "$T/stderr") ))
}

test_malformed_line_keeps_pending_record() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    printf '{"key":"trunc\n' >> "$(STATE)"
    retry run --repo o/r; rc=$?
    check "pending record next to a malformed line: exit 0" $(( rc ))
    check "pending record next to a malformed line: still delivered" $(( $(slack_count) == 1 ? 0 : 1 ))
    check "pending record next to a malformed line: warns" $(grep -q 'Warning' "$T/stderr"; echo $?)
    check "pending record next to a malformed line: recorded delivered" $(( $(jq -s '[.[]|select(.delivered)]|length' "$(STATE)") == 1 ? 0 : 1 ))
}

test_unwritable_state_is_observable() {
    setup
    : > "$T/blocker"   # a file where the state directory should be
    export DISPATCHER_STATE_DIR="$T/blocker"
    retry register --repo o/r --event decision_blocker --issue 7 --since 2026-10-14T10:00:00Z --context '{"story_title":"S"}'; rc=$?
    check "unwritable state: register delivers synchronously, exit 0" $(( rc ))
    check "unwritable state: one send" $(( $(slack_count) == 1 ? 0 : 1 ))
    touch "$T/slack-fail"
    retry register --repo o/r --event decision_blocker --issue 8 --since 2026-10-14T10:00:00Z --context '{"story_title":"S"}'; rc=$?
    check "unwritable state and failed send: register fails" $(( rc == 1 ? 0 : 1 ))
    check "unwritable state and failed send: error logged" $(grep -q 'Error: cannot record or deliver' "$T/stderr"; echo $?)
    retry run --repo o/r; rc=$?
    check "unwritable state: run exits non-zero" $(( rc == 1 ? 0 : 1 ))
    check "unwritable state: run logs an error" $(grep -q 'could not be saved' "$T/stderr"; echo $?)
}

test_directory_valued_state_path_is_replaced() {
    setup
    mkdir -p "$(STATE)"   # the state path is a directory
    reg_decision 7 2026-10-14T10:00:00Z; rc=$?
    check "directory state path: register exits 0" $(( rc ))
    check "directory state path: state is now a regular file" $([[ -f "$(STATE)" ]]; echo $?)
    check "directory state path: the record is kept" $(( $(jq -s 'length' "$(STATE)") == 1 ? 0 : 1 ))
    retry run --repo o/r; rc=$?
    check "directory state path: next run delivers once" $(( rc + ($(slack_count) == 1 ? 0 : 1) ))
}

# Issue #352: the fake hpw reports the state file as unreadable while $T/unreadable exists.
make_state_unreadable() {
    : > "$T/unreadable"
}

test_unreadable_state_file_is_kept() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    reg_decision 8 2026-10-14T10:00:00Z
    cp "$(STATE)" "$T/before"
    make_state_unreadable

    retry run --repo o/r; rc=$?
    check "unreadable state, run: exits 1" $(( rc == 1 ? 0 : 1 ))
    check "unreadable state, run: Error line names the file" $(grep -q "\[NOTIFY\] Error:.*actionable-events" "$T/stderr"; echo $?)
    check "unreadable state, run: sends nothing" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "unreadable state, run: file unchanged" $(cmp -s "$T/before" "$(STATE)"; echo $?)

    retry run --repo o/r --drain; rc=$?
    check "unreadable state, drain: exits 0" $(( rc ))
    check "unreadable state, drain: Warning line" $(grep -q "\[NOTIFY\] Warning:" "$T/stderr"; echo $?)
    check "unreadable state, drain: sends nothing" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "unreadable state, drain: file unchanged" $(cmp -s "$T/before" "$(STATE)"; echo $?)

    retry register --repo o/r --event epic_closure_approval --issue 20 --context '{"epic_title":"E"}'; rc=$?
    check "unreadable state, register: delivers directly, exit 0" $(( rc + ($(slack_count) == 1 ? 0 : 1) ))
    check "unreadable state, register: file unchanged" $(cmp -s "$T/before" "$(STATE)"; echo $?)

    touch "$T/slack-fail"
    retry register --repo o/r --event epic_closure_approval --issue 21 --context '{"epic_title":"E"}'; rc=$?
    check "unreadable state, register: failed delivery exits 1" $(( rc == 1 ? 0 : 1 ))
    check "unreadable state, register: file still unchanged" $(cmp -s "$T/before" "$(STATE)"; echo $?)
    rm "$T/slack-fail"

    rm "$T/unreadable"; : > "$T/slack.log"
    retry run --repo o/r; rc=$?
    check "readable again: run exits 0" $(( rc ))
    check "readable again: both held events delivered" $(( $(slack_count) == 2 ? 0 : 1 ))
}

test_dry_run_sends_nothing() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    cp "$(STATE)" "$T/before"
    retry run --repo o/r --dry-run; rc=$?
    retry register --repo o/r --event epic_closure_approval --issue 20 --context '{}' --dry-run
    check "dry-run: exit 0" $(( rc ))
    check "dry-run: nothing sent" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "dry-run: state untouched" $(cmp -s "$T/before" "$(STATE)"; echo $?)
    check "dry-run: no comment" $([[ ! -e "$T/gh/posts.log" ]]; echo $?)
    check "dry-run: logs the would-be send" $(grep -q 'DRY RUN' "$T/stderr"; echo $?)
}

# evidence_unwritable (issue #372): <since> is "<timestamp>:<item>:<ref>"; the
# context says how the posted evidence is recognised.
EV_CTX='{"story_title":"S","story_number":"7","issue_url":"u","item":"merge-confirmation","ref":"pr5","target_number":"5","target_url":"t","minutes":20,"has_pending_text":true,"resolve_kind":"payload","resolve_text":"Merge gate: ok","gave_up_marker":"<!-- hpw:dispatcher action=evidence-gave-up item=merge-confirmation ref=pr5 -->"}'
reg_evidence() {  # reg_evidence <issue> <item> [<context>]
    retry register --repo o/r --event evidence_unwritable --issue "$1" \
        --since "2026-10-31T10:00:00Z:$2:pr5" --context "${3:-$EV_CTX}"
}

test_evidence_unwritable_on_a_closed_story_stays_unresolved_and_is_sent() {
    setup
    reg_evidence 7 merge-confirmation
    echo closed > "$T/gh/state_7"
    retry run --repo o/r; rc=$?
    check "evidence_unwritable closed story: exit 0" $(( rc ))
    check "evidence_unwritable closed story: sent" $(( $(slack_count) == 1 ? 0 : 1 ))
    retry run --repo o/r
    check "evidence_unwritable closed story: sent once, record kept" $(( $(slack_count) == 1 && $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
}

test_evidence_unwritable_resolved_when_the_evidence_is_posted() {
    setup
    reg_evidence 7 merge-confirmation
    echo '[{"user":{"login":"dispatcher-bot"},"created_at":"2026-10-31T10:30:00Z","body":"Merge gate: ok\nmore"}]' > "$T/gh/comments_5.json"
    touch "$T/slack-fail"
    retry run --repo o/r; rc=$?
    check "evidence posted: exit 0" $(( rc ))
    check "evidence posted: nothing sent" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "evidence posted: record dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_evidence_unwritable_not_resolved_by_another_account_or_the_pending_comment() {
    setup
    reg_evidence 7 merge-confirmation
    echo '[{"user":{"login":"someone"},"created_at":"2026-10-31T10:30:00Z","body":"Merge gate: ok"},
           {"user":{"login":"dispatcher-bot"},"created_at":"2026-10-31T10:31:00Z","body":"Merge gate: ok <!-- hpw:dispatcher action=evidence-pending item=merge-confirmation -->"}]' > "$T/gh/comments_5.json"
    retry run --repo o/r
    check "foreign or pending copy does not resolve: sent" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_evidence_unwritable_resolved_by_the_give_up_blocker() {
    setup
    reg_evidence 7 merge-confirmation
    echo '[{"user":{"login":"dispatcher-bot"},"created_at":"2026-10-31T10:30:00Z","body":"## Blocked Declaration\n<!-- hpw:dispatcher action=evidence-gave-up item=merge-confirmation ref=pr5 -->"}]' > "$T/gh/comments_7.json"
    retry run --repo o/r
    check "give-up blocker: nothing sent" $(( $(slack_count) == 0 ? 0 : 1 ))
    check "give-up blocker: record dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_evidence_unwritable_give_up_blocker_of_another_item_does_not_resolve() {
    setup
    reg_evidence 7 merge-confirmation
    echo '[{"user":{"login":"dispatcher-bot"},"created_at":"2026-10-31T10:30:00Z","body":"<!-- hpw:dispatcher action=evidence-gave-up item=merge-owner ref=pr5 -->"}]' > "$T/gh/comments_7.json"
    retry run --repo o/r
    check "other item's blocker: sent" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_evidence_unwritable_two_items_on_one_story_are_two_events() {
    setup
    reg_evidence 7 merge-confirmation
    reg_evidence 7 cleanup-summary
    reg_evidence 7 cleanup-summary
    check "two items, one repeat: two records" $(( $(wc -l < "$(STATE)") == 2 ? 0 : 1 ))
}

test_evidence_unwritable_failed_delivery_is_retried_and_red_after_three_cycles() {
    setup
    reg_evidence 7 merge-confirmation
    touch "$T/slack-fail"
    retry run --repo o/r; rc1=$?
    retry run --repo o/r; rc2=$?
    retry run --repo o/r; rc3=$?
    check "evidence_unwritable: cycles 1 and 2 stay green" $(( rc1 + rc2 ))
    check "evidence_unwritable: cycle 3 is red" $(( rc3 == 1 ? 0 : 1 ))
    rm "$T/slack-fail"
    retry run --repo o/r
    check "evidence_unwritable: delivered after recovery" $(( $(jq -s '[.[]|select(.delivered)]|length' "$(STATE)") == 1 ? 0 : 1 ))
}

test_evidence_unwritable_unreadable_facts_count_as_unresolved() {
    setup
    reg_evidence 7 merge-confirmation '{"story_title":"S"}'
    retry run --repo o/r
    check "context without resolve facts: still sent" $(( $(slack_count) == 1 ? 0 : 1 ))
}

test_evidence_unwritable_dry_run_registers_nothing() {
    setup
    retry register --repo o/r --event evidence_unwritable --issue 7 --since "2026-10-31T10:00:00Z:x:y" --context "$EV_CTX" --dry-run
    check "evidence_unwritable dry-run: no state" $([[ ! -e "$(STATE)" ]]; echo $?)
}

# catch_all_wait (issue #1014): resolved when the issue is closed or one read of the age list per run lists no item
# with that issue and <since>; an unreadable answer, garbage or a failed command leaves it unresolved.
reg_wait() {  # reg_wait <issue> <since>
    retry register --repo o/r --event catch_all_wait --issue "$1" --since "$2" --context '{"issue":'"$1"',"kind":"unsorted"}'
}
age_calls() { [[ -e "$T/age.calls" ]] && wc -l < "$T/age.calls" || echo 0; }
LISTED='{"operation":"catch-all-age","result":"listed","items":[{"issue":7,"kind":"unsorted","since":"2026-12-01T00:00:00Z"}]}'

test_catch_all_wait_is_resolved_when_the_item_leaves_the_list() {
    setup
    reg_wait 7 2026-12-01T00:00:00Z; reg_wait 8 2026-12-02T00:00:00Z
    echo "$LISTED" > "$T/age.json"
    retry run --repo o/r
    check "catch_all_wait: listed item stays, unlisted one is dropped" $(( $(wc -l < "$(STATE)") == 1 && $(grep -c '"issue":7' "$(STATE)") == 1 ? 0 : 1 ))
    check "catch_all_wait: delivered once" $(( $(slack_count) == 1 ? 0 : 1 ))
    check "catch_all_wait: one read for two records, without --queue" $(( $(age_calls) == 1 && $(grep -c -- --queue "$T/age.calls") == 0 ? 0 : 1 ))
    echo '{"operation":"catch-all-age","result":"none","items":[]}' > "$T/age.json"
    retry run --repo o/r
    check "catch_all_wait: result none resolves it" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_catch_all_wait_with_a_new_since_is_not_resolved_by_the_old_listing() {
    setup
    reg_wait 7 2026-12-09T00:00:00Z
    echo "$LISTED" > "$T/age.json"
    retry run --repo o/r
    check "catch_all_wait: same issue, other since: dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_catch_all_wait_is_resolved_when_the_issue_closes_without_a_read() {
    setup
    reg_wait 7 2026-12-01T00:00:00Z
    echo "$LISTED" > "$T/age.json"; echo closed > "$T/gh/state_7"
    retry run --repo o/r
    check "catch_all_wait: closed issue dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
    check "catch_all_wait: closed issue needs no read" $(( $(age_calls) == 0 ? 0 : 1 ))
}

test_catch_all_wait_stays_unresolved_on_an_unreadable_answer() {
    local answer
    for answer in '{"operation":"catch-all-age","result":"unreadable","items":[],"error":"x"}' 'not json' fail; do
        setup
        reg_wait 7 2026-12-01T00:00:00Z
        if [[ "$answer" == fail ]]; then touch "$T/age-fail"; else echo "$answer" > "$T/age.json"; fi
        retry run --repo o/r
        check "catch_all_wait: '$answer' leaves it unresolved" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    done
}

test_catch_all_wait_stays_unresolved_while_the_issue_is_unreadable() {
    setup
    reg_wait 7 2026-12-01T00:00:00Z
    echo '{"operation":"catch-all-age","result":"none","items":[],"unreadable":[7]}' > "$T/age.json"
    retry run --repo o/r
    check "catch_all_wait: unreadable issue stays queued" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    echo '{"operation":"catch-all-age","result":"none","items":[],"unreadable":[8]}' > "$T/age.json"
    retry run --repo o/r
    check "catch_all_wait: another unreadable issue does not hold it" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_no_age_read_without_a_catch_all_wait_event() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    retry run --repo o/r
    check "no catch_all_wait record: no age read" $(( $(age_calls) == 0 ? 0 : 1 ))
}

# catch_all_overdue and placement_list_missed (issue #1180): registered on issue 538 with a week as <since>; resolved in
# the catch_all_wait branch when the one age read lists none of the context's rows (by issue and since).
ROWS='[{"issue":7,"since":"2026-12-01T00:00:00Z"},{"issue":8,"since":"2026-12-02T00:00:00Z"}]'
reg_rows() {  # reg_rows <event> <week> [<rows-json>]
    retry register --repo o/r --event "$1" --issue 538 --since "$2" --context '{"week":"'"$2"'","count":2,"rows":'"${3:-$ROWS}"'}'
}
ROW8='{"operation":"catch-all-age","result":"listed","items":[{"issue":8,"kind":"unanswered","since":"2026-12-02T00:00:00Z"}]}'

test_grouped_events_stay_while_one_row_is_listed_and_drop_when_none_is() {
    local event
    for event in catch_all_overdue placement_list_missed; do
        setup
        reg_rows "$event" 2026-W51
        echo "$ROW8" > "$T/age.json"
        retry run --repo o/r
        check "$event: kept while one row is listed" $(( $(wc -l < "$(STATE)") == 1 && $(slack_count) == 1 ? 0 : 1 ))
        check "$event: key on the Feature's issue and the week" $(( $(grep -c "\"key\":\"$event:538:2026-W51\"" "$(STATE)") == 1 ? 0 : 1 ))
        retry run --repo o/r
        check "$event: delivered once" $(( $(slack_count) == 1 ? 0 : 1 ))
        echo '{"operation":"catch-all-age","result":"listed","items":[{"issue":8,"kind":"unanswered","since":"2026-12-09T00:00:00Z"}]}' > "$T/age.json"
        retry run --repo o/r
        check "$event: a new wait on a row's issue does not hold it; answered, closed and listed rows left: dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
    done
}

test_grouped_events_stay_on_an_unreadable_answer_or_row() {
    local event answer
    for event in catch_all_overdue placement_list_missed; do
        for answer in '{"operation":"catch-all-age","result":"unreadable","items":[],"error":"x"}' 'not json' fail \
                '{"operation":"catch-all-age","result":"none","items":[],"unreadable":[8]}'; do
            setup
            reg_rows "$event" 2026-W51
            if [[ "$answer" == fail ]]; then touch "$T/age-fail"; else echo "$answer" > "$T/age.json"; fi
            retry run --repo o/r
            check "$event: '$answer' leaves it queued" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
        done
    done
}

test_a_grouped_event_without_rows_stays_and_one_read_serves_every_record() {
    setup
    reg_rows catch_all_overdue 2026-W50 '[]'; reg_rows placement_list_missed 2026-W51 '"x"'
    reg_rows catch_all_overdue 2026-W51; reg_wait 9 2026-12-03T00:00:00Z
    echo '{"operation":"catch-all-age","result":"none","items":[]}' > "$T/age.json"
    retry run --repo o/r
    check "catch_all_overdue: empty or non-array rows stay, the others drop" $(( $(wc -l < "$(STATE)") == 2 && $(grep -c '2026-W51' "$(STATE)") == 1 ? 0 : 1 ))
    check "catch_all_overdue: one age read for four records" $(( $(age_calls) == 1 ? 0 : 1 ))
}

# merge_hold_reminder (issue #1226): dropped when one `merge-step hold` read per run is clear or names no hold with the
# record's issue and <since>; kept while the same hold stands, also on a closed issue, and on any unreadable read.
reg_hold() {  # reg_hold <issue> <since>
    retry register --repo o/r --event merge_hold_reminder --issue "$1" --since "$2" --context '{"issue":'"$1"',"prs":[77]}'
}
hold_json() {  # hold_json <result> [<issue> <since>]: the answer of the real block (merge_hold.read_hold)
    if [[ "$1" == held ]]; then
        printf '{"ok": true, "block": "merge-step", "operation": "hold", "result": "held", "issue": %s, "since": "%s", "holds": [{"issue": %s, "since": "%s"}], "error": null}\n' "$2" "$3" "$2" "$3"
    else
        printf '{"ok": true, "block": "merge-step", "operation": "hold", "result": "%s", "issue": null, "since": null, "holds": [], "error": null}\n' "$1"
    fi > "$T/hold.json"
}
hold_calls() { [[ -e "$T/hold.calls" ]] && wc -l < "$T/hold.calls" || echo 0; }
SINCE_A=2027-01-02T08:00:00Z

test_merge_hold_reminder_is_sent_once_while_the_same_hold_stands() {
    setup
    reg_hold 1202 "$SINCE_A"; reg_hold 1202 "$SINCE_A"
    hold_json held 1202 "$SINCE_A"
    retry run --repo o/r; retry run --repo o/r
    check "merge_hold_reminder: a repeated register keeps one record" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    check "merge_hold_reminder: same since, kept and sent once over two runs" $(( $(slack_count) == 1 ? 0 : 1 ))
    check "merge_hold_reminder: one hold read per run" $(( $(hold_calls) == 2 && $(grep -c -- '--json' "$T/hold.calls") == 2 ? 0 : 1 ))
    hold_json clear
    retry run --repo o/r
    check "merge_hold_reminder: label removed (clear), dropped" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
    check "merge_hold_reminder: the label is never written" $(( $(cat "$T/gh/posts.log" 2>/dev/null | wc -l) == 0 ? 0 : 1 ))
}

test_merge_hold_reminder_of_an_older_label_is_dropped_when_the_label_is_added_again() {
    setup
    reg_hold 1202 "$SINCE_A"; reg_hold 1202 2027-01-02T13:00:00Z
    hold_json held 1202 2027-01-02T13:00:00Z
    retry run --repo o/r
    check "merge_hold_reminder: re-added label, old record dropped, new one kept" \
        $(( $(wc -l < "$(STATE)") == 1 && $(grep -c '13:00:00Z' "$(STATE)") == 1 ? 0 : 1 ))
    hold_json held 5 "$SINCE_A"
    retry run --repo o/r
    check "merge_hold_reminder: a hold on another issue does not keep it" $(( $(wc -l < "$(STATE)") == 0 ? 0 : 1 ))
}

test_merge_hold_reminder_on_a_closed_issue_is_kept_while_the_hold_stands() {
    setup
    reg_hold 1202 "$SINCE_A"
    echo closed > "$T/gh/state_1202"; hold_json held 1202 "$SINCE_A"
    retry run --repo o/r
    check "merge_hold_reminder: closed holding issue, kept and sent" $(( $(wc -l < "$(STATE)") == 1 && $(slack_count) == 1 ? 0 : 1 ))
}

test_merge_hold_reminder_stays_on_an_unreadable_hold_read() {
    local answer
    for answer in unreadable unknown 'not json' fail; do
        setup
        reg_hold 1202 "$SINCE_A"
        case "$answer" in
            fail) touch "$T/hold-fail" ;;
            unreadable) hold_json unreadable ;;
            unknown) hold_json held 1202 unknown ;;
            *) echo "$answer" > "$T/hold.json" ;;
        esac
        retry run --repo o/r
        check "merge_hold_reminder: '$answer' leaves it queued" $(( $(wc -l < "$(STATE)") == 1 ? 0 : 1 ))
    done
}

test_no_hold_read_without_a_merge_hold_reminder_event() {
    setup
    reg_decision 7 2026-10-14T10:00:00Z
    retry run --repo o/r
    check "no merge_hold_reminder record: no hold read" $(( $(hold_calls) == 0 ? 0 : 1 ))
}

# ─── one writer at a time (issue #1220) ───────────────────────────────────────
# Two real processes of the script at once; each test waits for a signal file, never a guessed sleep.

wait_file() { local i; for (( i = 0; i < 3000; i++ )); do [[ -e "$1" ]] && return 0; sleep 0.02; done; return 1; }
# hold_lock: another process holds the actionable-events lock until $T/release exists.
hold_lock() {
    "$T/scripts/hpw" dispatcher state lock --name actionable-events --repo o/r -- \
        bash -c 'touch "$1"; while [[ ! -e "$2" ]]; do sleep 0.02; done' _ "$T/held" "$T/release" >/dev/null 2>&1 &
    HOLDER=$!
    wait_file "$T/held"
}
# wait_second_lock <pid>: the process has made the second lock call of the test (it now waits on the lock) or has ended.
wait_second_lock() { local i; for (( i = 0; i < 3000; i++ )); do
    (( $(grep -cx lock "$T/state.calls" 2>/dev/null || true) >= 2 )) || ! kill -0 "$1" 2>/dev/null && return 0; sleep 0.02; done; }
keys() { jq -sc '[.[] | {key, delivered}] | sort_by(.key)' "$(STATE)"; }

test_two_registers_at_once_keep_both_events() {
    setup
    hold_lock   # both registers wait on the lock and then run one after the other
    bash "$T/scripts/dispatcher-notify-retry.sh" register --repo o/r --event decision_blocker --issue 7 --since s7 --context '{}' 2>"$T/e1" & p1=$!
    bash "$T/scripts/dispatcher-notify-retry.sh" register --repo o/r --event decision_blocker --issue 8 --since s8 --context '{}' 2>"$T/e2" & p2=$!
    touch "$T/release"; wait "$HOLDER"
    wait "$p1"; rc1=$?; wait "$p2"; rc2=$?
    check "two registers at once: both exit 0" $(( rc1 + rc2 ))
    check "two registers at once: both events kept" $([[ "$(keys)" == '[{"key":"decision_blocker:7:s7","delivered":false},{"key":"decision_blocker:8:s8","delivered":false}]' ]]; echo $?)
}

test_register_during_a_drain_keeps_the_new_event_and_the_delivery() {
    setup
    reg_decision 7 s7
    touch "$T/slack-hold"
    bash "$T/scripts/dispatcher-notify-retry.sh" run --repo o/r --drain 2>"$T/e1" & p1=$!
    wait_file "$T/slack-started"   # the drain is delivering event 7 and holds the lock
    bash "$T/scripts/dispatcher-notify-retry.sh" register --repo o/r --event decision_blocker --issue 8 --since s8 --context '{}' 2>"$T/e2" & p2=$!
    wait_second_lock "$p2"
    touch "$T/slack-release"
    wait "$p1"; rc1=$?; wait "$p2"; rc2=$?
    check "register during drain: both exit 0" $(( rc1 + rc2 ))
    check "register during drain: delivery mark and new event kept" $([[ "$(keys)" == '[{"key":"decision_blocker:7:s7","delivered":true},{"key":"decision_blocker:8:s8","delivered":false}]' ]]; echo $?)
}

test_register_during_a_run_that_resolves_an_event_keeps_the_new_event() {
    setup
    reg_decision 7 s7
    reg_decision 9 s9
    echo closed > "$T/gh/state_7"   # event 7 is resolved and dropped by the run
    touch "$T/slack-hold"
    bash "$T/scripts/dispatcher-notify-retry.sh" run --repo o/r 2>"$T/e1" & p1=$!
    wait_file "$T/slack-started"
    bash "$T/scripts/dispatcher-notify-retry.sh" register --repo o/r --event decision_blocker --issue 8 --since s8 --context '{}' 2>"$T/e2" & p2=$!
    wait_second_lock "$p2"
    touch "$T/slack-release"
    wait "$p1"; rc1=$?; wait "$p2"; rc2=$?
    check "register during run: both exit 0" $(( rc1 + rc2 ))
    check "register during run: resolved dropped, delivery kept, new event kept" $([[ "$(keys)" == '[{"key":"decision_blocker:8:s8","delivered":false},{"key":"decision_blocker:9:s9","delivered":true}]' ]]; echo $?)
}

test_a_lock_not_taken_in_the_bound_takes_the_failed_write_path() {
    setup
    reg_decision 7 s7
    before=$(cat "$(STATE)")
    hold_lock
    export HPW_STATE_LOCK_WAIT_SECONDS=1
    reg_decision 8 s8; rc=$?
    check "locked register: delivers directly, exit 0" $(( rc == 0 && $(slack_count) == 1 ? 0 : 1 ))
    check "locked register: says so" $(grep -q 'cannot lock actionable event state' "$T/stderr"; echo $?)
    touch "$T/slack-fail"
    reg_decision 9 s9; rc=$?
    check "locked register and failed send: exit 1 with the error" $(( rc == 1 ? 0 : 1 )); grep -q 'Error: cannot record or deliver actionable event decision_blocker:9:s9' "$T/stderr"; check "locked register and failed send: error logged" $?
    rm "$T/slack-fail"; : > "$T/slack.log"
    retry run --repo o/r; rc=$?
    check "locked run: exit 1, nothing sent" $(( rc == 1 && $(slack_count) == 0 ? 0 : 1 ))
    check "locked run: [NOTIFY] Error line" $(grep -q '^\[NOTIFY\] Error: cannot lock' "$T/stderr"; echo $?)
    check "locked run: [STATE] Error line" $(grep -q '^\[STATE\] Error: cannot take the actionable-events state lock within 1 seconds' "$T/stderr"; echo $?)
    retry run --repo o/r --drain; rc=$?
    check "locked drain: exit 0, nothing sent" $(( rc == 0 && $(slack_count) == 0 ? 0 : 1 ))
    check "locked drain: warning" $(grep -q '^\[NOTIFY\] Warning: cannot lock' "$T/stderr"; echo $?)
    check "locked callers: state unchanged" $([[ "$(cat "$(STATE)")" == "$before" ]]; echo $?)
    unset HPW_STATE_LOCK_WAIT_SECONDS
    touch "$T/release"; wait "$HOLDER"
    retry run --repo o/r --dry-run; rc=$?
    check "dry run takes no lock: exit 0" $(( rc ))
}

test_fail_then_succeed_delivers_once
test_delivered_event_not_resent_when_registered_again
test_closure_events_retried
test_unblock_stops_retry_even_if_undelivered
test_unblock_by_someone_else_or_before_blocker_does_not_resolve
test_closed_issue_stops_retry
test_failure_stop_on_a_closed_issue_is_sent_once_and_kept_until_the_po_unblock
test_new_blocker_after_resolved_one_notifies_once
test_po_blocker_is_delivered_with_the_facts_of_its_declaration_comment
test_po_blocker_with_an_unreadable_comment_list_is_still_delivered
test_po_blocker_without_a_matching_declaration_gets_empty_facts
test_persistent_failure_is_red_and_comments_once
test_drain_delivers_without_counting_failures
test_invoke_drains_before_every_chained_exec
test_bad_state_warns_and_continues
test_malformed_line_keeps_pending_record
test_unwritable_state_is_observable
test_directory_valued_state_path_is_replaced
test_unreadable_state_file_is_kept
test_dry_run_sends_nothing
test_evidence_unwritable_on_a_closed_story_stays_unresolved_and_is_sent
test_evidence_unwritable_resolved_when_the_evidence_is_posted
test_evidence_unwritable_not_resolved_by_another_account_or_the_pending_comment
test_evidence_unwritable_resolved_by_the_give_up_blocker
test_evidence_unwritable_give_up_blocker_of_another_item_does_not_resolve
test_evidence_unwritable_two_items_on_one_story_are_two_events
test_evidence_unwritable_failed_delivery_is_retried_and_red_after_three_cycles
test_evidence_unwritable_unreadable_facts_count_as_unresolved
test_evidence_unwritable_dry_run_registers_nothing
test_catch_all_wait_is_resolved_when_the_item_leaves_the_list
test_catch_all_wait_with_a_new_since_is_not_resolved_by_the_old_listing
test_catch_all_wait_is_resolved_when_the_issue_closes_without_a_read
test_catch_all_wait_stays_unresolved_on_an_unreadable_answer
test_catch_all_wait_stays_unresolved_while_the_issue_is_unreadable
test_no_age_read_without_a_catch_all_wait_event
test_grouped_events_stay_while_one_row_is_listed_and_drop_when_none_is
test_grouped_events_stay_on_an_unreadable_answer_or_row
test_a_grouped_event_without_rows_stays_and_one_read_serves_every_record
test_merge_hold_reminder_is_sent_once_while_the_same_hold_stands
test_merge_hold_reminder_of_an_older_label_is_dropped_when_the_label_is_added_again
test_merge_hold_reminder_on_a_closed_issue_is_kept_while_the_hold_stands
test_merge_hold_reminder_stays_on_an_unreadable_hold_read
test_no_hold_read_without_a_merge_hold_reminder_event

echo ""
if [[ "$(uname -s)" == MINGW* || "$(uname -s)" == MSYS* ]]; then echo "SKIP: one-writer tests: fcntl.flock is POSIX only"
else for t in test_two_registers_at_once_keep_both_events test_register_during_a_drain_keeps_the_new_event_and_the_delivery \
        test_register_during_a_run_that_resolves_an_event_keeps_the_new_event test_a_lock_not_taken_in_the_bound_takes_the_failed_write_path; do "$t"; done; fi
echo "Results: $PASS passed, $FAIL failed"
[[ "$FAIL" -eq 0 ]]
