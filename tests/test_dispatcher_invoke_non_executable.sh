#!/usr/bin/env bash
# Checks that dispatcher-invoke.sh skips a non-executable item with a warning instead of crashing.
#
# Regression tests for issue #256: a non-executable item (Epic, Feature,
# missing or unsupported type) in "Ready to implement" must be skipped
# with a warning instead of crashing the dispatcher.
#
# Runs the real scripts/dispatcher-invoke.sh end to end (no function copies)
# with a fake `gh` and a fake `curl` on PATH. The fake `gh` serves a stateful
# project board: board mutations are recorded and reflected in later board
# fetches. The next story after a skip or a finished cycle comes from the
# scheduler (issue #474): the fake `hpw` answers `hpw dispatcher scheduler
# next` with the lines of $MOCK_DIR/scheduler ("implement <n>" or "idle"), one
# per call, then idle.
#
# Scenarios covered:
#   1. Incident reproduction, live: type:epic first, valid Story second ->
#      one warning for the Epic, executor invoked for the Story only, Epic
#      never reselected, exit 0
#   2. Same as 1 with type:feature, under --dry-run -> same skip decision,
#      no executor call, no GitHub mutation
#   3. All ready items non-executable (Epic + Feature) -> exit 0, no
#      executor call, one warning each
#   4. Missing type metadata -> warning says the type is missing
#   5. Unsupported type label -> warning says the type is unsupported
#   6. Native GitHub issue type used only as a fallback (no type: label)
#   7. Executable Story with no executor: label -> still fatal (exit 1),
#      with a readable "Add one of:" hint
#   8. Executable Story with an unrecognised executor: label -> still fatal
#   9. Usage limit stops the Story -> the run ends there; the trailing
#      non-executable item is never looked at
#  10. format_executor_hint() output shape
#
# Usage: bash tests/test_dispatcher_invoke_non_executable.sh
# Requires: bash 4+, jq

set -euo pipefail

PASS=0
FAIL=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DISPATCHER_SCRIPT="$SCRIPT_DIR/scripts/dispatcher-invoke.sh"

command -v jq >/dev/null 2>&1 || { echo "SKIP: jq not available"; exit 0; }

GLOBAL_TMP=$(mktemp -d)
trap 'rm -rf "$GLOBAL_TMP"' EXIT

# ─── Test harness ─────────────────────────────────────────────────────────────

pass() { echo "PASS: $1"; PASS=$(( PASS + 1 )); }
fail() { echo "FAIL: $1"; [[ -n "${2:-}" ]] && echo "$2" | sed 's/^/        /'; FAIL=$(( FAIL + 1 )); }

assert_contains() {
    local label="$1" haystack="$2" needle="$3"
    if grep -qF -- "$needle" <<< "$haystack"; then pass "$label"; else fail "$label" "Expected: $needle"$'\n'"$haystack"; fi
}

assert_not_contains() {
    local label="$1" haystack="$2" needle="$3"
    if ! grep -qF -- "$needle" <<< "$haystack"; then pass "$label"; else fail "$label" "Did NOT expect: $needle"$'\n'"$haystack"; fi
}

assert_eq() {
    local label="$1" actual="$2" expected="$3"
    if [[ "$actual" == "$expected" ]]; then pass "$label"; else fail "$label" "Expected: $expected"$'\n'"Actual:   $actual"; fi
}

count_matches() { grep -cF -- "$2" <<< "$1" || true; }

# ─── Fakes ────────────────────────────────────────────────────────────────────

FAKE_BIN="$GLOBAL_TMP/bin"
mkdir -p "$FAKE_BIN"

