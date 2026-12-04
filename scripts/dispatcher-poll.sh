#!/usr/bin/env bash
# scripts/dispatcher-poll.sh
#
# Finds the work in flight from pull request facts and asks the scheduler
# (`hpw dispatcher scheduler next`, issue #473) for the next new-work action,
# then outputs one JSON object the workflow decides from. No work, new or in
# flight, comes from a board status: the poll reads no board column (issues
# #474 and #475, ADR-010). Moving a card starts nothing.
# Contract: issue #170 (initial implementation), issue #180 (Red flow health
#           notification), issue #474 (new work from the scheduler; the
#           ready-for-refinement notification of issue #182 is retired),
#           issue #475 (work in flight from pull request facts)
#
# Usage:
#   GH_TOKEN=<token> bash scripts/dispatcher-poll.sh --repo <owner/repo> [--dry-run]
#
# Environment (optional):
#   SLACK_WEBHOOK_URL  Required by slack-notify.sh for the Red flow health notification.
#   BOARD_URL          GitHub Projects board URL included in Red flow health notifications.
#                      Falls back to "" if unset; slack-notify.sh renders "(no URL)" gracefully.
#   WIP_LIMIT_IMPLEMENTATION, READY_BUFFER_MIN, READY_BUFFER_MAX
#                      The limits the scheduler and flow-review.sh read (issue #358).
#   HPW_BIN            The `hpw` command (default scripts/hpw); overridable for tests.
#
# Side effects:
#   For Red flow health: calls scripts/slack-notify.sh red_flow_health once when
#   the board turns Red (issue #596). The saved state `red-flow-notified`
#   (`hpw dispatcher state`, DISPATCHER_STATE_DIR) is written as "sent" only after
#   slack-notify.sh exits 0 and as "clear" by the first poll that reads a
#   flow_health other than Red; an empty flow_health changes nothing. A missing,
#   malformed or unreadable state counts as "not sent" and a failed state write
#   only logs a warning: neither stops the poll or changes its exit code.
#   Under --dry-run nothing is sent and no state is written; the
#   "[DRY RUN] Would notify" line appears only when the message is due.
#   The scheduler's `[SCHEDULER] ...` lines (the action, idle, unreadable and
#   each skipped entry, such as no-merged-spec) go to stderr unchanged, so they
#   reach the run log. No comment is posted.
#   Side-effect log lines appear only on stderr; stdout JSON output is unaffected.
#
# Requirements: bash 4+, curl, jq (and gh for scripts/merge-gate-summary)
#
# Output (stdout):
#   JSON object:
#     {
#       "in_merge":                 [{"number": N, "title": "..."}, ...],
#       "in_implementation":        [{"number": N, "title": "..."}, ...],
#       "review_due":               [{"number": N, "title": "..."}, ...],
#       "conflict_due":             [{"number": N, "title": "..."}, ...],
#       "owner_missing_due":        [{"number": N, "title": "..."}, ...],
#       "evidence_pending":         true | false,
#       "next_issue":               N | null,
#       "next_action":              {kind, issue, type, epic, step, reason} | null,
#       "scheduler_result":         "refine" | "implement" | "idle" | "unreadable",
#       "resumable":                true | false
#     }
#   Every key is always present; each list is [] when no items match.
#   next_issue is the issue of the scheduler's action (a refine or implement
#   decision), or null; next_action is that action object, or null;
#   scheduler_result is the scheduler's result (issue #474). An output the
#   poll cannot read counts as unreadable. Neither idle nor unreadable changes
#   the poll's exit code.
#   evidence_pending is true when a story is labelled evidence:pending (issue
#   #348) or the label cannot be read: a failed read counts as pending.
#   in_merge (issue #475) lists the stories in the merge step (an open,
#   non-draft linked PR whose merge gates pass on its current head, ignoring
#   mergeability) and the stories to finish (no open linked PR, a merged linked
#   PR); in_implementation lists the fix rounds due and the pending hand-offs
#   of review-loop stories. Both come from scripts/lib/in-flight.sh.
#   resumable is true when any of in_merge, in_implementation, review_due,
#   conflict_due or owner_missing_due is not empty, or evidence_pending is true;
#   the workflow runs the invoke step for it (issue #293).
#   review_due (issue #315) lists the stories with an open, non-draft linked
#   PR outside the merge step that dispatcher-invoke.sh reviews with a /review
#   session: one executor: label with a REVIEW_EXECUTOR_ROUTING row
#   (scripts/lib/review-routing.sh).
#   conflict_due (issue #409, issue #449) lists the review-loop stories
#   (one executor: label with a CODEX_REVIEW_LOOP_ROUTING row) with such a PR
#   that are owed a conflict round by the rule of scripts/lib/conflict-round.sh;
#   dispatcher-invoke.sh starts the round.
#   owner_missing_due (issue #449) lists those review-loop stories
#   whose clean PR head has no merge-owner evidence and no missing-merge-owner
#   blocker yet, by the same rule; dispatcher-invoke.sh posts that blocker.
#
# Prototype divergences from expected behaviour:
#   D1  Pagination: every REST list is read page by page (100 per page) until
#       a short page; an unreadable page stops the poll with exit 1.
#   D2  The stories are the open issues with a type:story, type:task or
#       type:bug label (or that native issue type); the board is not read.
#   D3  The linked PR is the first open PR whose body says Closes, Fixes or
#       Resolves #<n> (a Draft PR counts, a closed one does not).
#   D4  No executor invocation or GitHub state mutation occurs in any run.
#       The --dry-run flag adds a header line to stderr and suppresses the
#       Slack notification.
#   D5  The work in flight costs one read of the open PRs and the open
#       issues, one of the closed PRs, one merge-gate evaluation per open
#       non-draft linked PR, and the comments of a review-loop story and its
#       PR, or of a story with comments and no PR (its blockers).
#   D6  The scheduler reads its own facts (`hpw dispatcher facts read`), so a
#       poll makes a second set of GitHub reads; it needs no model.
#   D7  flow-review.sh reads the board independently for the flow health
#       signal only; it chooses no session.

