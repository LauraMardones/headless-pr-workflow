#!/usr/bin/env bash
# Holds the shell decisions of the dispatcher workflow steps so pytest reaches them.
#
# The decisions of the steps of .github/workflows/dispatcher.yml (issue #434,
# ADR-014 → Block 3, #368 → F6). Every `run:` of the workflow is one call to a
# script; this is the script for the steps that used to hold shell logic, so
# pytest reaches it. Step names, order, `if:` conditions and cache keys stay in the workflow.
#
# Usage: bash scripts/dispatcher-workflow-step.sh <step>
#
#   guard               DISPATCHER_ENABLED=true → output enabled=true, else enabled=false
#   scope               the state-writer rule: EVENT_NAME=schedule, or REF is the
#                       default branch (DEFAULT_BRANCH) → output state_writer=true
#   debounce            board-status.yml: wait DEBOUNCE_SECONDS (default 20), then output
#                       latest=false when a newer `Board status` run will write the board
#                       (issues, issue_comment, workflow_run, or a pull_request_target /
#                       pull_request_review run whose base is DEFAULT_BRANCH), else
#                       latest=true; an unreadable answer is latest=true (issue #653)
#   cache-date          TODAY=<UTC date> to $GITHUB_ENV (the restore key)
#   cache-save-date     SAVE_DAY=<UTC date> to $GITHUB_ENV (the save key)
#   app-token           start the App token broker (scripts/lib/app-token.sh, issue #666):
#                       APP_ID, APP_PRIVATE_KEY and GH_TOKEN (the first token) in, and
#                       HPW_APP_TOKEN_SOCKET to $GITHUB_ENV; fails when no token can be had
#   git-auth            gh auth setup-git, so a session's plain git push authenticates;
#                       under the broker git asks the gh shim, so the token is fresh
#   git-identity        git config --global user.name/email: the App's identity (issue #732)
#   poll                dispatcher-poll.sh (--dry-run unless STATE_WRITER=true); outputs
#                       issue_number (the poll's next_issue: the scheduler's choice,
#                       issue #474) and resumable
#   invoke              dispatcher-invoke.sh (--dry-run unless STATE_WRITER=true) with
#                       --refine $REFINE_ISSUE when it is set (issue #319), else
#                       with --repo only: work in flight, then the scheduler's
#                       new-work decision, asked again with fresh facts (issue #474)
#   status-sync         hpw dispatcher status sync (--dry-run unless STATE_WRITER=true): the
#                       board's only writer of Status (issue #478, #476); its exit code
#                       0 passes, 1, 2 and 3 fail the step
#   trigger-check       dispatcher-trigger-check.sh (--dry-run unless STATE_WRITER=true)
#   retry               dispatcher-notify-retry.sh scan-job-blockers (issue #393: registers the
#                       po_blocker events of the bookkeeping job's blockers), then run
#                       (both --dry-run unless STATE_WRITER=true); a failed scan never
#                       prevents run, and the step fails when either failed
#   api-usage           one stderr line `[API USAGE] workflow=.. event=.. job=.. calls=<n>
#                       (rest=<r> graphql=<g>) remaining=<core> resets=<UTC>` from the
#                       HPW_API_CALL_LOG file and `gh api rate_limit`; always exits 0
#                       (issue #661)
#   usage-limit-notify  the usage_limit_reached Slack notification, then mark-notified
#
# Environment: GITHUB_OUTPUT and GITHUB_ENV (files the runner provides), REPO
# (<owner/repo>, the steps pass github.repository), STATE_WRITER, REFINE_ISSUE,
# and the variables named per step above. Output goes to those files and to
# stderr; stdout stays empty.
# The App token (issue #666): git-auth, poll, invoke, trigger-check and retry
# call GitHub through the gh shim with a token from the broker the app-token
# step started (HPW_APP_TOKEN_SOCKET), renewed when it is 50 minutes old. With
# HPW_APP_TOKEN_MODE=app and no broker they fail before any call.
#
# Exit codes: the exit code of the script a step runs; 2 for invalid usage.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/app-token.sh
source "$SCRIPT_DIR/lib/app-token.sh"

die() { echo "dispatcher-workflow-step: $*" >&2; exit 2; }

require_file_var() {  # require_file_var <name>
    [[ -n "${!1:-}" ]] || die "$1 is not set (the runner provides it)"
}

