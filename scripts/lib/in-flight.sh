#!/usr/bin/env bash
# scripts/lib/in-flight.sh
#
# Finds the work in flight from GitHub facts, never from a board status (issue
# #475, ADR-010). scripts/dispatcher-poll.sh and the resume pass of
# scripts/dispatcher-invoke.sh both call it, so they cannot disagree.
#
# This file reads the facts; the rule that decides from them is
# `hpw dispatcher in-flight plan` (src/headless_pr_workflow/dispatcher/in_flight.py,
# ADR-014: a rule that decides from GitHub facts is written in Python). It reads
# no marker itself: the rule checks each marker against the account given.
#
# Source this file (the review-loop flag of a row comes from `hpw dispatcher
# admission stories`, admission.py review_path, #709), define the two readers below, set the inputs, and call:
#
#   inflight_compute        → 0 and INFLIGHT_JSON set, or 1 (a read failed)
#
# Readers (the caller defines them; each prints one JSON array, exit != 0 on a
# failed read):
#   inflight_get_all <path>   every page of a REST list ("repos/<r>/pulls?state=open"; the
#                             reader adds per_page and page)
#   inflight_get_check_runs <head>  the check-runs document of a commit (`{check_runs: [...]}`)
#   inflight_get_page <path>  the first page only (the 100 most recently updated closed PRs)
# Inputs:
#   REPO, HPW_BIN, INFLIGHT_BOT (the dispatcher's login), INFLIGHT_BK (the
#   bookkeeping job's login), INFLIGHT_PO (the PO's login), MERGE_GATE_SCRIPT
#   (scripts/merge-gate-summary; overridable for tests).
#
# For each open Story, Task or Bug the *linked PR* is the first open PR whose
# body names #<n> after a GitHub closing keyword (`hpw dispatcher in-flight
# linked`, the one linked-PR rule, issue #556). INFLIGHT_JSON is the rule's output:
#   merge        non-draft linked PR whose merge gates pass on the current head,
#                ignoring the mergeability gate (policy, checks, approval,
#                threads and head)
#   finish       no open linked PR, a merged linked PR among the closed PRs read
#   fix_round    review-loop story (one executor: label with a
#                CODEX_REVIEW_LOOP_ROUTING row) whose PR head has the
#                bookkeeping job's findings marker (`due` of the one fix-round
#                rule, in_flight.py decide_fix_round, issue #652); a tried
#                round stays here; the entry's branch (in_flight.py
#                fix_round_branch, #775) is over-max, attempted or start
#   hand_off     review-loop story, non-draft linked PR, hand-off-pending marker
#                without hand-off-done
#   review       any other story with a non-draft linked PR (not in the merge step)
#   continue     story with a draft linked PR left by a failed session (the dispatcher's
#                `Type: external` blocker lifted by the PO's /unblock) or a silent stop
#                (green `pytest` check older than CONTINUE_DRAFT_AFTER_MINUTES), no open
#                blocker, no continue-attempt marker for the head (issue #578); the entry
#                also has `reason` (failed|silent), `minutes` and its branch (continue_branch, #775)
#   in_implementation  numbers for `scheduler next --in-implementation`: a `continue`
#                entry or a fix round due (a draft PR with no session at work is in_flight)
#   in_flight    numbers for `scheduler next --in-flight`: every other story
#                with an open linked PR (a draft PR too), every one with an open
#                dependency, external, conflict or resource blocker that no
#                later PO /unblock line resolves, and every one with no PR whose
#                comments could not be read (fail closed, issue #708)
#   resume       the resume pass's rows in its order, {step, command, number, args}
#                (in_flight.py resume_rows, issue #774)
# Each step entry is {number, title, executors, pr, head} (pr and head are
# null when there is no PR; a finish entry adds merged_pr); the two number lists are plain arrays.
#
# inflight_compute decides no step itself (issue #708): it reads the facts, and
# the step, the finish and the draft/ready signal are the plan's answer.
#
# A gate script that cannot be run or read counts as not passing, so the story
# stays in the review step. A comment list that cannot be read adds no fix
# round or hand-off for that story and logs a warning; the row says so
# (comments_unreadable), and a story with no PR is then kept out of new work.

INFLIGHT_JSON=""