set -euo pipefail

# ─── Argument parsing ─────────────────────────────────────────────────────────

REPO=""
DRY_RUN=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo)
            [[ $# -ge 2 ]] || { echo "Error: --repo requires a value." >&2; exit 1; }
            REPO="$2"; shift 2
            ;;
        --dry-run)
            DRY_RUN=true; shift
            ;;
        *)
            echo "Error: Unknown flag: $1" >&2; exit 1
            ;;
    esac
done

[[ -n "$REPO" ]] || { echo "Error: --repo <owner/repo> is required." >&2; exit 1; }
[[ "$REPO" == *"/"* ]] || { echo "Error: --repo must be in owner/repo format." >&2; exit 1; }

# ─── Auth ─────────────────────────────────────────────────────────────────────

TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
[[ -n "$TOKEN" ]] || {
    echo "Error: GitHub token not found. Set GH_TOKEN or GITHUB_TOKEN in the environment." >&2
    exit 1
}

# ─── Dependencies ─────────────────────────────────────────────────────────────

for cmd in curl jq; do
    command -v "$cmd" >/dev/null 2>&1 || {
        echo "Error: '$cmd' is required but not found in PATH." >&2
        exit 1
    }
done

# ─── Variables ────────────────────────────────────────────────────────────────

REST="https://api.github.com"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
HPW_BIN="${HPW_BIN:-$SCRIPT_DIR/hpw}"  # `hpw dispatcher ...` (ADR-014); overridable for tests
# The review-path tables, shared with dispatcher-invoke.sh (issue #315).
# shellcheck source=scripts/lib/review-routing.sh
source "$SCRIPT_DIR/lib/review-routing.sh"
# The conflict-round rule, shared with dispatcher-invoke.sh (issue #449).
# shellcheck source=scripts/lib/conflict-round.sh
source "$SCRIPT_DIR/lib/conflict-round.sh"
# The scheduler call, shared with dispatcher-invoke.sh (issue #474).
# shellcheck source=scripts/lib/scheduler.sh
source "$SCRIPT_DIR/lib/scheduler.sh"
# The work in flight from pull request facts, shared with dispatcher-invoke.sh (issue #475).
# shellcheck source=scripts/lib/in-flight.sh
source "$SCRIPT_DIR/lib/in-flight.sh"

# ─── REST helpers ─────────────────────────────────────────────────────────────