# Fake gh. State lives in $MOCK_DIR:
#   board.json   — items: [{id, number, title, body, status}], options: {name: id}
#   state.json   — {itemId: statusName} overrides written by board mutations
#   issue_N.json — REST issue payload for #N
#   pulls.json   — REST open-PR list
#   gh.log       — one line per call
cat > "$FAKE_BIN/gh" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "gh $*" >> "$MOCK_DIR/gh.log"
[[ "${1:-}" == "api" ]] || { echo "fake gh: unsupported: $*" >&2; exit 1; }
shift
endpoint="$1"; shift
query="" item_id="" option_id="" method="GET"
while [[ $# -gt 0 ]]; do
    case "$1" in
        -f) case "$2" in
                query=*)    query="${2#query=}" ;;
                itemId=*)   item_id="${2#itemId=}" ;;
                optionId=*) option_id="${2#optionId=}" ;;
            esac
            shift 2 ;;
        -X) method="$2"; shift 2 ;;
        *)  shift ;;
    esac
done

if [[ "$endpoint" == "graphql" ]]; then
    if [[ "$query" == *mutation* ]]; then
        echo "MUTATION item=$item_id option=$option_id" >> "$MOCK_DIR/gh.log"
        name=$(jq -r --arg o "$option_id" '.options | to_entries[] | select(.value == $o) | .key' "$MOCK_DIR/board.json")
        jq --arg i "$item_id" --arg n "$name" '. + {($i): $n}' "$MOCK_DIR/state.json" > "$MOCK_DIR/state.tmp"
        mv "$MOCK_DIR/state.tmp" "$MOCK_DIR/state.json"
        echo '{}'
        exit 0
    fi
    jq --slurpfile st "$MOCK_DIR/state.json" '
        . as $b |
        {data:{repository:{projectsV2:{nodes:[{
            id: "PROJ",
            fields: {nodes: [{id: "STATUS_FIELD", name: "Status",
                              options: [$b.options | to_entries[] | {id: .value, name: .key}]}]},
            items: {
                pageInfo: {hasNextPage: false, endCursor: null},
                nodes: [$b.items[] | {
                    id: .id,
                    updatedAt: "2026-09-27T00:00:00Z",
                    content: {number: .number, title: .title, body: (.body // ""),
                              updatedAt: "2026-09-27T00:00:00Z"},
                    fieldValues: {nodes: [{name: ($st[0][.id] // .status),
                                           field: {name: "Status"}}]}
                }]
            }
        }]}}}}' "$MOCK_DIR/board.json"
    exit 0
fi

path="${endpoint%%\?*}"
case "$path" in
    repos/*/issues/*/comments)
        if [[ "$method" == "POST" ]]; then
            echo "POST $path" >> "$MOCK_DIR/gh.log"
            echo '{}'
        else
            echo '[]'
        fi ;;
    repos/*/issues/*)
        n="${path##*/}"
        [[ -f "$MOCK_DIR/issue_$n.json" ]] || { echo "fake gh: no issue $n" >&2; exit 1; }
        cat "$MOCK_DIR/issue_$n.json" ;;
    repos/*/pulls)
        cat "$MOCK_DIR/pulls.json" ;;
    *)
        echo '[]' ;;
esac
EOF
chmod +x "$FAKE_BIN/gh"

# Fake curl: never touches the network. Logs the URL and returns a
# single-turn "task complete" response from the OpenAI API (Codex tier).
cat > "$FAKE_BIN/curl" << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
outfile="" url=""
args=("$@")
i=0
while [[ $i -lt ${#args[@]} ]]; do
    case "${args[$i]}" in
        -o) i=$((i+1)); outfile="${args[$i]}" ;;
        http*://*) url="${args[$i]}" ;;
    esac
    i=$((i+1))
done
echo "url=$url" >> "$MOCK_DIR/curl.log"
printf '%s' '{"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"done"}}]}' > "$outfile"
echo -n "200"
EOF
chmod +x "$FAKE_BIN/curl"

# Fake Claude Code (issue #314): logs the model and reports a successful session.
cat > "$FAKE_BIN/claude" << 'EOF'
#!/usr/bin/env bash
cat > /dev/null
model=""
while [[ $# -gt 0 ]]; do
    [[ "$1" == "--model" ]] && model="$2"
    shift
done
echo "model=$model" >> "$MOCK_DIR/claude.log"
echo '{"type":"system","subtype":"init","apiKeySource":"none"}'
echo '{"type":"result","subtype":"success","is_error":false,"num_turns":1,"duration_ms":1000,"result":"done","usage":{"input_tokens":1,"output_tokens":1}}'
EOF
chmod +x "$FAKE_BIN/claude"

# Allowance check stub (issue #317): always "start", so this test exercises
# selection only. The check itself is covered by tests/test_dispatcher_allowance*.py.
cat > "$FAKE_BIN/allowance-start.sh" << 'EOF'
#!/usr/bin/env bash
echo '{"decision":"start","source":"probe","reason":""}'
EOF
chmod +x "$FAKE_BIN/allowance-start.sh"

# Fake hpw on HPW_BIN (issue #432): `hpw dispatcher write comment|board-status`
# reaches the fake gh with the calls the script made itself before the verified
# write existed, so the gh.log lines (POST, MUTATION) stay what they were.
cat > "$FAKE_BIN/hpw" << EOF
#!/usr/bin/env bash
if [[ "\${1:-} \${2:-}" == "dispatcher state" ]]; then  # Block 3 (issue #434): the real block, local files only
    shift; PYTHONPATH="$SCRIPT_DIR/src" exec "\$(command -v python3 || command -v python)" -m headless_pr_workflow.dispatcher "\$@"
fi
if [[ "\${1:-} \${2:-}" == "dispatcher in-flight" || "\${1:-} \${2:-}" == "dispatcher admission" \
      || "\${1:-} \${2:-} \${3:-}" == "dispatcher session-blocker outcome" \
      || "\${1:-} \${2:-} \${3:-}" == "dispatcher marker po-login" \
      || "\${1:-} \${2:-}" == "dispatcher usage-gate" || "\${1:-} \${2:-}" == "dispatcher session-slot" ]]; then  # issues #475, #709, #710, #682: the real rule, on the facts the script read
    shift; PYTHONPATH="$SCRIPT_DIR/src" exec "\$(command -v python3 || command -v python)" -m headless_pr_workflow.dispatcher "\$@"
fi
EOF
cat >> "$FAKE_BIN/hpw" << 'EOF'
if [[ "${1:-} ${2:-}" == "dispatcher failure-stop" ]]; then  # issue #503: no failure recorded, no stop
    if [[ "${3:-}" == record ]]; then
        echo '{"ok":true,"block":"failure-stop","operation":"record","result":"recorded","threshold":1000,"count":1,"window_hours":24,"sessions":[],"marker":"","reached":false,"message":"[FAILURE STOP] recorded"}'
    else
        echo '{"ok":true,"block":"failure-stop","operation":"check","result":"clear","threshold":1000,"count":0,"window_hours":24,"sessions":[],"action":"continue","message":"[FAILURE STOP] clear"}'
    fi
    exit 0
fi
if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher trial record" ]]; then  # issue #811: the start is recorded
    echo '{"ok":true,"block":"trial","operation":"record","result":"written","trial":"t","seq":1,"eligible":true}'
    exit 0
fi
if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher scheduler next" ]]; then  # issue #474
    n=$(( $(cat "$MOCK_DIR/scheduler.count" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "$MOCK_DIR/scheduler.count"
    line=$(sed -n "${n}p" "$MOCK_DIR/scheduler" 2>/dev/null || true)
    read -r kind num <<< "${line:-idle}"
    if [[ "$kind" == idle ]]; then
        echo "[SCHEDULER] idle" >&2
        echo '{"ok":true,"block":"scheduler","operation":"next","result":"idle","action":null,"skipped":[]}'
        exit 1
    fi
    echo "[SCHEDULER] $kind #$num step=5 reason=ready" >&2
    echo "{\"ok\":true,\"block\":\"scheduler\",\"operation\":\"next\",\"result\":\"$kind\",\"action\":{\"kind\":\"$kind\",\"issue\":$num},\"skipped\":[]}"
    exit 0
fi
[[ "${1:-} ${2:-}" != "dispatcher board" ]] || exit 0  # the start check (#779): the fake `gh` board exists
[[ "${1:-} ${2:-}" == "dispatcher write" ]] || { echo "fake hpw: unsupported: $*" >&2; exit 2; }
op="$3"; shift 3
repo="" number="" file="" status="" dry=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo) repo="$2"; shift 2 ;;
        --number|--issue) number="$2"; shift 2 ;;
        --body-file) file="$2"; shift 2 ;;
        --status) status="$2"; shift 2 ;;
        --dry-run) dry=true; shift ;;
        *) shift ;;
    esac
done
fail() { echo "{\"ok\": false, \"block\": \"write\", \"operation\": \"$op\", \"result\": \"failed\", \"error\": \"$1\"}"; exit 1; }
if $dry; then
    echo "{\"ok\": true, \"block\": \"write\", \"operation\": \"$op\", \"result\": \"dry-run\", \"error\": null}"; exit 0
fi
case "$op" in
    comment)
        gh api "repos/$repo/issues/$number/comments" -X POST -f body="$(cat "$file")" >/dev/null || fail "write comment" ;;
    board-status)
        item=$(jq -r --argjson n "$number" '.items[] | select(.number == $n) | .id' "$MOCK_DIR/board.json")
        option=$(jq -r --arg s "$status" '.options[$s] // empty' "$MOCK_DIR/board.json")
        [[ -n "$item" && -n "$option" ]] || fail "resolve status"
        gh api graphql -f query='mutation' -f itemId="$item" -f optionId="$option" >/dev/null || fail "write status" ;;
    *) echo "fake hpw: unsupported: $op" >&2; exit 2 ;;
esac
echo "{\"ok\": true, \"block\": \"write\", \"operation\": \"$op\", \"result\": \"written\", \"created_at\": \"2026-10-13T10:00:00Z\", \"error\": null}"
EOF
chmod +x "$FAKE_BIN/hpw"

# ─── Fixture helpers ──────────────────────────────────────────────────────────

# new_env — fresh mock dir; echoes its path
new_env() {
    local d
    d=$(mktemp -d "$GLOBAL_TMP/env.XXXXXX")
    echo '{}' > "$d/state.json"
    echo '[]' > "$d/pulls.json"
    : > "$d/gh.log"
    : > "$d/curl.log"
    : > "$d/claude.log"
    : > "$d/github_output"
    mkdir -p "$d/usage"
    jq -n '{items: [], options: {
        "Ready to implement": "OPT_READY", "In implementation": "OPT_IMPL",
        "In review": "OPT_REVIEW", "Mergeable": "OPT_MERGE", "Done": "OPT_DONE"}}' \
        > "$d/board.json"
    echo "$d"
}

# add_item <dir> <number> <status> <native-type-or-empty> <label>...
add_item() {
    local d="$1" n="$2" status="$3" native="$4"; shift 4
    local labels_json
    labels_json=$(printf '%s\n' "$@" | jq -R 'select(length > 0) | {name: .}' | jq -s '.')
    jq --argjson n "$n" --arg s "$status" \
        '.items += [{id: ("ITEM_\($n)"), number: $n, title: "Item \($n)", body: "", status: $s}]' \
        "$d/board.json" > "$d/board.tmp" && mv "$d/board.tmp" "$d/board.json"
    jq -n --argjson n "$n" --argjson labels "$labels_json" --arg native "$native" \
        '{number: $n, title: "Item \($n)", body: "", labels: $labels}
         + (if $native == "" then {} else {type: {name: $native}} end)' \
        > "$d/issue_$n.json"
}

# schedule <dir> <decision>... — the scheduler's decisions, one per call ("implement <n>", "idle")
schedule() {
    local d="$1"; shift
    printf '%s\n' "$@" > "$d/scheduler"
}

# link_pr <dir> <pr-number> <issue-number>
link_pr() {
    jq --argjson p "$2" --argjson n "$3" \
        '. += [{number: $p, body: "Closes #\($n)", updated_at: "2026-09-27T00:00:00Z", head: {ref: "x"}}]' \
        "$1/pulls.json" > "$1/pulls.tmp" && mv "$1/pulls.tmp" "$1/pulls.json"
}

# run_dispatcher <dir> <args...> — sets RUN_RC, RUN_OUT (stdout), RUN_ERR (stderr)
run_dispatcher() {
    local d="$1"; shift
    RUN_RC=0
    env -i HOME="$HOME" PATH="$FAKE_BIN:/usr/bin:/bin" \
        MOCK_DIR="$d" GH_TOKEN="fake-token" GITHUB_OUTPUT="$d/github_output" \
        CLAUDE_CODE_OAUTH_TOKEN="fake-subscription-token" CLAUDE_BIN="$FAKE_BIN/claude" \
        OPENAI_API_KEY_CODEX="fake-openai" \
        USAGE_LIMIT_STATE_DIR="$d/usage" ALLOWANCE_SCRIPT="$FAKE_BIN/allowance-start.sh" \
        HPW_BIN="$FAKE_BIN/hpw" \
        USAGE_LIMIT_SESSIONS_PER_DAY="${USAGE_LIMIT:-1000}" FAILED_SESSIONS_STOP_THRESHOLD=1000 \
        WIP_LIMIT_IMPLEMENTATION=2 READY_BUFFER_MIN=3 READY_BUFFER_MAX=5 \
        AGENT_MAX_TURNS=61 AGENT_MAX_WALLCLOCK_SECONDS=600 \
        timeout 120 bash "$DISPATCHER_SCRIPT" --repo "o/r" "$@" \
        > "$d/stdout" 2> "$d/stderr" || RUN_RC=$?
    RUN_OUT=$(cat "$d/stdout")
    RUN_ERR=$(cat "$d/stderr")
}

READY="Ready to implement"

# ─── 1. Incident: Epic first, Story second (live) ─────────────────────────────

echo ""
echo "1. Epic first, valid Story second (live run)"
E=$(new_env)
add_item "$E" 160 "$READY" "" type:epic
add_item "$E" 161 "$READY" "" type:story executor:claude-code-sonnet
link_pr "$E" 900 161
schedule "$E" "implement 161" idle
run_dispatcher "$E" --issue 160

assert_eq "exit 0" "$RUN_RC" "0"
assert_eq "exactly one warning for #160" "$(count_matches "$RUN_ERR" "Warning: #160 is not an executable")" "1"
assert_contains "warning names the detected type" "$RUN_ERR" \
    "Warning: #160 is not an executable Story, Task, or Bug (detected type: type:epic); skipping it for this run and continuing selection."
assert_not_contains "no executor-label error for the Epic" "$RUN_ERR" "No executor: label found on #160"
assert_contains "Story #161 went through /implement" "$RUN_OUT" "E1: /implement #161"
assert_contains "Story #161 was handed to the Codex review loop" "$RUN_OUT" "handed to the Codex review loop"
assert_not_contains "no /implement for the Epic" "$RUN_OUT" "E1: /implement #160"
assert_contains "Claude Code was started" "$(cat "$E/claude.log")" "model=sonnet"
assert_not_contains "Epic board item never mutated" "$(cat "$E/gh.log")" "MUTATION item=ITEM_160"
assert_contains "loop exited cleanly after the Story" "$RUN_OUT" "No new work: the scheduler result is \"idle\"."

# ─── 2. Feature first, Story second (--dry-run) ───────────────────────────────

echo ""
echo "2. Feature first, valid Story second (--dry-run)"
E=$(new_env)
add_item "$E" 231 "$READY" "" type:feature
add_item "$E" 232 "$READY" "" type:task executor:claude-code-sonnet
link_pr "$E" 901 232
schedule "$E" "implement 232" idle
run_dispatcher "$E" --issue 231 --dry-run

assert_eq "exit 0" "$RUN_RC" "0"
assert_contains "warning names type:feature" "$RUN_ERR" "Warning: #231 is not an executable Story, Task, or Bug (detected type: type:feature)"
assert_eq "exactly one warning for #231" "$(count_matches "$RUN_ERR" "Warning: #231")" "1"
assert_contains "dry-run reports the Story's executor invocation" "$RUN_OUT" "[DRY RUN] Would start Claude Code (sonnet) on the subscription for /implement 232"
assert_not_contains "dry-run: no invocation for the Feature" "$RUN_OUT" "/implement 231"
assert_eq "dry-run: no executor API call" "$(cat "$E/curl.log")" ""
assert_eq "dry-run: Claude Code not started" "$(cat "$E/claude.log")" ""
assert_not_contains "dry-run: no board mutation" "$(cat "$E/gh.log")" "MUTATION"
assert_not_contains "dry-run: no comment posted" "$(cat "$E/gh.log")" "POST "
assert_not_contains "dry-run: loop does not reselect #231" "$RUN_OUT" "--issue 231"

# ─── 3. All ready items non-executable ────────────────────────────────────────

echo ""
echo "3. Every ready item is non-executable"
E=$(new_env)
add_item "$E" 10 "$READY" "" type:epic
add_item "$E" 11 "$READY" "" type:feature
schedule "$E" "implement 11" idle
run_dispatcher "$E" --issue 10

assert_eq "exit 0" "$RUN_RC" "0"
assert_eq "one warning for #10" "$(count_matches "$RUN_ERR" "Warning: #10 ")" "1"
assert_eq "one warning for #11" "$(count_matches "$RUN_ERR" "Warning: #11 ")" "1"
assert_contains "clean exit message" "$RUN_OUT" "No new work: the scheduler result is \"idle\"."
assert_eq "no executor API call" "$(cat "$E/curl.log")" ""
assert_not_contains "no board mutation" "$(cat "$E/gh.log")" "MUTATION"

# ─── 3b. The scheduler chooses the skipped item again ─────────────────────────

echo ""
echo "3b. The scheduler chooses the skipped item again"
E=$(new_env)
add_item "$E" 12 "$READY" "" type:epic
schedule "$E" "implement 12" "implement 12"
run_dispatcher "$E" --issue 12

assert_eq "exit 0" "$RUN_RC" "0"
assert_eq "one warning for #12" "$(count_matches "$RUN_ERR" "Warning: #12 ")" "1"
assert_contains "the run does not loop" "$RUN_OUT" "Scheduler: implement #12, which this run already started or skipped; no new work."

# ─── 4. Missing type ──────────────────────────────────────────────────────────

echo ""
echo "4. Missing type metadata"
E=$(new_env)
add_item "$E" 20 "$READY" "" executor:claude-code-sonnet
run_dispatcher "$E" --issue 20

assert_eq "exit 0" "$RUN_RC" "0"
assert_contains "warning states the type is missing" "$RUN_ERR" \
    "Warning: #20 is not an executable Story, Task, or Bug (type missing: no type: label or native issue type)"
assert_eq "no executor API call (executor: label does not imply executable)" "$(cat "$E/curl.log")" ""

# ─── 5. Unsupported type label ────────────────────────────────────────────────

echo ""
echo "5. Unsupported type label"
E=$(new_env)
add_item "$E" 30 "$READY" "" type:spike executor:claude-code-sonnet
add_item "$E" 31 "$READY" "" type:story type:epic executor:claude-code-sonnet
schedule "$E" "implement 31" idle
run_dispatcher "$E" --issue 30

assert_eq "exit 0" "$RUN_RC" "0"
assert_contains "warning states the type is unsupported" "$RUN_ERR" "Warning: #30 is not an executable Story, Task, or Bug (unsupported type: type:spike)"
assert_contains "conflicting type labels are unsupported" "$RUN_ERR" "Warning: #31 is not an executable Story, Task, or Bug (unsupported type: conflicting type labels type:story type:epic)"
assert_eq "no executor API call" "$(cat "$E/curl.log")" ""

# ─── 6. Native issue type fallback ────────────────────────────────────────────

echo ""
echo "6. Native GitHub issue type as fallback"
E=$(new_env)
add_item "$E" 40 "$READY" "Feature" executor:claude-code-sonnet
add_item "$E" 41 "$READY" "Bug" executor:claude-code-sonnet
link_pr "$E" 902 41
schedule "$E" "implement 41" idle
run_dispatcher "$E" --issue 40 --dry-run

assert_eq "exit 0" "$RUN_RC" "0"
assert_contains "native Feature is skipped" "$RUN_ERR" "Warning: #40 is not an executable Story, Task, or Bug (unsupported type: native issue type 'Feature')"
assert_contains "native Bug is executable" "$RUN_OUT" "Issue type: native issue type 'Bug' (executable)"
assert_contains "native Bug reaches executor (dry-run)" "$RUN_OUT" "for /implement 41"

# ─── 7. Executable Story without executor: label stays fatal ──────────────────

echo ""
echo "7. Executable Story with no executor: label"
E=$(new_env)
add_item "$E" 50 "$READY" "" type:story
run_dispatcher "$E" --issue 50

assert_eq "exit 1" "$RUN_RC" "1"
assert_contains "configuration error reported" "$RUN_ERR" "Error: No executor: label found on #50."
assert_contains "readable hint" "$RUN_ERR" \
    "       Add one of: executor:claude-code-haiku, executor:claude-code-opus, executor:claude-code-sonnet, executor:codex"
assert_not_contains "no skip warning for an executable Story" "$RUN_ERR" "is not an executable"

# ─── 8. Executable Story with unrecognised executor: label stays fatal ────────

echo ""
echo "8. Executable Story with an unrecognised executor: label"
E=$(new_env)
add_item "$E" 60 "$READY" "" type:bug executor:mystery
run_dispatcher "$E" --issue 60

assert_eq "exit 1" "$RUN_RC" "1"
assert_contains "unrecognised executor error" "$RUN_ERR" "Error: Unrecognised executor label 'executor:mystery' on #60."

# ─── 9. Usage limit stop followed by a non-executable item ────────────────────

echo ""
echo "9. Story stopped by the usage limit, then a non-executable item"
E=$(new_env)
add_item "$E" 70 "$READY" "" type:story executor:claude-code-sonnet
add_item "$E" 71 "$READY" "" type:epic
# Pre-seed today's count at the limit so the check refuses.
echo "$(date -u +%Y-%m-%d):1" > "$E/usage/sessions"
USAGE_LIMIT=1 run_dispatcher "$E" --issue 70

assert_eq "exit 0" "$RUN_RC" "0"
assert_contains "Story was stopped by the limit" "$RUN_OUT" "[USAGE LIMIT SKIP] #70"
assert_not_contains "run does not go on to the Epic" "$RUN_ERR" "Warning: #71 is not an executable"
assert_contains "notification is due" "$(cat "$E/github_output")" "usage_limit_reached=true"
assert_eq "no executor API call" "$(cat "$E/curl.log")" ""

# ─── 10. format_executor_hint() ───────────────────────────────────────────────

echo ""
echo "10. format_executor_hint()"
HINT=$(bash -c "
    $(sed -n '/^declare -A EXECUTOR_ROUTING=(/,/^)/p' "$DISPATCHER_SCRIPT")
    $(sed -n '/^format_executor_hint() {/,/^}/p' "$DISPATCHER_SCRIPT")
    format_executor_hint
")
assert_eq "hint is comma-separated executor:<name> list" "$HINT" \
    "executor:claude-code-haiku, executor:claude-code-opus, executor:claude-code-sonnet, executor:codex"

# ─── Summary ──────────────────────────────────────────────────────────────────

echo ""
echo "Results: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