# inflight_linked <issues-json> <open-prs-json> <closed-prs-json> — prints the
# linked open PR and the merged linked PR of each issue as `hpw dispatcher
# in-flight linked` decides them ({"linked": {"<n>": PR|null}, "merged":
# {"<n>": number|null}}). 1 when the rule cannot be run or read.
inflight_linked() {
    local out
    # The three documents go through stdin: a native jq.exe under Git Bash cannot open the /dev/fd paths of
    # process substitution, and printf is a builtin, so a long PR list does not hit the argument limit.
    out=$(printf '%s\n%s\n%s\n' "$1" "$2" "$3" | jq -sc '{issues: .[0], open: .[1], closed: .[2]}' \
        | "$HPW_BIN" dispatcher in-flight linked --repo "$REPO" --input -) || return 1
    jq -ce 'select(.result == "read") | {linked, merged}' <<< "$out"
}

# inflight_gates_pass <pr> <head> — 0 when the one merge-gate rule (`hpw dispatcher
# merge-gates decide`, issue #650) puts the PR in the merge step: policy, checks,
# approval, threads and head pass in the gate line of scripts/merge-gate-summary,
# and mergeability is left to the merge step itself (divergence (3) of #556 →
# Decisions). 1 for a failing gate, an unreadable one, a line for another head,
# or a rule that cannot be run or read.
inflight_gates_pass() {
    local pr="$1" head="$2" out rc=0
    local script="${MERGE_GATE_SCRIPT:-}"
    [[ -n "$script" && -n "$head" ]] || return 1
    out=$("$script" --pr "$pr" --repo "$REPO" 2>/dev/null) || rc=$?
    [[ $rc -le 1 ]] || return 1
    out=$(printf '%s\n' "$out" | "$HPW_BIN" dispatcher merge-gates decide --head "$head" --input - 2>/dev/null) || return 1
    jq -e 'select(.result == "read") | .merge_step == true' <<< "$out" >/dev/null 2>&1
}

# inflight_check_runs <head> — prints the check-runs document of <head> for the plan (`{check_runs: [...]}`),
# or `null` when there is no reader. The green time is selected in Python (`in_flight.green_completed_at`,
# issue #745): the newest `pytest` run by started_at, when it succeeded. 1 when the check runs cannot be read.
inflight_check_runs() {
    # A caller without the reader never continues a silent stop (the check is then unknown).
    [[ -n "$1" ]] && declare -F inflight_get_check_runs >/dev/null || { echo null; return 0; }
    inflight_get_check_runs "$1"
}

# The one next step every `[RATE LIMIT]` line carries (issue #812): the retry is the same for every step.
GITHUB_QUOTA_NEXT="next: the first poll after the reset retries; no PO action needed"

# github_quota_report <step> <error-text> [<status-path>] [<detail>] — prints one `[RATE LIMIT]` line and
# returns 0 when a failed GitHub call was a used-up quota (issue #812); prints nothing and returns 1
# otherwise. The detection rule (the poll's and the board sync's, #660): the error text names the rate limit
# (primary or secondary), or the call answered HTTP 403 or 429 and `GET /rate_limit` (free) shows `remaining`
# 0. The reset time is read from `inflight_get_rate_limit` when the caller defines it, else `gh api
# rate_limit`; `resets unknown` when it cannot be read. <status-path> is a path whose HTTP status
# `inflight_get_status` can read (the poll has no error text); <detail> is inserted before the next step.
github_quota_report() {
    local step="$1" text="${2:-}" path="${3:-}" detail="${4:-}" doc="" remaining="" reset="" status="" hit=false
    if declare -F inflight_get_rate_limit >/dev/null; then
        doc=$(inflight_get_rate_limit 2>/dev/null) || doc=""
    elif command -v gh >/dev/null 2>&1; then
        doc=$(gh api rate_limit 2>/dev/null) || doc=""
    fi
    remaining=$(jq -r '.resources.core.remaining // empty' <<< "$doc" 2>/dev/null || true)
    if grep -qiE 'rate limit' <<< "$text"; then
        hit=true
    elif [[ "$remaining" == "0" ]]; then
        if [[ -n "$path" ]] && declare -F inflight_get_status >/dev/null; then
            status=$(inflight_get_status "$path" 2>/dev/null || true)
        elif grep -qE 'HTTP (403|429)' <<< "$text"; then
            status=403
        fi
        [[ "$status" == "403" || "$status" == "429" ]] && hit=true
    elif [[ -z "$remaining" && -n "$path" ]] && declare -F inflight_get_status >/dev/null; then
        status=$(inflight_get_status "$path" 2>/dev/null || true)
        [[ "$status" == "403" || "$status" == "429" ]] && hit=true
    fi
    $hit || return 1
    reset=$(jq -r '.resources.core.reset | todate' <<< "$doc" 2>/dev/null || true)
    echo "[RATE LIMIT] $step: GitHub API rate limit used up; resets ${reset:-unknown}${detail:+; $detail}; $GITHUB_QUOTA_NEXT" >&2
}