# rest_get_all <path> — every page of a REST list as one JSON array; fails
# when a page cannot be read. <path> may carry a query string.
rest_get_all() {
    local path="$1" page=1 chunk all='[]' sep='?'
    [[ "$path" == *"?"* ]] && sep='&'
    while :; do
        chunk=$(curl -sf \
            -H "Authorization: Bearer $TOKEN" \
            -H "Accept: application/vnd.github+json" \
            "$REST/$path${sep}per_page=100&page=$page") || return 1
        all=$(printf '%s\n%s\n' "$all" "$chunk" | jq -cs 'add') || return 1
        [[ "$(jq 'length' <<< "$chunk")" -ge 100 ]] || break
        page=$(( page + 1 ))
    done
    echo "$all"
}

# The readers scripts/lib/in-flight.sh calls.
inflight_get_all() { rest_get_all "$1"; }
inflight_get_page() {
    curl -sf \
        -H "Authorization: Bearer $TOKEN" \
        -H "Accept: application/vnd.github+json" \
        "$REST/$1"
}

# The rate limit (issue #660): GET /rate_limit does not count against it; the status of a read names a 403/429.
inflight_get_rate_limit() {
    curl -sf \
        -H "Authorization: Bearer $TOKEN" \
        -H "Accept: application/vnd.github+json" \
        "$REST/rate_limit"
}
inflight_get_status() {
    curl -s -o /dev/null -w '%{http_code}' \
        -H "Authorization: Bearer $TOKEN" \
        -H "Accept: application/vnd.github+json" \
        "$REST/$1"
}

# The check runs of a commit (issue #578: the silent stop of a draft PR reads its newest green `pytest` check).
inflight_get_check_runs() {
    curl -sf \
        -H "Authorization: Bearer $TOKEN" \
        -H "Accept: application/vnd.github+json" \
        "$REST/repos/$REPO/commits/$1/check-runs?check_name=pytest&per_page=100"
}

# The token's own login: the dispatcher's account, and the bookkeeping job's
# unless CODEX_BOOKKEEPING_LOGIN names it (as in dispatcher-invoke.sh).
# TOKEN_LOGINS: the logins whose dispatcher markers count, comma-separated: the
# token's own, the App's and the PROJECT_TOKEN account's (issue #666).
TOKEN_LOGIN=""
TOKEN_LOGINS=""
load_token_login() {
    [[ -z "$TOKEN_LOGIN" ]] || return 0
    local who
    # Block 2 of ADR-014 (`hpw dispatcher marker whoami`, issue #433).
    who=$("${HPW_BIN:-$(dirname "${BASH_SOURCE[0]}")/hpw}" dispatcher marker whoami --repo "$REPO" 2>/dev/null) || who=""
    TOKEN_LOGIN=$(jq -r '.dispatcher // empty' <<< "$who" 2>/dev/null) || TOKEN_LOGIN=""
    TOKEN_LOGINS=$(jq -r '.trusted // .dispatcher // empty' <<< "$who" 2>/dev/null) || TOKEN_LOGINS=""
    [[ -n "$TOKEN_LOGIN" ]]
}
# The PO account: the one source of `hpw dispatcher marker po-login` (#710).
PO_LOGIN=$("$HPW_BIN" dispatcher marker po-login | jq -er '.login') || { echo "Error: could not read the PO login." >&2; exit 1; }

# ─── Work in flight from pull request facts (issue #475, ADR-010) ────────────

# The stories whose linked PR, merge gates and markers put them in a resume
# step (scripts/lib/in-flight.sh); no board status is read. The facts that
# cannot be read stop the poll: a story must not be missed for a failed read.
MERGE_GATE_SCRIPT="${MERGE_GATE_SCRIPT:-$SCRIPT_DIR/merge-gate-summary}"
load_token_login || echo "[POLL] Warning: could not resolve the dispatcher's account; fix rounds, hand-offs, conflict_due and owner_missing_due find nothing this cycle" >&2
INFLIGHT_BOT="$TOKEN_LOGINS"
INFLIGHT_BK="${CODEX_BOOKKEEPING_LOGIN:-$TOKEN_LOGIN}"
INFLIGHT_PO="$PO_LOGIN"
inflight_compute || { echo "Error: could not read the work in flight." >&2; exit 1; }

# in_merge: the merge step and the finish step; in_implementation: the fix
# rounds due and the pending hand-offs (a story the dispatcher resumes).
IN_MERGE=$(jq -c '[(.merge + .finish)[] | {number, title}] | sort_by(.number)' <<< "$INFLIGHT_JSON")
IN_IMPLEMENTATION=$(jq -c '[(.fix_round + .hand_off + .continue)[] | {number, title}] | sort_by(.number)' <<< "$INFLIGHT_JSON")