require_repo() { [[ "${REPO:-}" == */* ]] || die "REPO <owner/repo> is required"; }

# state_writer_flag — "--dry-run" unless this run is the state writer (ADR-014
# → Block 3, rule 3). Prints the flag or nothing.
dry_run_unless_writer() {
    if [[ "${STATE_WRITER:-}" != "true" ]]; then
        echo "--dry-run"
    fi
}

step_guard() {
    require_file_var GITHUB_OUTPUT
    if [[ "${DISPATCHER_ENABLED:-}" != "true" ]]; then
        echo "Dispatcher disabled" >&2
        echo "enabled=false" >> "$GITHUB_OUTPUT"
    else
        echo "enabled=true" >> "$GITHUB_OUTPUT"
    fi
}

# Actions caches are scoped by ref: a cache saved on a non-default ref is
# invisible to the scheduled run on the default branch. Only default-branch runs
# (every scheduled run, and manual runs dispatched on that branch) save state.
step_scope() {
    require_file_var GITHUB_OUTPUT
    local writer=false
    if [[ "${EVENT_NAME:-}" == "schedule" ]] \
        || { [[ -n "${DEFAULT_BRANCH:-}" ]] && [[ "${REF:-}" == "refs/heads/${DEFAULT_BRANCH}" ]]; }; then
        writer=true
    fi
    echo "state_writer=$writer" >> "$GITHUB_OUTPUT"
    if [[ "$writer" != "true" ]]; then
        echo "Non-default ref ${REF:-}: poll runs with --dry-run; dispatcher state is read-only" >&2
    fi
}

# Issue #653: a burst of events starts one writing run, not one per event. The
# run asks the Actions API (GITHUB_TOKEN, actions: read) whether a newer run
# will write; only then is its writer job skipped. A newer run off the default
# branch only reports (see step_scope), so it never stands in for a writer.
# Any unreadable answer writes anyway: a wasted run costs less than a lost write.
step_debounce() {
    require_file_var GITHUB_OUTPUT
    require_repo
    [[ "${RUN_ID:-}" =~ ^[0-9]+$ ]] || die "RUN_ID is required (github.run_id)"
    local wait="${DEBOUNCE_SECONDS:-20}" created runs newer
    [[ "$wait" =~ ^[0-9]+$ ]] || die "DEBOUNCE_SECONDS must be a whole number"
    sleep "$wait"
    created=$(gh api "repos/${REPO}/actions/runs/${RUN_ID}" --jq '.created_at' 2>/dev/null) || created=""
    if [[ -z "$created" || "$created" == "null" ]]; then
        echo "debounce: own run time unreadable; this run writes" >&2
        echo "latest=true" >> "$GITHUB_OUTPUT"
        return 0
    fi
    runs=$(gh api "repos/${REPO}/actions/workflows/board-status.yml/runs?created=%3E%3D${created}&per_page=100" 2>/dev/null) || runs=""
    newer=$(jq -r --argjson me "$RUN_ID" --arg base "${DEFAULT_BRANCH:-}" '
        [.workflow_runs[]?
         | select((.id | type) == "number" and .id > $me)
         | select((.conclusion // "") | IN("cancelled", "failure", "timed_out") | not)
         | select(
             (.event | IN("issues", "issue_comment", "workflow_run"))
             or ((.event | IN("pull_request_target", "pull_request_review")) and $base != ""
                 and any(.pull_requests[]?; .base.ref == $base)))
        ] | length' <<< "$runs" 2>/dev/null) || newer=""
    if [[ ! "$newer" =~ ^[0-9]+$ ]]; then
        echo "debounce: the runs list is unreadable; this run writes" >&2
        echo "latest=true" >> "$GITHUB_OUTPUT"
    elif [[ "$newer" -gt 0 ]]; then
        echo "debounce: $newer newer writing run(s); this run's writer job is skipped" >&2
        echo "latest=false" >> "$GITHUB_OUTPUT"
    else
        echo "latest=true" >> "$GITHUB_OUTPUT"
    fi
}

step_cache_date() {
    require_file_var GITHUB_ENV
    echo "TODAY=$(date -u +%Y-%m-%d)" >> "$GITHUB_ENV"
}

step_cache_save_date() {
    require_file_var GITHUB_ENV
    echo "SAVE_DAY=$(date -u +%Y-%m-%d)" >> "$GITHUB_ENV"
}

step_app_token() {
    app_token_start
}

step_git_auth() {
    app_token_env git-auth || return 1
    gh auth setup-git
    app_token_git_helper
}

step_poll() {
    require_file_var GITHUB_OUTPUT
    require_repo
    app_token_env poll || return 1
    local args=(--repo "$REPO") flag poll_json next resumable
    flag=$(dry_run_unless_writer)
    [[ -z "$flag" ]] || args+=("$flag")
    poll_json=$(bash "$SCRIPT_DIR/dispatcher-poll.sh" "${args[@]}")
    # The poll decides what is due (issues #293, #315, #348, #409, #449) and
    # reports it; a poll that does not is a failed step.
    jq -e 'type == "object"' <<< "$poll_json" >/dev/null || die "the poll printed no JSON object"
    next=$(jq -r '.next_issue // empty' <<< "$poll_json")
    resumable=$(jq -r '.resumable | if type == "boolean" then tostring else error("resumable is missing") end' <<< "$poll_json")
    echo "issue_number=$next" >> "$GITHUB_OUTPUT"
    echo "resumable=$resumable" >> "$GITHUB_OUTPUT"
}

# The scheduled run handles work in flight first, then asks the scheduler again
# right before it starts new work, so the decision uses fresh facts (issue
# #474); the poll's choice only decides whether this step runs. The session
# count is saved to this ref's cache scope, so a run on a non-default ref is
# read-only (--dry-run) and cannot start sessions the next scheduled
# default-branch run would not see.
step_invoke() {
    require_repo
    app_token_env invoke || return 1
    local args=(--repo "$REPO") flag
    flag=$(dry_run_unless_writer)
    [[ -z "$flag" ]] || args+=("$flag")
    if [[ -n "${REFINE_ISSUE:-}" ]]; then
        bash "$SCRIPT_DIR/dispatcher-invoke.sh" "${args[@]}" --refine "$REFINE_ISSUE"
    else
        bash "$SCRIPT_DIR/dispatcher-invoke.sh" "${args[@]}"
    fi
}

# Issue #478: every enabled run writes the board status from GitHub facts,
# after the invoke step, whatever the run did. The command's JSON line goes to
# stdout and its [SYNC] lines to stderr, unchanged. Exit 0 passes; 1, 2 and 3
# fail the step (the later !cancelled() steps still run).
step_status_sync() {
    require_repo
    local args=(dispatcher status sync --repo "$REPO") flag rc=0
    flag=$(dry_run_unless_writer)
    [[ -z "$flag" ]] || args+=("$flag")
    local out
    out=$("${HPW_BIN:-$SCRIPT_DIR/hpw}" "${args[@]}") || rc=$?
    [[ -z "$out" ]] || printf '%s\n' "$out"
    # Issue #727: the writer has written and read back an `In review`; start one
    # bookkeeping run now instead of waiting for GitHub's schedule. A failed
    # start is a warning only: the board write is done and the schedule backs it up.
    if [[ -z "$flag" ]] && jq -e -s '[.[] | objects | .corrections[]? | select(.after == "In review" and .result == "written")] | length > 0' <<< "$out" >/dev/null 2>&1; then
        echo "[SYNC] a story moved to In review: starting one codex-review-bookkeeping run" >&2
        gh workflow run codex-review-bookkeeping.yml --repo "$REPO" >/dev/null 2>&1 \
            || echo "::warning::dispatcher-workflow-step: starting codex-review-bookkeeping.yml failed; the schedule still runs it" >&2
    fi
    case "$rc" in
        0) return 0 ;;
        1|2|3) return "$rc" ;;
        *) echo "dispatcher-workflow-step: status sync exited $rc" >&2; return 1 ;;
    esac
}

step_trigger_check() {
    require_repo
    app_token_env trigger-check || return 1
    local args=(--repo "$REPO") flag
    flag=$(dry_run_unless_writer)
    [[ -z "$flag" ]] || args+=("$flag")
    bash "$SCRIPT_DIR/dispatcher-trigger-check.sh" "${args[@]}"
}

step_retry() {
    require_repo
    app_token_env retry || return 1
    local args=(--repo "$REPO") flag scan_rc=0 run_rc=0
    flag=$(dry_run_unless_writer); [[ -z "$flag" ]] || args+=("$flag")
    # Issues #1013, #1014: the [CATCH-ALL AGE] block and its catch_all_wait events, every cycle; never fails the step.
    "${HPW_BIN:-$SCRIPT_DIR/hpw}" dispatcher catch-all-age --queue "${args[@]}" || true
    # Issue #393: the bookkeeping job's blockers become events first, so the run below delivers them in the same cycle.
    bash "$SCRIPT_DIR/dispatcher-notify-retry.sh" scan-job-blockers "${args[@]}" || scan_rc=$?
    bash "$SCRIPT_DIR/dispatcher-notify-retry.sh" run "${args[@]}" || run_rc=$?
    return $((run_rc ? run_rc : scan_rc))
}

# Issue #320: sent in the run in which the limit stopped a session. The marker
# is written only after a send without an error, so a failed delivery is tried
# again on the next run.
step_usage_limit_notify() {
    require_repo
    local context sent=false
    echo "[USAGE LIMIT NOTIFY] Sending usage_limit_reached Slack notification" >&2
    context=$(bash "$SCRIPT_DIR/dispatcher-usage-limit.sh" status \
        | jq -c --arg settings_url "https://github.com/${REPO}/settings/variables/actions" '. + {settings_url: $settings_url}')
    bash "$SCRIPT_DIR/slack-notify.sh" usage_limit_reached "$context" && sent=true || true
    if [[ "$sent" != "true" ]]; then
        # No marker: the notification is tried again on the next run, and the step is red.
        echo "[USAGE LIMIT NOTIFY] Error: the notification was not delivered" >&2
        return 1
    fi
    bash "$SCRIPT_DIR/dispatcher-usage-limit.sh" mark-notified
}

# Issue #661: the gateway's calls of this job (HPW_API_CALL_LOG, one `rest` or
# `graphql` line per call) and the core limit left. Never fails the job.
step_api_usage() {
    local rest=0 graphql=0 remaining=unknown resets=unknown limit
    # Issue #666: in the dispatch job the limit read is the App's, with a fresh token.
    app_token_env api-usage >/dev/null 2>&1 || true
    if [[ -n "${HPW_API_CALL_LOG:-}" && -r "$HPW_API_CALL_LOG" ]]; then
        rest=$(grep -c '^rest$' "$HPW_API_CALL_LOG" || true)
        graphql=$(grep -c '^graphql$' "$HPW_API_CALL_LOG" || true)
    fi
    if limit=$(gh api rate_limit 2>/dev/null) \
        && limit=$(jq -r '[.resources.core.remaining, (.resources.core.reset | todate)] | @tsv' <<<"$limit" 2>/dev/null) \
        && [[ "$limit" =~ ^[0-9]+$'\t'.+$ ]]; then
        remaining="${limit%%$'\t'*}"
        resets="${limit#*$'\t'}"
    fi
    echo "[API USAGE] workflow=${GITHUB_WORKFLOW:-unknown} event=${GITHUB_EVENT_NAME:-unknown} job=${GITHUB_JOB:-unknown} calls=$((rest + graphql)) (rest=$rest graphql=$graphql) remaining=$remaining resets=$resets" >&2
    return 0
}

[[ $# -eq 1 ]] || die "usage: $0 guard|scope|debounce|cache-date|cache-save-date|app-token|git-auth|git-identity|poll|invoke|status-sync|trigger-check|retry|api-usage|usage-limit-notify"
case "$1" in
    guard)              step_guard ;;
    scope)              step_scope ;;
    debounce)           step_debounce ;;
    cache-date)         step_cache_date ;;
    cache-save-date)    step_cache_save_date ;;
    app-token)          step_app_token ;;
    git-auth)           step_git_auth ;;
    git-identity)       git config --global user.name 'hpw-automation[bot]' && git config --global user.email '359569321+hpw-automation[bot]@users.noreply.github.com' ;;
    poll)               step_poll ;;
    invoke)             step_invoke ;;
    status-sync)        step_status_sync ;;
    trigger-check)      step_trigger_check ;;
    retry)              step_retry ;;
    api-usage)          step_api_usage ;;
    usage-limit-notify) step_usage_limit_notify ;;
    *)                  die "unknown step: $1" ;;
esac