# github_quota_read <step> <gh args...> — runs `gh`, prints its output and its error text, and after a
# failure prints the `[RATE LIMIT]` line when the failure was the quota. Same exit code as `gh`. No retry.
github_quota_read() {
    local step="$1" err out rc=0
    shift
    err=$(mktemp) || return 1
    out=$(gh "$@" 2>"$err") || rc=$?
    [[ -s "$err" ]] && cat "$err" >&2
    [[ $rc -eq 0 ]] || github_quota_report "$step" "$(cat "$err")" || true
    rm -f "$err"
    [[ -z "$out" ]] || printf '%s\n' "$out"
    return "$rc"
}

# inflight_report_rate_limit <step> <path> — after a failed read, prints one `[RATE LIMIT]` line when the
# failure is a used-up GitHub rate limit (issue #660); nothing otherwise. Needs the caller's
# `inflight_get_rate_limit` and `inflight_get_status`; a caller without them prints nothing. A caller that
# keeps the failed read's error text in INFLIGHT_ERR_FILE adds the error-text half of the rule.
inflight_report_rate_limit() {
    local text=""
    declare -F inflight_get_rate_limit >/dev/null || return 0
    [[ -n "${INFLIGHT_ERR_FILE:-}" && -r "$INFLIGHT_ERR_FILE" ]] && text=$(cat "$INFLIGHT_ERR_FILE")
    github_quota_report "$1" "$text" "$2" || true
}