# conflict_due lists the review-loop stories (one executor: label with a
# CODEX_REVIEW_LOOP_ROUTING row) with a non-draft linked PR in the review, merge
# or fix-round step, for which a conflict round is owed (issues #409, #449), by
# the one rule the invoke step applies too (`hpw dispatcher conflict-round
# decide`, through conflict_round_rule in scripts/lib/conflict-round.sh, issue
# #683): the PR conflicts with main, no fix round starts, the story has no open
# blocker and no conflict-round attempt marker holds for the PR's current head.
# owner_missing_due lists, by the same rule, review-step stories whose clean PR
# head has no merge-owner evidence and no missing-merge-owner blocker yet: a
# session stopped after its push, and the invoke step posts that blocker once.
# review_due lists the stories dispatcher-invoke.sh reviews with a /review
# session (issue #315): one executor: label with a REVIEW_EXECUTOR_ROUTING row.
# A PR with unknown mergeability is read again on the next poll. A PR or a
# comment list that cannot be read lists nothing and warns.
REVIEW_DUE='[]'
CONFLICT_DUE='[]'
OWNER_MISSING_DUE='[]'
CONFLICT_ROWS=$(jq -c '(.review | map(. + {step: "review"})) + ((.merge + .fix_round) | map(. + {step: "other"}))
                       | .[]' <<< "$INFLIGHT_JSON")
if [[ -n "$CONFLICT_ROWS" ]]; then
    while IFS= read -r row; do
        mapfile -t EXEC_SUFFIXES < <(echo "$row" | jq -r '.executors[]')
        STORY_NUMBER=$(echo "$row" | jq '.number')
        PR_NUMBER=$(echo "$row" | jq -r '.pr')
        STEP=$(echo "$row" | jq -r '.step')
        REVIEW_PATH=$(review_path_of "${EXEC_SUFFIXES[@]}")  # the one review-routing rule (admission.py, #709)
        if [[ "$REVIEW_PATH" == session ]]; then
            [[ "$STEP" == review ]] \
                && REVIEW_DUE=$(echo "$REVIEW_DUE" | jq -c --argjson r "$row" '. + [{number: $r.number, title: $r.title}]')
        elif [[ "$REVIEW_PATH" == loop ]]; then
            PR_DETAIL=$(curl -sf \
                -H "Authorization: Bearer $TOKEN" \
                -H "Accept: application/vnd.github+json" \
                "$REST/repos/$REPO/pulls/$PR_NUMBER") || {
                echo "[POLL] Warning: could not read PR #$PR_NUMBER for #$STORY_NUMBER; conflict_due and owner_missing_due skip it this cycle" >&2
                continue
            }
            # Unknown mergeability (null) decides nothing: read again next poll.
            echo "$PR_DETAIL" | jq -e '.mergeable != null or .mergeable_state == "dirty"' >/dev/null 2>&1 \
                || continue
            if [[ -z "$TOKEN_LOGIN" ]] \
                    || ! STORY_COMMENTS=$(rest_get_all "repos/$REPO/issues/$STORY_NUMBER/comments") \
                    || ! PR_COMMENTS=$(rest_get_all "repos/$REPO/issues/$PR_NUMBER/comments"); then
                echo "[POLL] Warning: could not read the comments of #$STORY_NUMBER or PR #$PR_NUMBER; conflict_due and owner_missing_due skip it this cycle" >&2
                continue
            fi
            RULE=$(printf '%s\n%s\n%s\n' "$PR_DETAIL" "$STORY_COMMENTS" "$PR_COMMENTS" \
                | conflict_round_rule "$TOKEN_LOGINS" "${CODEX_BOOKKEEPING_LOGIN:-$TOKEN_LOGIN}" "$PO_LOGIN") || RULE=""
            case "$RULE" in
                owed)
                    CONFLICT_DUE=$(echo "$CONFLICT_DUE" | jq -c --argjson r "$row" '. + [{number: $r.number, title: $r.title}]') ;;
                ownerless)
                    # The merge step checks its own head (issue #406); a fix round pushes a new one.
                    [[ "$STEP" == review ]] \
                        && OWNER_MISSING_DUE=$(echo "$OWNER_MISSING_DUE" | jq -c --argjson r "$row" '. + [{number: $r.number, title: $r.title}]') ;;
            esac
        fi
    done <<< "$CONFLICT_ROWS"