inflight_compute() {
    local prs issues closed stories row n comments_count executors review_loop
    local pr_json pr_number pr_head pr_draft merged gates story_comments pr_comments
    local tmp rows out links rc=0 check_runs unreadable
    INFLIGHT_JSON=""
    prs=$(inflight_get_all "repos/$REPO/pulls?state=open") || {
        inflight_report_rate_limit "read open pull requests" "repos/$REPO/pulls?state=open"
        echo "[IN-FLIGHT] unreadable: the open pull requests could not be read" >&2; return 1; }
    issues=$(inflight_get_all "repos/$REPO/issues?state=open") || {
        inflight_report_rate_limit "read open issues" "repos/$REPO/issues?state=open"
        echo "[IN-FLIGHT] unreadable: the open issues could not be read" >&2; return 1; }
    closed=$(inflight_get_page "repos/$REPO/pulls?state=closed&sort=updated&direction=desc&per_page=100") || {
        echo "[IN-FLIGHT] Warning: the closed pull requests could not be read; no merged PR is finished in this run" >&2
        closed='[]'; }
    # Which issues are executable stories, and their executor labels: the one rule (admission.py, #707).
    stories=$("$HPW_BIN" dispatcher admission stories <<< "$issues") \
        && jq -e '.ok == true and .result == "read"' <<< "$stories" >/dev/null 2>&1 \
        && stories=$(jq -c '.stories[]' <<< "$stories") \
        || { echo "[IN-FLIGHT] unreadable: hpw dispatcher admission stories could not decide the executable stories" >&2; return 1; }

    links=$(inflight_linked "$(jq -sc 'map(.number)' <<< "$stories")" "$prs" "$closed") || {
        echo "[IN-FLIGHT] unreadable: hpw dispatcher in-flight linked could not decide the linked PRs" >&2; return 1; }

    tmp=$(mktemp -d) || { echo "[IN-FLIGHT] unreadable: no temporary directory" >&2; return 1; }
    rows="$tmp/rows.jsonl"
    : > "$rows"
    while IFS= read -r row; do
        [[ -n "$row" ]] || continue
        n=$(jq -r '.number' <<< "$row")
        comments_count=$(jq -r '.comments' <<< "$row")
        executors=$(jq -c '.executors' <<< "$row")
        review_loop=$(jq -r '.review_loop == true' <<< "$row")  # admission.py review_path (#709)
        pr_json=$(jq -c --arg n "$n" '.linked[$n] // empty' <<< "$links")
        pr_number=$(jq -r '.number // empty' <<< "$pr_json" 2>/dev/null || true)
        pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json" 2>/dev/null || true)
        pr_draft=$(jq -r '.draft // false' <<< "$pr_json" 2>/dev/null || echo false)
        merged=null gates=false story_comments=null pr_comments=null check_runs=null unreadable=false

        if [[ -z "$pr_number" ]]; then
            merged=$(jq -c --arg n "$n" '.merged[$n]' <<< "$links") || merged=null
            # A story with comments may carry an open blocker: it is in flight until /unblock.
            if [[ "$comments_count" -gt 0 ]]; then
                story_comments=$(inflight_get_all "repos/$REPO/issues/$n/comments") || {
                    echo "[IN-FLIGHT] Warning: could not read the comments of #$n; it is kept out of new work in this run" >&2
                    story_comments=null unreadable=true; }
            fi
        else
            if $review_loop && [[ -n "$INFLIGHT_BOT" ]]; then
                if ! story_comments=$(inflight_get_all "repos/$REPO/issues/$n/comments") \
                        || ! pr_comments=$(inflight_get_all "repos/$REPO/issues/$pr_number/comments"); then
                    echo "[IN-FLIGHT] Warning: could not read the comments of #$n or PR #$pr_number; no fix round or hand-off is found for it in this run" >&2
                    story_comments=null pr_comments=null unreadable=true
                fi
            fi
            if [[ "$pr_draft" == "true" && "$story_comments" == "null" && -n "$INFLIGHT_BOT" ]]; then
                # Issue #578: a draft PR may be continued; the rule reads the story's blockers and markers.
                story_comments=$(inflight_get_all "repos/$REPO/issues/$n/comments") || {
                    echo "[IN-FLIGHT] Warning: could not read the comments of #$n; its draft PR #$pr_number is not continued in this run" >&2
                    story_comments=null unreadable=true; }
            fi
            if [[ "$pr_draft" == "true" && "$story_comments" != "null" ]]; then
                check_runs=$(inflight_check_runs "$pr_head") || check_runs=null
            fi
            if [[ "$pr_draft" != "true" ]] && inflight_gates_pass "$pr_number" "$pr_head"; then
                gates=true
            fi
        fi
        # Comment lists go through stdin, not the argument list, so a long thread fits.
        printf '%s\n%s\n' "$story_comments" "$pr_comments" | jq -sc --argjson base "$row" \
            --argjson rl "$review_loop" --argjson merged "$merged" --argjson gates "$gates" \
            --arg pr "$pr_number" --arg head "$pr_head" --argjson draft "${pr_draft:-false}" --argjson runs "$check_runs" \
            --argjson unreadable "$unreadable" '
            {number: $base.number, title: $base.title, executors: $base.executors, review_loop: $rl,
             pr: (if $pr == "" then null else {number: ($pr | tonumber), draft: $draft, head: $head} end),
             merged: ($merged != null), merged_pr: $merged, gates_pass: $gates, check_runs: $runs, story_comments: .[0], pr_comments: .[1],
             comments_unreadable: $unreadable}' >> "$rows" \
            || { echo "[IN-FLIGHT] unreadable: the facts of #$n could not be put together" >&2; rm -rf "$tmp"; return 1; }
    done <<< "$stories"

    jq -s '.' "$rows" > "$tmp/rows.json" || { rm -rf "$tmp"; return 1; }
    out=$(DECISION_BLOCKER_PO_LOGIN="$INFLIGHT_PO" "$HPW_BIN" dispatcher in-flight plan --repo "$REPO" \
        --input "$tmp/rows.json" --dispatcher "$INFLIGHT_BOT" --bookkeeping "$INFLIGHT_BK" \
        --continue-after-minutes "${CONTINUE_DRAFT_AFTER_MINUTES:-60}" --fix-round-max "${CODEX_FIX_ROUND_MAX:-}") || rc=$?
    rm -rf "$tmp"
    if [[ $rc -ne 0 ]] || ! jq -e '.result == "read"' <<< "$out" >/dev/null 2>&1; then
        echo "[IN-FLIGHT] unreadable: hpw dispatcher in-flight plan exited $rc ($(jq -r '.error // "no result"' <<< "$out" 2>/dev/null || echo "no result"))" >&2
        return 1
    fi
    INFLIGHT_JSON=$(jq -c '{merge, finish, fix_round, hand_off, review, continue, resume, in_implementation, in_flight}' <<< "$out") || return 1
}

# inflight_scheduler_lists — sets IN_IMPLEMENTATION_LIST and IN_FLIGHT_LIST (comma-separated
# issue numbers, "" for none) from INFLIGHT_JSON, for scheduler_next.
inflight_scheduler_lists() {
    IN_IMPLEMENTATION_LIST=$(jq -r '.in_implementation | map(tostring) | join(",")' <<< "$INFLIGHT_JSON")
    IN_FLIGHT_LIST=$(jq -r '.in_flight | map(tostring) | join(",")' <<< "$INFLIGHT_JSON")
}