fi

# ─── Dry-run header ───────────────────────────────────────────────────────────

if $DRY_RUN; then
    echo "DRY RUN — no executor invocation or GitHub state mutation will occur." >&2
    echo "" >&2
fi

# ─── New work: the scheduler's decision (issue #474) ─────────────────────────
# The scheduler decides from GitHub facts; the poll reads no board status.
# --in-implementation lists the stories with a draft linked PR or a fix round
# due (they count for the WIP limit and the file overlap); --in-flight lists
# every other story with work in flight: never started again, not counted
# (issue #475).

echo "Resumable: $(echo "$IN_MERGE" | jq 'length') item(s) in merge, $(echo "$IN_IMPLEMENTATION" | jq 'length') item(s) in implementation, $(echo "$REVIEW_DUE" | jq 'length') item(s) due for review." >&2

SCHEDULER_ARGS=()
$DRY_RUN && SCHEDULER_ARGS+=(--dry-run)
inflight_scheduler_lists
scheduler_next "$IN_IMPLEMENTATION_LIST" "$IN_FLIGHT_LIST" \
    ${SCHEDULER_ARGS[@]+"${SCHEDULER_ARGS[@]}"}
echo "[POLL] Scheduler result: $SCHEDULER_RESULT${SCHEDULER_ISSUE:+ #$SCHEDULER_ISSUE}" >&2

# ─── The no-feature note (issue #616) ────────────────────────────────────────
# A story the scheduler skips with no-feature gets one comment on the issue,
# once per issue (the rule is `hpw dispatcher no-feature-note`). The poll runs
# only behind the DISPATCHER_ENABLED guard of the workflow. The rule writes no
# Slack event and starts no session; a failed read or write only logs here and
# never changes the scheduler's choice: a later run tries again (exit 1 a write
# failed, 3 the comments or the output could not be read).
if [[ -n "${SCHEDULER_OUTPUT:-}" ]]; then
    NO_FEATURE_NOTE_RC=0
    "$HPW_BIN" dispatcher no-feature-note --repo "$REPO" --scheduler-file - \
        ${SCHEDULER_ARGS[@]+"${SCHEDULER_ARGS[@]}"} <<< "$SCHEDULER_OUTPUT" >&2 || NO_FEATURE_NOTE_RC=$?
    (( NO_FEATURE_NOTE_RC == 0 )) || echo "[POLL] The no-feature note exited $NO_FEATURE_NOTE_RC; a later run tries again" >&2
fi

# ─── Flow health notification (Red only) ─────────────────────────────────────

# D7: flow-review.sh makes an independent board query; || true ensures a
# transient API failure does not abort the poll loop under set -euo pipefail.
# Exit 2 is a missing or invalid limit variable (issue #358): that error is not
# hidden; flow-review.sh has logged it, and the poll fails like the usage limit.
FLOW_RC=0
FLOW_JSON=$(bash "$(dirname "$0")/flow-review.sh" --repo "$REPO" --json) || FLOW_RC=$?
[[ $FLOW_RC -ne 2 ]] || exit 2
FLOW_HEALTH=$(printf '%s' "$FLOW_JSON" | jq -r '.flow_health // ""' 2>/dev/null) || FLOW_HEALTH=""

# state_block <operation> <args...> — Block 3 (`hpw dispatcher state`); prints its JSON line.
state_block() {
    "$HPW_BIN" dispatcher state "$@"
}

# state_write <name> <content> — Block 3 write through a temporary data file.
# Returns 1 and logs a warning when the state was not written; never fatal.
state_write() {
    local name="$1" content="$2" data out rc=0
    data=$(mktemp) || { echo "[POLL] Warning: cannot write $name state: no temporary file" >&2; return 1; }
    printf '%s\n' "$content" > "$data"
    out=$(state_block write --name "$name" --repo "$REPO" --data-file "$data" 2>/dev/null) || rc=$?
    rm -f "$data"
    if (( rc != 0 )); then
        echo "[POLL] Warning: cannot write $name state ($(jq -r '.error // "unknown error"' <<< "$out" 2>/dev/null || echo unknown error))" >&2
        return 1
    fi
}

# red_flow_sent — succeeds when the saved state says the message of the current
# Red period was sent. Anything else (missing, malformed, unreadable, no answer)
# counts as not sent: a duplicate is the lesser harm than a lost alert.
red_flow_sent() {
    local out
    out=$(state_block read --name red-flow-notified --repo "$REPO" 2>/dev/null) || true
    [[ "$(jq -r 'select(.result == "ok") | .data.sent // false' <<< "$out" 2>/dev/null)" == "true" ]]
}

if [[ "$FLOW_HEALTH" != "Red" && -n "$FLOW_HEALTH" ]]; then
    # No longer Red: forget the message so the next turn to Red sends one new message.
    if ! $DRY_RUN && red_flow_sent; then
        state_write red-flow-notified clear || true
    fi
elif [[ "$FLOW_HEALTH" == "Red" ]] && ! red_flow_sent; then
    WIP_COUNT=$(echo "$FLOW_JSON" | jq '.wip_count')
    BLOCKED_COUNT=$(echo "$FLOW_JSON" | jq '.blocked | length')
    WIP_VIOLATION=$(echo "$FLOW_JSON" | jq -r '.wip_violation')
    STALE_BLOCKED=$(echo "$FLOW_JSON" | jq '[.blocked[] | select(.days_without_update > 7)] | length')

    if [[ "$WIP_VIOLATION" == "true" ]]; then
        SIGNAL="WIP limit exceeded"
    elif [[ "$STALE_BLOCKED" -gt 0 ]]; then
        SIGNAL="Blocked item stale >7 days"
    else
        SIGNAL="Empty ready queue with active WIP"
    fi

    CONTEXT=$(jq -n \
        --arg s "$SIGNAL" \
        --arg w "$WIP_COUNT" \
        --arg b "$BLOCKED_COUNT" \
        --arg u "${BOARD_URL:-}" \
        '{"signal":$s,"wip_count":$w,"blocked_count":$b,"board_url":$u}')

    if $DRY_RUN; then
        echo "[DRY RUN] Would notify: red_flow_health (${SIGNAL})" >&2
    else
        # Recorded as sent only after slack-notify.sh exits 0; a failure of either only logs.
        bash "$(dirname "$0")/slack-notify.sh" red_flow_health "$CONTEXT" >/dev/null && state_write red-flow-notified sent || true
    fi
fi

# ─── What the workflow decides from the poll (issues #293, #315, #348, #409, #434) ───

# Issue #348: a story labelled evidence:pending is Done, so no board state
# leads back to it, but its cleanup closing summary is still to be posted by
# dispatcher-invoke.sh. A failed or unreadable read counts as pending, so the
# retry is never skipped because of it.
EVIDENCE_PENDING=true
if LABELED=$(curl -sf \
        -H "Authorization: Bearer $TOKEN" \
        -H "Accept: application/vnd.github+json" \
        "$REST/repos/$REPO/issues?state=all&labels=evidence%3Apending&per_page=1" 2>/dev/null); then
    EVIDENCE_PENDING=$(jq -r 'if type == "array" then length > 0 else true end' <<< "$LABELED" 2>/dev/null) || EVIDENCE_PENDING=true
fi
[[ "$EVIDENCE_PENDING" == true ]] || EVIDENCE_PENDING=false
if [[ "$EVIDENCE_PENDING" == true ]]; then
    echo "[POLL] A story is labelled evidence:pending (or the label could not be read); the invoke step runs" >&2
fi

# ─── JSON output (stdout) ─────────────────────────────────────────────────────

jq -n \
    --argjson in_merge "$IN_MERGE" \
    --argjson in_implementation "$IN_IMPLEMENTATION" \
    --argjson review_due "$REVIEW_DUE" \
    --argjson conflict_due "$CONFLICT_DUE" \
    --argjson owner_missing_due "$OWNER_MISSING_DUE" \
    --argjson evidence_pending "$EVIDENCE_PENDING" \
    --argjson next_action "$SCHEDULER_ACTION" \
    --arg scheduler_result "$SCHEDULER_RESULT" \
    '{in_merge: $in_merge, in_implementation: $in_implementation,
      review_due: $review_due, conflict_due: $conflict_due,
      owner_missing_due: $owner_missing_due,
      evidence_pending: $evidence_pending,
      next_issue: ($next_action.issue // null),
      next_action: $next_action,
      scheduler_result: $scheduler_result,
      resumable: ((($in_merge + $in_implementation + $review_due + $conflict_due + $owner_missing_due) | length > 0)
                  or $evidence_pending)}'
