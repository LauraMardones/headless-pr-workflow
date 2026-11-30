#!/usr/bin/env bash
# scripts/dispatcher-invoke.sh
#
# Dispatcher pre-flight gate and execution loop — executor routing, WIP check,
# stale detection, comment-triggered decision-blocker resume, file-overlap
# check, conflict blocker, and story-cycle invocation with board status
# transitions. New work comes from the scheduler (`hpw dispatcher scheduler
# next`, issue #473), never from a "Ready" board status (issue #474, ADR-010).
# After each story completes or is handed off, the loop asks the scheduler
# again and repeats the full pre-flight + cycle for its next story.
#
# The cycle depends on how the story is reviewed (issue #293, ADR-006):
#   - Codex review loop (the Claude tiers): /implement, then the story is
#     handed to the Codex review loop and its run ends. A later run resumes it
#     from pull request facts — at /merge → /cleanup when its PR passes the
#     merge gates, or at /implement on the same PR when a fix round is due.
#   - executor:codex: not started for /implement (no subscription mechanism,
#     ADR-012; issue #315). A PR that Codex implemented outside the dispatcher
#     is reviewed by a resume entry: /review under claude-code-opus, then the
#     script-only /merge and /cleanup when its PR passes the merge gates.
# Every run handles resumable work first, found from pull request facts and
# the dispatcher's markers, never from a board status (issue #475): the merge
# step, then due fix rounds, then pending hand-offs, then the review step,
# then new work: one scheduler decision, asked right then with fresh facts. See
# docs/DISPATCHER-CONFIG.md → "Codex review loop hand-off and resume" and
# "Scheduler: new work from GitHub facts".
# Implements: issue #171 (pre-flight gate), issue #172 (execution loop, Feature #162),
#             issue #179 (Slack notification wiring — decision_blocker, dispatcher_error,
#                         feature_closure_confirmation, epic_closure_approval)
#             issue #254 (direct provider API invocation; replaced by #314 for
#                         the Claude tiers and removed by #315)
#             issue #262 (comment-triggered resume for decision blockers, alongside the
#                         existing time-based stale-recovery loop — see Step 4 below)
#             issue #263 (cross-provider /review pairing — no new executor: label)
#             issue #256 (non-executable ready items — Epic, Feature, missing or
#                         unsupported type — are skipped with a warning, not fatal)
#             issue #317 (subscription allowance check before each session start:
#                         scripts/dispatcher-allowance.sh, called at the top of
#                         invoke_executor_command(); see docs/DISPATCHER-CONFIG.md)
#             issue #264 (/merge and /cleanup are scripts, not model sessions:
#                         scripts/dispatcher-merge.sh and dispatcher-cleanup.sh;
#                         no allowance check, no executor budget)
#             issue #293 (hand-off to the Codex review loop after /implement, and
#                         the two resume entries: the merge step and fix rounds)
#             issue #478 (the dispatcher writes no board status: the workflow's
#                         "Write the board status" step, `hpw dispatcher
#                         status sync`, is the board's only writer)
#             issue #314 (every Claude session runs Claude Code on the runner,
#                         signed in with the PO's subscription token; ADR-012)
#             issue #319 (--refine <n>: one refinement session on the
#                         subscription, behind the same gates)
#             issue #315 (the metered API path is removed; executor:codex is
#                         skipped at implementation; a Codex-implemented PR
#                         "In review" is reviewed on the subscription)
#             issue #474 (new work from the scheduler: with no --issue, --resume
#                         or --refine the run asks `hpw dispatcher scheduler
#                         next` after work in flight and starts its action)
# Policy source of truth: docs/PROJECT-STATUS.md
#
# Usage:
#   GH_TOKEN=<token> bash scripts/dispatcher-invoke.sh --repo <owner/repo> [--dry-run]
#   GH_TOKEN=<token> bash scripts/dispatcher-invoke.sh \
#       --repo <owner/repo> --issue <issue-number> [--dry-run]
#   GH_TOKEN=<token> bash scripts/dispatcher-invoke.sh \
#       --repo <owner/repo> --resume [--dry-run]
#   GH_TOKEN=<token> bash scripts/dispatcher-invoke.sh \
#       --repo <owner/repo> --refine <issue-number> [--dry-run]
#
# --repo alone is the scheduled run (issue #474): resumable work first, then
# one scheduler decision for new work. `refine #N` starts one /refine session
# through the --refine path and the run ends; `implement #N` runs /implement
# #N with the usual cycle; `idle` and `unreadable` start no new work and exit 0.
# --issue handles resumable work first, then the given story. --resume handles
# only resumable work.
# --refine starts exactly one /refine session for the given issue (issue #319,
# F2.5) and nothing else: no resume pass, no /implement, no branch, no PR and
# no board write by the dispatcher. Epic and Feature issues run on opus, every
# other issue on sonnet. It cannot be combined with --issue or --resume.
#
# Environment:
#   CODEX_FIX_ROUND_MAX — most fix rounds the dispatcher starts per PR
#                         (whole number of one or more; default 3).
#
# Exit codes:
#   0  — story completed (Done), story handed to the Codex review loop, a
#        resume entry completed or was skipped by a bound, or nothing to do
#        (including a scheduler result of idle or unreadable, and a scheduler
#        choice this run already skipped as non-executable, issue #256)
#   1  — pre-flight check failed or a session failed; blocker posted on issue.
#        Also an invalid CODEX_FIX_ROUND_MAX, with no blocker.
#
# Requirements: bash 4+, gh (GitHub CLI), jq, curl, timeout (coreutils), and
#   Claude Code (`claude`, installed and pinned by .github/workflows/dispatcher.yml)
#
# ─── Executor routing table ───────────────────────────────────────────────────
#
# Add a new executor tier by adding a row here and creating the corresponding
# GitHub Secret. Do not add executor-specific conditional logic elsewhere
# (OSS compatibility invariant: routing is data-driven, not logic-driven).
#
# | executor: label             | Executor type  | GitHub Secret name         | Provider    | Model        |
# |-----------------------------|----------------|----------------------------|-------------|--------------|
# | executor:claude-code-haiku  | Claude Haiku   | CLAUDE_CODE_OAUTH_TOKEN    | claude-code | haiku        |
# | executor:claude-code-sonnet | Claude Sonnet  | CLAUDE_CODE_OAUTH_TOKEN    | claude-code | sonnet       |
# | executor:claude-code-opus   | Claude Opus    | CLAUDE_CODE_OAUTH_TOKEN    | claude-code | opus         |
# | executor:codex              | Codex          | none                       | none        | none         |
#
# executor:codex is a known label with no provider row: the dispatcher does
# not start it for /implement (it logs a warning and skips the story), but it
# reviews a Codex-implemented PR (see the review path below).
#
# All three Claude tiers run Claude Code on the runner, signed in with one
# subscription token (CLAUDE_CODE_OAUTH_TOKEN; ADR-012, issue #314). Their
# model is a Claude Code alias: the Claude Code version the workflow pins
# decides which model each alias means, so a model change is a deliberate
# version bump. How many sessions may start per day is a separate limit the
# PO sets (dispatcher-usage-limit.sh, issue #320), the same for every tier.
#
# ─── Review path (issue #263, issue #293, ADR-006) ────────────────────────────
#
# The table above (and the `executor:` label on a story) governs /implement
# only. How the story is reviewed is read from two tables below, keyed by the
# implementing executor:
#
# | /implement executor:                | Review                                 | Table                     |
# |-------------------------------------|----------------------------------------|---------------------------|
# | claude-code-haiku / -sonnet / -opus | Codex Cloud, through the review loop   | CODEX_REVIEW_LOOP_ROUTING |
# | codex                               | /review session under claude-code-opus | REVIEW_EXECUTOR_ROUTING   |
#
# The dispatcher starts no /review session for a story that uses the review
# loop. An executor in neither table gets a mid-cycle blocker. The path is
# computed from the story's existing `executor:` label — no new label value is
# introduced or persisted on the issue.
#
# ─── Executor invocation mechanism (issue #314, ADR-012) ──────────────────────
#
# invoke_executor_command() resolves the provider and model from the tables
# below (the one provider is claude-code) and loads the task prompt: .claude/commands/<slash_command>.md with
# $ARGUMENTS substituted, so a dispatcher session follows the same
# instructions as a manually-run command. Then:
#   claude-code — run_claude_code_session() starts Claude
#     Code on the runner (`claude -p`, prompt on stdin, in this checkout),
#     signed in with the subscription token. It is bounded by --max-turns
#     (AGENT_MAX_TURNS) and a `timeout` of the wall-clock time left
#     (AGENT_MAX_WALLCLOCK_SECONDS since DISPATCH_JOB_START_TS). It succeeds
#     only when the stream-json output ends with a `result` whose subtype is
#     "success" and is_error is false, and Claude Code exits 0. Never pass
#     --bare: bare mode ignores the OAuth token.
# Any other outcome returns non-zero, and the caller posts the blocker.
#
# Authentication:
#   GH_TOKEN (or GITHUB_TOKEN) — GitHub personal access token or Actions token.
#   In GitHub Actions, the workflow sets GH_TOKEN: ${{ secrets.PROJECT_TOKEN }}.
#   PROJECT_TOKEN must be a classic PAT. Its scopes, each with its reason, are
#   listed only in docs/DISPATCHER-CONFIG.md -> "GitHub Token — `PROJECT_TOKEN`".
#   CLAUDE_CODE_OAUTH_TOKEN must be set as a GitHub Secret and wired into
#   .github/workflows/dispatcher.yml's env: block for the "Run dispatcher
#   invoke" step — GitHub Actions never auto-injects a secret; it must be
#   explicitly referenced as ${{ secrets.NAME }} in the workflow YAML or the
#   script never sees it. Do not hardcode any token in this script.
#   scripts/lib/claude-session.sh removes every whitespace character from the
#   subscription token and every ANTHROPIC_* variable from the session's
#   environment, so a session can only run on the subscription.
#
# ─── Notification events (issue #179) ────────────────────────────────────────
#
# Five Slack events are wired into this script via scripts/slack-notify.sh:
#   decision_blocker          — executor declared Type: decision during /implement or /review;
#                               carries the declaration's Question, Options and Recommendation
#                               (also after a session that exits 0, while the blocker is open; #357)
#   po_blocker                — a blocker this script posted that only the PO can resolve
#                               (post_blocker_once, post_mid_cycle_blocker; issue #359);
#                               not post_conflict_blocker. Resolved by the PO's /unblock line.
#                               Carries next_step, the declaration's "Next step:" text from
#                               `hpw next-step render` (blocker_next_step; issue #606)
#   dispatcher_error          — unexpected script failure (EXIT trap, non-zero, unhandled)
#   feature_closure_confirmation — all stories in a feature group reached Done
#   epic_closure_approval     — all features in an epic have all stories Done
#
# Notification adapter failure never aborts the loop: dispatcher_error is guarded
# with || true, and the four events that need PO action are only queued here
# (register_actionable_event) and delivered and retried by
# scripts/dispatcher-notify-retry.sh (issue #295).
# Under --dry-run, calls are suppressed and logged instead.
# Conflict and dependency blockers (WIP overflow, file overlap) do NOT fire decision_blocker.
#
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ─── Read the whole script before any session starts (issue #345) ─────────────
# bash reads a script from the file in pieces, by byte offset. A session this
# run starts (/implement, a fix round) may rewrite this very file, and bash
# would then resume in the middle of a line. Everything below, up to the final
# `}; exit $?`, is therefore one brace group: bash parses a compound command
# completely before it runs the first line of it, and `exit` sits on the same
# line as the closing brace so that nothing is read from the file afterwards.
# Keep it that way: no code after the group, and no `return` at the top level.
# `exec bash "$0"` tail calls start a new process and so read the file anew, on
# purpose: the next story runs the code that was just merged. Sibling scripts
# are safe: lib/*.sh are sourced once at start and the others run as separate
# processes read at call time. See docs/DISPATCHER-CONFIG.md.
{

# ─── Job-level wall-clock deadline (ADR-003) — survives recursive exec ────────
# One story's cycle calls invoke_executor_command() up to two times
# (/implement and /review; /merge and /cleanup start no session, issue #264),
# the resume pass adds sessions for other stories, and the tail-call
# `exec bash "$0" ...` used to move to the next ready story replaces this
# process without starting a new Actions job — so all of that shares one
# 6-hour job ceiling. DISPATCH_JOB_START_TS must therefore be set ONCE, at the
# first invocation of this script for the job, and must NOT reset on
# subsequent phases or recursive exec calls. The idempotent-default form below
# is what makes that true: exec inherits the current process's exported
# environment, so on every invocation after the first, DISPATCH_JOB_START_TS
# is already set and this line is a no-op. Do not change this to an
# unconditional assignment — that would silently reintroduce a per-phase
# budget instead of a job-wide one.
DISPATCH_JOB_START_TS="${DISPATCH_JOB_START_TS:-$(date +%s)}"
export DISPATCH_JOB_START_TS

# ─── Executor routing table (data-driven) ─────────────────────────────────────
# Format: ["<label-suffix>"]="<DisplayName>:<SECRET_NAME>"
# The three Claude tiers share the PO's subscription token — see header
# comment above (issue #314, ADR-012).
declare -A EXECUTOR_ROUTING=(
    ["claude-code-haiku"]="Claude Haiku:CLAUDE_CODE_OAUTH_TOKEN"
    ["claude-code-sonnet"]="Claude Sonnet:CLAUDE_CODE_OAUTH_TOKEN"
    ["claude-code-opus"]="Claude Opus:CLAUDE_CODE_OAUTH_TOKEN"
    ["codex"]="Codex:"
)

# ─── Executor provider + model routing table (data-driven, #254, #314) ────────
# Maps executor label suffix to how invoke_executor_command() starts the
# session — "claude-code" (Claude Code on the subscription) — and the model: a
# Claude Code alias. Add a new row to both tables when adding a new executor
# tier (OSS invariant: data-driven, not logic-driven — do not branch on
# EXECUTOR_LABEL anywhere else in this script). An executor with no row here
# is not started for /implement: the dispatcher skips its stories (issue #315).
declare -A EXECUTOR_PROVIDER=(
    ["claude-code-haiku"]="claude-code"
    ["claude-code-sonnet"]="claude-code"
    ["claude-code-opus"]="claude-code"
)

declare -A EXECUTOR_MODEL=(
    ["claude-code-haiku"]="haiku"
    ["claude-code-sonnet"]="sonnet"
    ["claude-code-opus"]="opus"
)

# ─── Review-path tables (data-driven, issues #263, #293, #315) ────────────────
# REVIEW_EXECUTOR_ROUTING and CODEX_REVIEW_LOOP_ROUTING live in
# scripts/lib/review-routing.sh, sourced below, so the poll script reads the
# same rule. An executor in neither table stops with a mid-cycle blocker after
# /implement, so a typo or a new tier never skips review silently. Add a row to
# one of them (and to EXECUTOR_ROUTING, plus EXECUTOR_PROVIDER/EXECUTOR_MODEL
# for an executor the dispatcher starts) when adding a new tier.
# A story "In review" whose executor has a REVIEW_EXECUTOR_ROUTING row is
# reviewed by the resume pass (issue #315).

# ─── Argument parsing ─────────────────────────────────────────────────────────

REPO=""
ISSUE_NUMBER=""
DRY_RUN=false
# Space-separated issue numbers skipped as non-executable (issue #256).
# Internal loop state, carried across the recursive exec; not meant to be
# passed by callers.
NON_EXECUTABLE_ISSUES=""
RESUME_ONLY=false  # --resume: handle resumable work only (issue #293)
REFINE_ISSUE=""    # --refine <n>: start one refinement session for #n (issue #319)
REFINE_REQUESTED=false
SCHEDULED=false    # no --issue, --resume or --refine: new work from the scheduler (issue #474)
# Internal loop state, carried across the recursive exec: the resume pass runs
# once per run, not once per chained story.
RESUME_PASS_DONE=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo)
            [[ $# -ge 2 ]] || { echo "Error: --repo requires a value." >&2; exit 1; }
            REPO="$2"; shift 2 ;;
        --issue)
            [[ $# -ge 2 ]] || { echo "Error: --issue requires a value." >&2; exit 1; }
            ISSUE_NUMBER="$2"; shift 2 ;;
        --resume)
            RESUME_ONLY=true; shift ;;
        --refine)
            [[ $# -ge 2 ]] || { echo "Error: --refine requires a value." >&2; exit 1; }
            REFINE_ISSUE="$2"; REFINE_REQUESTED=true; shift 2 ;;
        --resume-pass-done)
            RESUME_PASS_DONE=true; shift ;;
        --dry-run)
            DRY_RUN=true; shift ;;
        --non-executable-issues)
            [[ $# -ge 2 ]] || { echo "Error: --non-executable-issues requires a value." >&2; exit 1; }
            NON_EXECUTABLE_ISSUES="$2"; shift 2 ;;
        *)
            echo "Error: Unknown flag: $1" >&2; exit 1 ;;
    esac
done

[[ -n "$REPO" ]]         || { echo "Error: --repo <owner/repo> is required." >&2;    exit 1; }
if $REFINE_REQUESTED; then
    [[ "$REFINE_ISSUE" =~ ^[1-9][0-9]*$ ]] || { echo "Error: --refine requires a positive issue number; got '$REFINE_ISSUE'." >&2; exit 1; }
    { [[ -z "$ISSUE_NUMBER" ]] && ! $RESUME_ONLY; } || { echo "Error: --refine cannot be combined with --issue or --resume." >&2; exit 1; }
    ISSUE_NUMBER="$REFINE_ISSUE"   # the gates comment on this issue
elif $RESUME_ONLY; then
    [[ -z "$ISSUE_NUMBER" ]] || { echo "Error: --resume and --issue cannot be combined." >&2; exit 1; }
elif [[ -z "$ISSUE_NUMBER" ]]; then
    SCHEDULED=true
fi
[[ "$REPO" == *"/"* ]]   || { echo "Error: --repo must be in owner/repo format." >&2; exit 1; }

# ─── Authentication ───────────────────────────────────────────────────────────

GH_TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
[[ -n "$GH_TOKEN" ]] || {
    echo "Error: GitHub token not found. Set GH_TOKEN or GITHUB_TOKEN." >&2
    exit 1
}
export GH_TOKEN

# ─── Dependency check ─────────────────────────────────────────────────────────

for cmd in gh jq curl; do
    command -v "$cmd" >/dev/null 2>&1 || {
        echo "Error: '$cmd' is required but not found in PATH." >&2; exit 1
    }
done

# ─── Variables ────────────────────────────────────────────────────────────────

OWNER="${REPO%%/*}"
REPO_NAME="${REPO##*/}"
DECLARED_BY="dispatcher"

# Most fix rounds the dispatcher starts per PR (issue #293). Set from the
# repository variable of the same name; GitHub passes an unset variable as an
# empty string, which means the default.
CODEX_FIX_ROUND_MAX="${CODEX_FIX_ROUND_MAX:-3}"
[[ "$CODEX_FIX_ROUND_MAX" =~ ^[1-9][0-9]*$ ]] || {
    echo "Error: CODEX_FIX_ROUND_MAX must be a whole number of one or more; got '$CODEX_FIX_ROUND_MAX'." >&2
    exit 1
}

# Minutes a draft PR with a green `pytest` check and no hand-off waits before the
# dispatcher continues it (issue #578). Set from the repository variable of the same
# name; an unset variable arrives as an empty string, which means the default.
CONTINUE_DRAFT_AFTER_MINUTES="${CONTINUE_DRAFT_AFTER_MINUTES:-60}"
[[ "$CONTINUE_DRAFT_AFTER_MINUTES" =~ ^[1-9][0-9]*$ ]] || {
    echo "Error: CONTINUE_DRAFT_AFTER_MINUTES must be a whole number of one or more; got '$CONTINUE_DRAFT_AFTER_MINUTES'." >&2
    exit 1
}
export CONTINUE_DRAFT_AFTER_MINUTES

# The hidden marker the codex-review-bookkeeping job puts on the review Session
# Summary it posts after findings. Mirrors MARKER_PREFIX and
# ACTION_MOVE_IN_IMPLEMENTATION in src/headless_pr_workflow/codex_review_bookkeeping.py
# (tests/test_dispatcher_review_loop.py checks that the two agree).
# Account the bookkeeping job posts with. Both workflows authenticate with
# PROJECT_TOKEN, so the default is the login behind this run's own token.
CODEX_BOOKKEEPING_LOGIN="${CODEX_BOOKKEEPING_LOGIN:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# The Codex review request is read from its one definition, never written in
# this file (AGENTS.md, Codex Review Requests): CODEX_REVIEW_TRIGGER_PHRASE.
REVIEW_POLICY_FILE="$REPO_ROOT/src/headless_pr_workflow/review_policy.py"
USAGE_LIMIT_SCRIPT="${USAGE_LIMIT_SCRIPT:-$SCRIPT_DIR/dispatcher-usage-limit.sh}"  # overridable for tests
ALLOWANCE_SCRIPT="${ALLOWANCE_SCRIPT:-$SCRIPT_DIR/dispatcher-allowance.sh}"  # overridable for tests
MERGE_SCRIPT="${MERGE_SCRIPT:-$SCRIPT_DIR/dispatcher-merge.sh}"          # /merge without a session (#264); overridable for tests
CLEANUP_SCRIPT="${CLEANUP_SCRIPT:-$SCRIPT_DIR/dispatcher-cleanup.sh}"    # /cleanup without a session (#264); overridable for tests
# The building blocks of ADR-014 (`hpw dispatcher ...`); overridable for tests.
# By default `hpw` runs from an export of the commit the run started on (issue
# #497): a session leaves its story branch checked out, and `scripts/hpw` runs
# the `src/` of the checkout it sits in, so later scheduler calls would
# otherwise decide with the branch's older code. The export is taken once per
# run: DISPATCH_HPW_PIN_DIR survives `exec bash "$0"` (the environment is
# kept), so a restart reuses the run's start commit; the process that exits for
# good removes it (_dispatcher_exit_hook). Fail closed: no copy, no session.
if [[ -z "${HPW_BIN:-}" ]]; then
    if [[ ! -x "${DISPATCH_HPW_PIN_DIR:-}/scripts/hpw" ]]; then
        _hpw_pin_dir=$(mktemp -d "${TMPDIR:-/tmp}/dispatcher-hpw-pin.XXXXXX") || {
            echo "Error: cannot pin hpw to the run's start commit: no temporary directory could be created; no session starts." >&2
            exit 1
        }
        _hpw_pin_commit=$(git -C "$REPO_ROOT" rev-parse HEAD) || _hpw_pin_commit=""
        if [[ -z "$_hpw_pin_commit" ]] \
            || ! (set -o pipefail; git -C "$REPO_ROOT" archive "$_hpw_pin_commit" scripts/hpw src | tar -x -C "$_hpw_pin_dir") \
            || [[ ! -x "$_hpw_pin_dir/scripts/hpw" ]]; then
            rm -rf "$_hpw_pin_dir"
            echo "Error: cannot pin hpw to the run's start commit (${_hpw_pin_commit:-unknown}): the export failed; no session starts." >&2
            exit 1
        fi
        DISPATCH_HPW_PIN_DIR="$_hpw_pin_dir"
        export DISPATCH_HPW_PIN_DIR
        echo "hpw is pinned to the run's start commit $_hpw_pin_commit"
    fi
    HPW_BIN="$DISPATCH_HPW_PIN_DIR/scripts/hpw"
    export HPW_BIN  # the child scripts (usage-limit, merge, cleanup, ...) pin to the same copy
fi
COMMANDS_DIR="$REPO_ROOT/.claude/commands"
CLAUDE_BIN="${CLAUDE_BIN:-claude}"  # Claude Code binary; overridable for tests (shared with #317)
# Token cleaning and the ANTHROPIC_* scrub, shared with the allowance probe (#314).
# shellcheck source=scripts/lib/claude-session.sh
source "$SCRIPT_DIR/lib/claude-session.sh"
# The WIP and queue limits come from repository variables only (issue #358).
# shellcheck source=scripts/lib/limits.sh
source "$SCRIPT_DIR/lib/limits.sh"
# shellcheck source=scripts/lib/decision-blocker.sh
source "$SCRIPT_DIR/lib/decision-blocker.sh"
# The scheduler call, shared with dispatcher-poll.sh (issue #474).
# shellcheck source=scripts/lib/scheduler.sh
source "$SCRIPT_DIR/lib/scheduler.sh"
# shellcheck source=scripts/lib/evidence-pending.sh
source "$SCRIPT_DIR/lib/evidence-pending.sh"
# shellcheck source=scripts/lib/review-routing.sh
source "$SCRIPT_DIR/lib/review-routing.sh"
# shellcheck source=scripts/lib/conflict-round.sh
source "$SCRIPT_DIR/lib/conflict-round.sh"
# The work in flight from pull request facts, shared with dispatcher-poll.sh (issue #475).
# shellcheck source=scripts/lib/in-flight.sh
source "$SCRIPT_DIR/lib/in-flight.sh"
# The App installation token (issue #666): a fresh token before each session
# and script-only phase, the board calls on PROJECT_TOKEN (HPW_BOARD_TOKEN).
# shellcheck source=scripts/lib/app-token.sh
source "$SCRIPT_DIR/lib/app-token.sh"
exec {APP_TOKEN_ERR_FD}>&2  # the job log, also where a caller redirects stderr

# ─── Executor session tuning (#254, #314, ADR-003) — overridable for tests ────
# AGENT_MAX_WALLCLOCK_SECONDS is the enforced safety bound: a Claude Code
# session runs under a `timeout` of the time left, so the script fails closed
# through its own normal exit path, comfortably before the 6h platform kill
# could fire (see ADR-003). AGENT_MAX_TURNS is Claude Code's --max-turns.
AGENT_MAX_TURNS="${AGENT_MAX_TURNS:-60}"          # turns before failing closed (Claude Code --max-turns)
AGENT_MAX_WALLCLOCK_SECONDS="${AGENT_MAX_WALLCLOCK_SECONDS:-10800}"  # 3h total budget per Actions job, shared job-wide via DISPATCH_JOB_START_TS — enforced, not incidental

# A missing or invalid limit variable stops the run before anything is read or
# written: no board status, no comment, no Slack dispatcher_error (issue #358).
# The EXIT trap below is not installed yet, so this exit sends no notification.
read_limits || exit 1
WIP_LIMIT="$WIP_LIMIT_IMPLEMENTATION"

# Dispatcher error tracking — used by the EXIT trap and notification wiring (issue #179)
LAST_ACTION="initializing"
DISPATCH_HANDLED=false  # set true before any expected exit 1 (blocker posted)
# Issue #352: events whose registration failed, one "<event> #<issue>" per line.
# A file named by an exported variable, because `exec bash "$0"` drops shell
# variables but keeps the environment; the process that exits for good reports
# them and removes the file.
if [[ -z "${DISPATCH_REGISTER_FAILURES_FILE:-}" ]]; then
    DISPATCH_REGISTER_FAILURES_FILE="$(mktemp "${TMPDIR:-/tmp}/dispatcher-register-failures.XXXXXX")"
    export DISPATCH_REGISTER_FAILURES_FILE
fi
FIX_ROUND_SESSION=false  # true while the resume pass starts the /implement of a fix round (issue #293)
# Issue #409: a conflict round is a resumed /implement too (FIX_ROUND_SESSION is
# true for it); RESUMED_ROUND names the round in the log and the pause record.
RESUMED_ROUND="fix round"
RESUMED_ROUND_PLACE='"In implementation"'   # a refused conflict round keeps the story's own status
CONFLICT_ROUND_SESSION=false
# Issue #446: the PR head and the newest decision-blocker time a fix round
# started with, so a usage-limit pause can tell that the session pushed a head.
FIX_ROUND_START_HEAD=""
FIX_ROUND_BLOCKER_BEFORE=""

# ─── Utility: ISO-8601 timestamp to unix seconds (Linux + macOS) ──────────────

iso_to_ts() {
    local iso="$1"
    date -u -d "$iso" +%s 2>/dev/null \
        || date -u -j -f "%Y-%m-%dT%H:%M:%SZ" "$iso" +%s 2>/dev/null \
        || echo 0
}

# ─── Utility: the verified GitHub write (ADR-014 → Block 1, issue #432) ──────
# Every comment and label the dispatcher writes goes through
# `hpw dispatcher write`, which writes, reads back, retries and fails closed.
# The functions below are thin shims around it; callers keep their names.
# dispatcher_write <operation> <args...> runs the block (with --dry-run under
# --dry-run) and returns its exit code; WRITE_JSON holds its one JSON line and
# write_field <name> reads one field of it. The block's stderr is the log.

WRITE_JSON=""

dispatcher_write() {
    local rc=0 dry=()
    $DRY_RUN && dry=(--dry-run)
    WRITE_JSON=$(DISPATCHER_LOGIN="${DISPATCHER_LOGIN:-}" \
        DECISION_BLOCKER_PO_LOGIN="${DECISION_BLOCKER_PO_LOGIN:-}" \
        EVIDENCE_RETRY_MAX="${EVIDENCE_RETRY_MAX:-3}" \
        "$HPW_BIN" dispatcher write "$@" --repo "$REPO" ${dry[@]+"${dry[@]}"}) || rc=$?
    return "$rc"
}

write_field() {
    jq -r --arg f "$1" '.[$f] // empty | tostring' <<< "$WRITE_JSON" 2>/dev/null || true
}

# ─── Utility: post a GitHub issue comment ────────────────────────────────────
# LAST_POSTED_AT holds the created_at GitHub gave the comment just posted (the
# current UTC time under --dry-run, or when the response carries none), so a
# caller can key an actionable event on it (issue #359). Returns non-zero when
# the block could not write and verify the comment.
# post_comment <issue> <body> [<attempts>] — attempts defaults to 3; a caller
# with its own retry loop (record_merge_owner, B2 until #433) passes 1.

LAST_POSTED_AT=""
LAST_POST_CAUSE=""

# write_failure_cause <exit-code> — one line naming why the last dispatcher_write failed:
# the hpw exit code, its result and error, or its last stdout line when no JSON came out
# (issue #540). Never empty, never longer than 300 characters.
write_failure_cause() {
    local rc="$1" err res last cause
    err=$(write_field error); res=$(write_field result)
    if [[ -n "$err" ]]; then
        cause="hpw exit code $rc, result ${res:-unknown}: $err"
    elif [[ -n "$res" ]]; then
        cause="hpw exit code $rc, result $res with no error text"
    else
        last=$(printf '%s\n' "$WRITE_JSON" | grep -v '^[[:space:]]*$' | tail -n 1 || true)
        if [[ -n "$last" ]]; then
            cause="hpw exit code $rc and no JSON result; last output line: $last"
        else
            cause="hpw exit code $rc and no output on stdout"
        fi
    fi
    cause=$(printf '%s' "$cause" | tr '\r\n\t' '   ' | cut -c1-300)
    printf '%s' "$cause"
}

post_comment() {
    local issue_num="$1"
    local body="$2" attempts="${3:-3}" body_file rc=0
    if $DRY_RUN; then
        echo "[DRY RUN] Would post comment on #$issue_num:"
        echo "$body" | sed 's/^/  /'
    fi
    body_file=$(mktemp) || return 1
    printf '%s' "$body" > "$body_file"
    dispatcher_write comment --number "$issue_num" --body-file "$body_file" --attempts "$attempts" || rc=$?
    rm -f "$body_file"
    if [[ $rc -ne 0 ]]; then
        LAST_POST_CAUSE=$(write_failure_cause "$rc")
        echo "Warning: the comment on #$issue_num was not written ($LAST_POST_CAUSE)." >&2
        return 1
    fi
    LAST_POSTED_AT=$(write_field created_at)
    [[ -n "$LAST_POSTED_AT" ]] || LAST_POSTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
}

# ─── Utility: send a Slack notification via slack-notify.sh (issue #179) ─────
# Used for events that are not retried (dispatcher_error). The call is guarded
# with || true so adapter failure never aborts the invoke loop. Under --dry-run,
# calls are suppressed and logged. The three events that need PO action go
# through register_actionable_event() instead (issue #295).

notify_slack() {
    local event_type="$1"
    local context_json="$2"
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    if $DRY_RUN; then
        echo "[DRY RUN] Would notify Slack: $event_type $context_json"
        return 0
    fi
    SLACK_WEBHOOK_URL="${SLACK_WEBHOOK_URL:-}" \
        bash "$script_dir/slack-notify.sh" "$event_type" "$context_json" || true
}

# ─── Dispatcher error EXIT trap (issue #179) ──────────────────────────────────
# Fires dispatcher_error notification on unexpected exits.
# DISPATCH_HANDLED=true suppresses the notification for expected exits (blockers posted).

_dispatcher_exit_hook() {
    local rc=$?
    local lost=""
    if [[ -s "${DISPATCH_REGISTER_FAILURES_FILE:-}" ]]; then
        lost="$(cat "$DISPATCH_REGISTER_FAILURES_FILE")"
    fi
    rm -f "${DISPATCH_REGISTER_FAILURES_FILE:-}" 2>/dev/null || true
    if [[ -n "${DISPATCH_HPW_PIN_DIR:-}" ]]; then rm -rf "$DISPATCH_HPW_PIN_DIR" 2>/dev/null || true; fi
    if [[ -n "$lost" ]]; then
        while IFS= read -r line; do
            echo "Error: actionable event lost, neither recorded nor delivered: $line" >&2
        done <<< "$lost"
        # A failed registration turns an otherwise clean run red (issue #352).
        # No dispatcher_error: the work itself did not fail.
        [[ $rc -eq 0 ]] && exit 1
    fi
    [[ $rc -eq 0 ]] && return 0
    $DISPATCH_HANDLED && return 0
    notify_slack "dispatcher_error" \
        "$(jq -n \
               --arg desc "Dispatcher exited unexpectedly (exit code $rc)" \
               --arg action "$LAST_ACTION" \
               '{error_description: $desc, last_action: $action}')"
}
trap _dispatcher_exit_hook EXIT

# ─── Utility: queue an event that needs PO action (issue #295) ───────────────
# decision_blocker, po_blocker, feature_closure_confirmation and
# epic_closure_approval are recorded in the notification state and delivered, retried and bounded by
# scripts/dispatcher-notify-retry.sh run, which the workflow runs on every
# cycle. A registration failure (storage and the direct Slack send both failed)
# never aborts the invoke loop, but it is recorded and the EXIT hook reports each
# lost event and makes the run exit 1 at its end (issue #352).

register_actionable_event() {
    local event_type="$1" issue_num="$2" since="$3" context_json="$4"
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    local args=(register --repo "$REPO" --event "$event_type" --issue "$issue_num"
                --since "$since" --context "$context_json")
    $DRY_RUN && args+=(--dry-run)
    if ! bash "$script_dir/dispatcher-notify-retry.sh" "${args[@]}"; then
        echo "$event_type #$issue_num" >> "$DISPATCH_REGISTER_FAILURES_FILE" 2>/dev/null || true
        echo "Error: could not register $event_type for #$issue_num; it will not be delivered" >&2
    fi
}

# blocker_next_step <command> <number> <where> <then> — the PO's next step for a
# Blocked Declaration (issue #606, Epic #566): prints the "Next step: ..." line
# rendered by the one shared source, `hpw next-step render`; no text is built
# here. Returns 1 and prints nothing when the source rejects a part, so a caller
# posts the blocker without the field rather than not posting it.
blocker_next_step() {
    local line
    if ! line=$("$HPW_BIN" next-step render --command "$1" --number "$2" --where "$3" --then "$4" 2>/dev/null) \
            || [[ "$line" != "Next step: "* ]]; then
        echo "Warning: could not render the next step for the blocker (command '$1', number '$2'); it is posted without one." >&2
        return 1
    fi
    printf '%s' "$line"
}

# register_po_blocker <issue> <title> <type> <unblocked-when> <state> [<cause>] [<next-step>]
# Queues the po_blocker event for the "## Blocked Declaration" that
# post_comment just posted (issue #359): a blocker only the PO can resolve.
# The event key uses that comment's created_at, so a later blocker on the same
# issue is a new event. Resolved by the PO's `/unblock` line or by closing the
# issue (scripts/dispatcher-notify-retry.sh). <next-step> is the declaration's
# "Next step:" line (issue #606); the event context carries it without the label
# as next_step, and scripts/slack-notify.sh shows it in the message.
register_po_blocker() {
    local issue_num="$1" title="$2" blocker_type="$3" unblocked_when="$4" state="$5" cause="${6:-}"
    local next_step="${7:-}"
    next_step="${next_step#Next step: }"
    register_actionable_event "po_blocker" "$issue_num" "$LAST_POSTED_AT" \
        "$(jq -nc --arg st "$title" --arg iu "https://github.com/$REPO/issues/$issue_num" \
                  --arg bt "$blocker_type" --arg uw "$unblocked_when" --arg state "$state" \
                  --arg cause "$cause" --arg ns "$next_step" \
                  '{story_title: $st, issue_url: $iu, blocker_type: $bt,
                    unblocked_when: $uw, state: $state, cause: $cause, next_step: $ns}')"
}

# Delivers queued actionable events before the script replaces itself with the
# run for the next story, whose sessions can take hours (issue #295). Never
# counts a failure toward the bound and never aborts; the workflow's retry step
# still runs once per cycle.
drain_actionable_events() {
    $DRY_RUN && return 0
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    bash "$script_dir/dispatcher-notify-retry.sh" run --repo "$REPO" --drain \
        || echo "Warning: could not deliver queued notifications before the next story" >&2
}

# ─── Utility: detect decision-type blocker and notify Slack (issue #179) ─────
# Called after an executor fails mid-cycle. Scans recent issue comments for a
# ## Blocked Declaration with Type: decision (posted by the executor). Fires
# decision_blocker Slack event only for decision-type blockers — conflict and
# dependency blockers (WIP, file overlap) do NOT trigger this notification.

check_and_notify_decision_blocker() {
    local issue_num="$1"
    local issue_title="$2"
    local blocker_json
    blocker_json=$(gh api "repos/$REPO/issues/$issue_num/comments?per_page=100" \
        | jq -c '[.[] | select(.body | (test("## Blocked Declaration") and test("Type: decision")))]
                  | last // empty' 2>/dev/null || true)
    [[ -z "$blocker_json" ]] && return 0
    register_decision_blocker_event "$issue_num" "$issue_title" "$blocker_json"
}

register_decision_blocker_event() {
    local issue_num="$1" issue_title="$2" blocker_json="$3"
    local blocker_body blocker_since
    blocker_body=$(jq -r '.body // ""' <<< "$blocker_json")
    blocker_since=$(jq -r '.created_at // ""' <<< "$blocker_json")
    local issue_url="https://github.com/$REPO/issues/$issue_num"
    register_actionable_event "decision_blocker" "$issue_num" "$blocker_since" \
        "$(decision_blocker_context "$blocker_body" "$issue_title" "$issue_url")"
}

# The story's latest decision blocker as one JSON object (the comment plus
# `unblocked` and `unblocked_at`). Whether it is open is decided by the one
# open-blocker rule, `hpw dispatcher session-blocker decide --type decision`
# (session_blocker.py, issue #649): a standalone `/unblock` line by the PO
# after it lifts it (docs/PROJECT-STATUS.md → Decision blockers). When the rule
# finds an open one, that is the comment printed; otherwise the newest trusted
# decision declaration is printed as unblocked, with the time of the PO's
# latest `/unblock` line after it. Prints nothing when the story has no
# decision blocker; returns 1 when the comments cannot be read or the rule
# cannot decide.
latest_decision_blocker_json() {
    local issue_num="$1" comments open
    comments=$(gh api --paginate "repos/$REPO/issues/$issue_num/comments?per_page=100" | jq -s 'add // []') || return 1
    open=$("$HPW_BIN" dispatcher session-blocker decide --type decision \
        --po-login "$DECISION_BLOCKER_PO_LOGIN" <<< "$comments") || return 1
    jq -c --arg login "$DECISION_BLOCKER_PO_LOGIN" --argjson open "$open" '
        (if $open.outcome == "open" then
            [.[] | select(.html_url == $open.url and .created_at == $open.created_at)] | last
         else
            [.[] | select((.body | (test("## Blocked Declaration") and test("Type: decision")))
                          and ((.user.login // "") == $login
                               or ((.author_association // "") | IN("OWNER","MEMBER","COLLABORATOR"))
                               or (.user.type // "") == "Bot"))] | last
         end) as $b
        | if $b == null then empty else
            ([.[] | select((.user.login // "") == $login
                           and .created_at > $b.created_at
                           and ((.body // "") | split("\n") | any(test("^\\s*/unblock\\s*$"))))]
              | map(.created_at) | max) as $u
            | $b + {unblocked: ($open.outcome != "open"), unblocked_at: ($u // "")}
          end' <<< "$comments"
}

# created_at of the story's latest decision blocker, empty when it has none.
decision_blocker_created_at() {
    latest_decision_blocker_json "$1" 2>/dev/null | jq -r '.created_at // empty' 2>/dev/null || true
}

# After a session that exited 0 (issue #357): the PO is told when the session
# left a decision blocker open (an Out of scope finding waits for the waiver).
# A lifted blocker (the PO's /unblock follows it) is not announced again; the
# event state de-duplicates a blocker already registered.
notify_open_decision_blocker() {
    local issue_num="$1" issue_title="$2" blocker_json
    blocker_json=$(latest_decision_blocker_json "$issue_num") || {
        echo "Warning: could not read the comments of #$issue_num to check for a decision blocker" >&2; return 0; }
    [[ -n "$blocker_json" ]] || return 0
    [[ "$(jq -r '.unblocked' <<< "$blocker_json")" == "true" ]] && return 0
    register_decision_blocker_event "$issue_num" "$issue_title" "$blocker_json"
}

# ─── Decision-blocker resume (issue #262, issue #478) ─────────────────────────
# The PO resolves a decision blocker with a standalone `/unblock` line. The
# dispatcher writes no board status for it: the facts (`hpw dispatcher facts`)
# and the in-flight rule read the `/unblock` line, so the scheduler may pick
# the story again on the next run, and the board writer shows its status.

DECISION_BLOCKER_PO_LOGIN="LauraMardones"

# ─── Utility: notify Slack on feature/epic closure after a story completes ───
# Uses the BOARD_DATA snapshot from the start of the run. Treats every story
# finished in this run (FINISHED_ISSUES) as Done regardless of the snapshot:
# the dispatcher writes no "Done" (issue #478), the board writer shows it only
# after the invoke step. Sends
# feature_closure_confirmation when all feature stories are Done, then sends
# epic_closure_approval when all features in the epic are also Done. The standing
# catch-all Feature and Epic never close (issue #550): neither notification is
# registered for them. Their numbers come from `hpw dispatcher catch-all numbers`
# (src/headless_pr_workflow/catch_all.py), never from a literal here. When that
# call fails or prints something else, no closure notification is registered
# for the story, one `Error:` line names the failure and the run continues.

FINISHED_ISSUES="${FINISHED_ISSUES:-}"

notify_closure_if_complete() {
    local completed_story_num="$1" finished_json catch_all_json catch_all_epic catch_all_feature
    [[ " ${FINISHED_ISSUES:-} " == *" $completed_story_num "* ]] \
        || FINISHED_ISSUES="${FINISHED_ISSUES:+$FINISHED_ISSUES }$completed_story_num"
    export FINISHED_ISSUES
    finished_json=$(jq -cn --arg s "$FINISHED_ISSUES" '$s | split(" ") | map(select(length > 0) | tonumber)')

    # ── Feature closure ──────────────────────────────────────────────────────
    local feature_num
    feature_num=$(echo "$TARGET_BODY" \
        | sed -n 's/.*Feature group: #\([0-9][0-9]*\).*/\1/p' | head -1)
    [[ -z "$feature_num" ]] && return 0

    if $DRY_RUN; then
        echo "[DRY RUN] Would check feature #$feature_num closure after #$completed_story_num Done"
        return 0
    fi

    if ! catch_all_json=$("$HPW_BIN" dispatcher catch-all numbers 2>/dev/null) \
        || ! catch_all_epic=$(jq -er 'select(type == "object" and (keys | sort) == ["epic", "feature"] and (.epic | type) == "number" and (.feature | type) == "number") | .epic' <<< "$catch_all_json" 2>/dev/null) \
        || ! catch_all_feature=$(jq -er '.feature' <<< "$catch_all_json" 2>/dev/null); then
        echo "Error: cannot read the catch-all numbers (hpw dispatcher catch-all numbers failed or printed no {epic, feature} JSON): no closure notification for #$completed_story_num." >&2
        return 0
    fi

    local feature_total feature_done
    feature_total=$(echo "$BOARD_DATA" | jq \
        --arg fn "$feature_num" \
        '[.data.repository.projectsV2.nodes[0].items.nodes[]
          | select(
              (.content | type) == "object" and
              (.content.number != null) and
              ((.content.body // "") | test("Feature group: #" + $fn + "([^0-9]|$)"))
            )] | length')

    [[ -z "$feature_total" || "$feature_total" -eq 0 ]] && return 0

    # Count Done stories; treat the stories finished in this run as Done even if the snapshot is stale
    feature_done=$(echo "$BOARD_DATA" | jq \
        --arg fn "$feature_num" \
        --argjson done "$finished_json" \
        '[.data.repository.projectsV2.nodes[0].items.nodes[]
          | select(
              (.content | type) == "object" and
              (.content.number != null) and
              ((.content.body // "") | test("Feature group: #" + $fn + "([^0-9]|$)")) and
              (
                (.content.number | IN($done[])) or
                ([.fieldValues.nodes[]
                  | select((.field.name? // "") == "Status" and (.name? // "") == "Done")
                ] | length > 0)
              )
            )] | length')

    [[ -z "$feature_done" || "$feature_done" -lt "$feature_total" ]] && return 0

    # All stories in the feature are Done — notify feature closure confirmation
    if [[ "$feature_num" == "$catch_all_feature" ]]; then
        echo "Feature #$feature_num is the standing catch-all Feature: no feature_closure_confirmation."
    else
        local feature_title feature_url
        feature_title=$(gh api "repos/$REPO/issues/$feature_num" --jq '.title' 2>/dev/null \
                        || echo "Feature #$feature_num")
        feature_url="https://github.com/$REPO/issues/$feature_num"
        echo "Feature #$feature_num: all $feature_total stories Done. Queuing Slack notification (feature_closure_confirmation)."
        register_actionable_event "feature_closure_confirmation" "$feature_num" "" \
            "$(jq -n \
                   --arg ft "$feature_title" \
                   --arg su "$feature_url" \
                   '{feature_title: $ft, summary_url: $su}')"
    fi

    # ── Epic closure ─────────────────────────────────────────────────────────
    local feature_body epic_num
    feature_body=$(gh api "repos/$REPO/issues/$feature_num" --jq '.body // ""' 2>/dev/null \
                   || echo "")
    epic_num=$(echo "$feature_body" \
        | sed -n 's/.*Parent epic: #\([0-9][0-9]*\).*/\1/p' | head -1)
    [[ -z "$epic_num" ]] && return 0
    if [[ "$epic_num" == "$catch_all_epic" ]]; then
        echo "Epic #$epic_num is the standing catch-all Epic: no epic_closure_approval."
        return 0
    fi

    # Collect all features in the epic from the board (features reference epic via body)
    local epic_feature_nums
    epic_feature_nums=$(echo "$BOARD_DATA" | jq -r \
        --arg en "$epic_num" \
        '.data.repository.projectsV2.nodes[0].items.nodes[]
          | select(
              (.content | type) == "object" and
              (.content.number != null) and
              ((.content.body // "") | test("Parent epic: #" + $en + "([^0-9]|$)"))
            )
          | .content.number')
    [[ -z "$epic_feature_nums" ]] && return 0

    # Verify all features' stories on the board are Done
    local all_features_done=true
    while IFS= read -r fn; do
        local ftotal fdone
        ftotal=$(echo "$BOARD_DATA" | jq \
            --arg fn "$fn" \
            '[.data.repository.projectsV2.nodes[0].items.nodes[]
              | select(
                  (.content | type) == "object" and
                  (.content.number != null) and
                  ((.content.body // "") | test("Feature group: #" + $fn + "([^0-9]|$)"))
                )] | length')
        fdone=$(echo "$BOARD_DATA" | jq \
            --arg fn "$fn" \
            --argjson done "$finished_json" \
            '[.data.repository.projectsV2.nodes[0].items.nodes[]
              | select(
                  (.content | type) == "object" and
                  (.content.number != null) and
                  ((.content.body // "") | test("Feature group: #" + $fn + "([^0-9]|$)")) and
                  (
                    (.content.number | IN($done[])) or
                    ([.fieldValues.nodes[]
                      | select((.field.name? // "") == "Status" and (.name? // "") == "Done")
                    ] | length > 0)
                  )
                )] | length')
        if [[ -n "$ftotal" && "$ftotal" -gt 0 && "$fdone" -lt "$ftotal" ]]; then
            all_features_done=false
            break
        fi
    done <<< "$epic_feature_nums"

    $all_features_done || return 0

    # All features' stories are Done — notify epic closure approval
    local epic_title epic_url
    epic_title=$(gh api "repos/$REPO/issues/$epic_num" --jq '.title' 2>/dev/null \
                 || echo "Epic #$epic_num")
    epic_url="https://github.com/$REPO/issues/$epic_num"
    echo "Epic #$epic_num: all features complete. Queuing Slack notification (epic_closure_approval)."
    register_actionable_event "epic_closure_approval" "$epic_num" "" \
        "$(jq -n \
               --arg et "$epic_title" \
               --arg su "$epic_url" \
               '{epic_title: $et, summary_url: $su}')"
}

# ─── Utility: post a conflict blocker on the target issue and exit 1 ─────────

post_conflict_blocker() {
    local issue_num="$1"
    local issue_title="$2"
    local unblocked_when="$3"
    local body next_step
    # WIP limit or file overlap: the scheduler starts the story again by itself;
    # a manual run is the PO's choice (issue #606).
    next_step=$(blocker_next_step "/implement" "$issue_num" "Claude Code or Codex" \
        "the story starts once the stated condition holds") || next_step=""
    body="## Blocked Declaration
Type: conflict
Declared by: $DECLARED_BY
Blocks: #$issue_num — $issue_title
Unblocked when: $unblocked_when
Owner: PO (@LauraMardones)
State of in-progress work: none"
    [[ -n "$next_step" ]] && body+=$'\n'"$next_step"
    echo "BLOCKED: posting conflict blocker on #$issue_num"
    post_comment "$issue_num" "$body"
    DISPATCH_HANDLED=true
    exit 1
}

# The dispatcher writes no board status (issue #478): the workflow step
# "Write the board status" runs `hpw dispatcher status sync`, the board's only
# writer, once per enabled run after this script.

# ─── Utility: post a mid-cycle blocker comment (reuses Blocked Declaration format) ──

post_mid_cycle_blocker() {
    local issue_num="$1"
    local issue_title="$2"
    local failed_command="$3"
    # Optional hidden marker (issue #293): records the PR head a resumable step
    # was tried on, so a later run does not repeat it on the same head.
    local marker="${4:-}"
    # Optional cause and unblock condition (issue #381): the generic text stays
    # the default; a caller that knows the cause names it instead.
    local reason="${5:-}"
    local unblocked_when="${6:-/$failed_command completes successfully for #$issue_num with exit code 0}"
    # Optional state text (issue #502); the default stays the failure text.
    local state="${7:-execution loop halted after /$failed_command failed; board reflects last successful state}"
    # Optional next-step parts (issue #606): command, number, where, outcome. The
    # default is the failed command on the issue, then the PO's /unblock reply.
    local ns_command="${8:-/$failed_command}" ns_number="${9:-$issue_num}"
    local ns_where="${10:-Claude Code or Codex}"
    local ns_then="${11:-the PO replies /unblock on #$issue_num and the dispatcher resumes the story}"
    local body next_step
    next_step=$(blocker_next_step "$ns_command" "$ns_number" "$ns_where" "$ns_then") || next_step=""
    body="## Blocked Declaration
Type: external
Declared by: $DECLARED_BY
Blocks: #$issue_num — $issue_title
Unblocked when: $unblocked_when
Owner: PO (@LauraMardones)
State of in-progress work: $state"
    [[ -n "$next_step" ]] && body+=$'\n'"$next_step"
    [[ -n "$reason" ]] && body+=$'\n'"Cause: $reason"
    [[ -n "$marker" ]] && body+=$'\n\n'"$marker"
    echo "MID-CYCLE FAILURE: posting blocker on #$issue_num (/$failed_command failed)"
    post_comment "$issue_num" "$body" || return 1
    register_po_blocker "$issue_num" "$issue_title" "external" "$unblocked_when" "$state" "$reason" "$next_step"
}

# ─── Utility: the failure stop (issue #503) ──────────────────────────────────
# After FAILED_SESSIONS_STOP_THRESHOLD failed model sessions within 24 hours
# the dispatcher starts no new session until the PO posts a standalone
# `/unblock` line on the issue whose comment carries the failure-stop marker.
# The record and the stop are hidden markers in the failure blocker comments of
# the dispatcher's own account (`hpw dispatcher failure-stop`, never the runner
# cache), so a lost cache neither lifts the stop nor resets the count.
# check_failure_stop <step> runs first in invoke_executor_command() and once
# before the resume pass and the scheduler:
#   clear      — return 0; this process does not read again until a failure
#                is recorded.
#   holds      — [FAILURE STOP]; no session starts; exit 0.
#   invalid    — [FAILURE STOP ERROR] (unset, empty or invalid threshold);
#                fail the job without a dispatcher_error Slack message.
#   unreadable — [FAILURE STOP ERROR] naming the cause; nothing starts (fail
#                closed); fail the job without a dispatcher_error message.

FAILURE_STOP_CLEAR=false
FAILURE_STOP_JSON=""

failure_stop_block() {
    local rc=0
    FAILURE_STOP_JSON=$(DISPATCHER_LOGIN="${DISPATCHER_LOGIN:-}" \
        DECISION_BLOCKER_PO_LOGIN="${DECISION_BLOCKER_PO_LOGIN:-}" \
        FAILED_SESSIONS_STOP_THRESHOLD="${FAILED_SESSIONS_STOP_THRESHOLD-}" \
        "$HPW_BIN" dispatcher failure-stop "$@" --repo "$REPO") || rc=$?
    return "$rc"
}

check_failure_stop() {
    local step="$1" before="before /$1" rc=0 error
    [[ -n "$step" ]] || before="before this run"
    if $DRY_RUN; then
        echo "[DRY RUN] Would check failure stop $before"
        return 0
    fi
    $FAILURE_STOP_CLEAR && return 0
    failure_stop_block check || rc=$?
    error=$(jq -r '.error // empty' <<< "$FAILURE_STOP_JSON" 2>/dev/null || true)
    case "$rc" in
        0)
            FAILURE_STOP_CLEAR=true
            echo "[FAILURE STOP] clear: $(jq -r '"\(.count) of \(.threshold) failed sessions in the last \(.window_hours) hours"' <<< "$FAILURE_STOP_JSON")"
            return 0 ;;
        1)
            LAST_ACTION="failure stop check $before"
            echo "[FAILURE STOP] holds: $(jq -r '"\(.count) failed sessions reached the threshold \(.threshold) within \(.window_hours) hours; no session starts. The PO restarts the dispatcher with a standalone /unblock line on #\(.stop_issue) (\(.stop_url // "the failure-stop comment"))"' <<< "$FAILURE_STOP_JSON")"
            DISPATCH_HANDLED=true
            exit 0 ;;
        2)
            echo "[FAILURE STOP ERROR] ${error:-FAILED_SESSIONS_STOP_THRESHOLD is not a whole number of one or more} — starting nothing" >&2 ;;
        *)
            echo "[FAILURE STOP ERROR] the failure markers could not be read (${error:-hpw dispatcher failure-stop exited $rc}) — starting nothing" >&2 ;;
    esac
    LAST_ACTION="failure stop check $before"
    DISPATCH_HANDLED=true
    exit 1
}

# record_failed_session <issue> <step> — called for a failed model session
# (invoke_executor_command() returned non-zero and not CLAUDE_LIMIT_STOP_RC, or
# an /implement that ended with no PR and no open Blocked Declaration). Leaves
# the markers for the failure blocker comment in FAILED_SESSION_MARKER and sets
# FAILURE_STOP_REACHED when this failure records the stop. A record that cannot
# be read still carries the session-failed marker, so the next failure counts it.
FAILED_SESSION_MARKER=""
FAILURE_STOP_REACHED=false
FAILURE_STOP_RECORD_JSON=""

failure_run_url() {
    echo "${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-$REPO}/actions/runs/${GITHUB_RUN_ID:-local}"
}

record_failed_session() {
    local issue="$1" step="$2" rc=0
    FAILED_SESSION_MARKER="" FAILURE_STOP_REACHED=false FAILURE_STOP_RECORD_JSON=""
    $DRY_RUN && return 0
    FAILURE_STOP_CLEAR=false
    failure_stop_block record --issue "$issue" --step "$step" --run-url "$(failure_run_url)" || rc=$?
    FAILURE_STOP_RECORD_JSON="$FAILURE_STOP_JSON"
    FAILED_SESSION_MARKER=$(jq -r '.marker // empty' <<< "$FAILURE_STOP_JSON" 2>/dev/null || true)
    if [[ $rc -ne 0 ]]; then
        echo "[FAILURE STOP ERROR] could not count the failed /$step for #$issue ($(jq -r '.error // empty' <<< "$FAILURE_STOP_JSON" 2>/dev/null || echo "exit $rc")); the next failure counts it" >&2
        return 0
    fi
    [[ "$(jq -r '.reached' <<< "$FAILURE_STOP_JSON" 2>/dev/null)" == true ]] && FAILURE_STOP_REACHED=true
    echo "[FAILURE STOP] recorded the failed /$step for #$issue: $(jq -r '"\(.count) of \(.threshold) in the last \(.window_hours) hours"' <<< "$FAILURE_STOP_JSON")"
}

# notify_failure_stop <issue> — after the comment with the failure-stop marker
# is posted: one failure_stop event through the #295 queue, keyed by that
# comment's created_at, resolved by the PO's /unblock on the issue.
notify_failure_stop() {
    local issue="$1" next_step
    $FAILURE_STOP_REACHED || return 0
    echo "[FAILURE STOP] stop recorded on #$issue: no new session starts until the PO posts a standalone /unblock line there"
    # The PO's next step comes from the one shared source (issue #606); with no
    # rendered line the message keeps a plain restart sentence.
    next_step=$(blocker_next_step "/unblock" "$issue" "a reply on GitHub" \
        "the dispatcher starts sessions again on its next run") || next_step=""
    register_actionable_event "failure_stop" "$issue" "$LAST_POSTED_AT" \
        "$(jq -c --arg iu "https://github.com/$REPO/issues/$issue" --arg n "$issue" --arg ns "$next_step" \
                  --arg su "https://github.com/$REPO/settings/variables/actions" --arg repo "$REPO" \
                  '{threshold, window_hours, settings_url: $su, issue_url: $iu,
                    sessions: [(.sessions // [])[] | . + {issue_url: ("https://github.com/" + $repo + "/issues/" + (.issue | tostring))}],
                    restart: ("Fix the cause first. "
                              + (if $ns != "" then $ns else "Post a standalone /unblock line on #" + $n + "." end)
                              + " " + $iu)}' \
              <<< "$FAILURE_STOP_RECORD_JSON")"
}

# post_failed_session_blocker <issue> <title> <step> [<marker> [<reason> [<unblocked-when>]]]
# The failure blocker of post_mid_cycle_blocker with the failure-stop markers added.
post_failed_session_blocker() {
    local issue="$1" title="$2" step="$3" marker="${4:-}"
    record_failed_session "$issue" "$step"
    if [[ -n "$FAILED_SESSION_MARKER" && -n "$marker" ]]; then
        marker+=$'\n'"$FAILED_SESSION_MARKER"
    elif [[ -n "$FAILED_SESSION_MARKER" ]]; then
        marker="$FAILED_SESSION_MARKER"
    fi
    # Arguments 5 and later (reason, unblock condition, state, next-step parts)
    # pass through unchanged to post_mid_cycle_blocker.
    post_mid_cycle_blocker "$issue" "$title" "$step" "$marker" "${@:5}" || return 1
    notify_failure_stop "$issue"
}

# pr_conflicts_with_main <pr> — 0 only when GitHub reports the PR as conflicting
# (mergeable == false or mergeable_state == "dirty"). A clean PR, an unknown
# mergeability (null, still being computed) and a failed read all return 1, so
# the caller keeps the generic blocker; none of them is read as a conflict
# (issue #381). The PR list has no mergeable fields, so the PR is read alone.
pr_conflicts_with_main() {
    local pr_number="$1" detail
    detail=$(gh api "repos/$REPO/pulls/$pr_number" 2>/dev/null) || return 1
    jq -e '(.mergeable == false) or (.mergeable_state == "dirty")' <<< "$detail" >/dev/null 2>&1
}

# pr_mergeability <pr> — prints "conflicting" (the pr_conflicts_with_main test),
# "unknown" (mergeable == null: GitHub has not computed it yet) or "clean".
# Returns 1 and prints nothing when the PR cannot be read (issue #409).
pr_mergeability() {
    local pr_number="$1" detail
    detail=$(gh api "repos/$REPO/pulls/$pr_number" 2>/dev/null) || return 1
    jq -er 'if (.mergeable == false) or (.mergeable_state == "dirty") then "conflicting"
            elif .mergeable == null then "unknown"
            else "clean" end' <<< "$detail" 2>/dev/null
}

# ─── Utility: "posted once" markers for the resume entries (issue #293) ──────
# The resume entries run on every poll, so each bound is recorded on the story
# as a hidden marker in the blocker comment. Nothing is remembered on the
# runner. A marker holds until the PO posts a standalone `/unblock` line after
# it (the resolving-comment rule of issue #262); a marker that names a PR head
# also stops holding when the PR gets a new head, because the new marker text
# differs.

dispatcher_marker() {
    echo "<!-- hpw:dispatcher $* -->"
}

# Markers are honoured only on comments written by the dispatcher's own
# account (the login behind GH_TOKEN). Anyone can comment on a public
# repository, and a forged marker must neither stop a fix round nor make the
# dispatcher write a board status. The rule lives in Block 2 of ADR-014
# (`hpw dispatcher marker`, issue #433); the functions below are its shims.
# marker_block <operation> <args...> runs the block and leaves its one JSON
# line in MARKER_JSON; its exit code is the block's (`holds`: 0 holds, 1 does
# not hold, 3 unreadable; `list`/`whoami`: 0 or 3; 2 invalid arguments).

MARKER_JSON=""

marker_block() {
    local rc=0
    MARKER_JSON=$(DISPATCHER_LOGIN="${DISPATCHER_LOGIN:-}" \
        CODEX_BOOKKEEPING_LOGIN="${CODEX_BOOKKEEPING_LOGIN:-}" \
        DECISION_BLOCKER_PO_LOGIN="${DECISION_BLOCKER_PO_LOGIN:-}" \
        "$HPW_BIN" dispatcher marker "$@" --repo "$REPO") || rc=$?
    return "$rc"
}

DISPATCHER_LOGIN="${DISPATCHER_LOGIN:-}"
# The logins whose dispatcher markers count, comma-separated (issue #666): the
# dispatcher's own, the App's and the PROJECT_TOKEN account's, so a marker
# written before the dispatch job moved to the App still counts.
DISPATCHER_MARKER_LOGINS="${DISPATCHER_MARKER_LOGINS:-}"
resolve_dispatcher_login() {
    if [[ -z "$DISPATCHER_LOGIN" ]]; then
        marker_block whoami || return 1
        DISPATCHER_LOGIN=$(jq -r '.dispatcher // empty' <<< "$MARKER_JSON" 2>/dev/null || true)
        DISPATCHER_MARKER_LOGINS=$(jq -r '.trusted // .dispatcher // empty' <<< "$MARKER_JSON" 2>/dev/null || true)
    fi
    [[ -n "$DISPATCHER_LOGIN" ]] || return 1
    # A login set by the workflow: no whoami call; the App's login and the bookkeeping account count too.
    [[ -n "${DISPATCHER_MARKER_LOGINS:-}" ]] || DISPATCHER_MARKER_LOGINS=$(jq -rn --arg d "$DISPATCHER_LOGIN" --arg b "${CODEX_BOOKKEEPING_LOGIN:-}"         '[$d, "hpw-automation[bot]", $b] | map(select(. != "")) | unique_by(.) | join(",")' 2>/dev/null) || return 1
    [[ -n "${DISPATCHER_MARKER_LOGINS:-}" ]]
}

# marker_holds <issue> <marker> <on-read-error> [<cancel-marker>]
# 0 when the newest dispatcher comment carrying <marker> has no later PO
# `/unblock` line and no later dispatcher comment carrying <cancel-marker>;
# 1 when there is no such comment or it was unblocked or cancelled. <marker>
# is matched as a substring, so a caller may pass a prefix. <on-read-error>
# (0 or 1, mandatory) is the answer when the login or the comments cannot be
# read: a caller that stops when the marker holds passes 0, so an API error
# never starts a session or posts a second blocker; a caller that acts when
# the marker holds passes 1, so a failed read does nothing instead.
marker_holds() {
    local issue_num="$1" marker="$2" on_read_error="${3:-}" cancel_marker="${4:-}" rc=0 cancel=()
    if [[ "$on_read_error" != "0" && "$on_read_error" != "1" ]]; then
        echo "marker_holds: <on-read-error> (0 or 1) is required" >&2
        return 2
    fi
    [[ -n "$cancel_marker" ]] && cancel=(--cancel="$cancel_marker")
    marker_block holds --number "$issue_num" --marker="$marker" ${cancel[@]+"${cancel[@]}"} || rc=$?
    case "$rc" in
        0) return 0 ;;
        1) return 1 ;;
        *) echo "Warning: could not read the markers on #$issue_num ($(jq -r '.error // "unreadable"' <<< "$MARKER_JSON" 2>/dev/null)); treating them as $([[ "$on_read_error" == 0 ]] && echo held || echo absent)." >&2
           return "$on_read_error" ;;
    esac
}

# post_blocker_once <issue> <title> <type> <marker> <unblocked-when> <state>
#     <next-step-command> <next-step-number> <next-step-where> <next-step-then>
# The four next-step parts are rendered by blocker_next_step (issue #606).
post_blocker_once() {
    local issue_num="$1" issue_title="$2" blocker_type="$3" marker="$4" unblocked_when="$5" state="$6"
    local next_step
    if marker_holds "$issue_num" "$marker" 0; then
        return 0
    fi
    next_step=$(blocker_next_step "${7:-}" "${8:-}" "${9:-}" "${10:-}") || next_step=""
    echo "BLOCKED: posting $blocker_type blocker on #$issue_num"
    post_comment "$issue_num" "## Blocked Declaration
Type: $blocker_type
Declared by: $DECLARED_BY
Blocks: #$issue_num — $issue_title
Unblocked when: $unblocked_when
Owner: PO (@LauraMardones)
State of in-progress work: $state${next_step:+
$next_step}

$marker" || return 1
    register_po_blocker "$issue_num" "$issue_title" "$blocker_type" "$unblocked_when" "$state" "" "$next_step"
}

# ─── Utility: retry a required comment that could not be written (#348) ──────
# The merge-owner marker, the merge confirmation and the cleanup closing
# summary are durable evidence. When a write of one fails, the writer leaves an
# evidence-pending comment (scripts/lib/evidence-pending.sh) whose hidden
# payload is the exact text. evidence_retry posts that text once, on a later
# run, and counts the runs that failed on hidden markers on the story, never on
# the runner: after EVIDENCE_RETRY_MAX failed runs it posts one blocker (which queues one
# po_blocker event, no dispatcher_error), and stops retrying until the PO posts `/unblock`.
# Every marker is honoured only on a comment of the dispatcher's own account.

EVIDENCE_RETRY_MAX="${EVIDENCE_RETRY_MAX:-3}"

evidence_failed_marker() {
    dispatcher_marker "action=evidence-retry-failed item=$1 ref=$2"
}

evidence_gave_up_marker() {
    dispatcher_marker "action=evidence-gave-up item=$1 ref=$2"
}

# bot_comments_json <issue-or-pr> — the comments of the dispatcher's own account
# as one JSON array (`id`, `created_at`, `body`); fails when they cannot be read.
bot_comments_json() {
    marker_block list --number "$1" || return 1
    jq -c '.comments' <<< "$MARKER_JSON"
}

# marker_list_json <issue-or-pr> <marker> [<author>] — the comments of the
# account <author> (dispatcher by default, or bookkeeping) that carry <marker>,
# as one JSON array; fails when they cannot be read.
marker_list_json() {
    marker_block list --number "$1" --marker="$2" --author "${3:-dispatcher}" || return 1
    jq -c '.comments' <<< "$MARKER_JSON"
}

# bookkeeping_fix_marker_init — the marker the codex-review-bookkeeping job
# writes when it records findings (action=move-in-implementation; the recognizer
# lives in review_policy.py). Read only through marker_list_json --author bookkeeping.
bookkeeping_fix_marker_init() {
    BOOKKEEPING_FIX_MARKER="<!-- hpw:codex-review-bookkeeping action=move-in-implementation head="
}
bookkeeping_fix_marker_init

# evidence_failure_count <story> <item> <ref> — failed runs recorded since the
# last give-up marker for the item.
evidence_failure_count() {
    local story="$1" item="$2" ref="$3" own
    own=$(bot_comments_json "$story") || { echo 0; return 0; }
    jq -r --arg failed "$(evidence_failed_marker "$item" "$ref")" \
          --arg gave "$(evidence_gave_up_marker "$item" "$ref")" '
        ([.[] | select((.body // "") | contains($gave)) | .created_at] | max // "") as $since
        | [.[] | select(((.body // "") | contains($failed)) and .created_at > $since)] | length' <<< "$own"
}

# pr_merged_at <pr> — the merged_at of the PR; empty when it cannot be read.
pr_merged_at() {
    gh api "repos/$REPO/pulls/$1" --jq '.merged_at // empty' 2>/dev/null || true
}

# ─── Utility: alert when the story cannot be written at all (#372) ───────────
# #348 counts failed runs with marker comments on the story. When the story's
# comments cannot be written those markers fail too, nothing is counted and the
# PO hears nothing. Then the alert is timed from a GitHub timestamp instead: the
# item has been missing for EVIDENCE_UNWRITABLE_MINUTES or more. The one-time
# "already alerted" is kept in the notification state (the event key holds the
# item), and the state only decides whether to send the alert, never a merge or
# cleanup decision.

EVIDENCE_UNWRITABLE_MINUTES="${EVIDENCE_UNWRITABLE_MINUTES:-15}"

# evidence_unwritable_alert <story> <title> <item> <ref> <target> <since> <kind> [<text>]
# <since> is the created_at of the dispatcher's evidence-pending comment, or the
# PR's merged_at. <kind> says how the notification state tells the evidence is
# posted: payload (the exact <text> on <target>), merge-gate (the `Merge gate:`
# line on the PR) or cleanup-summary (the `Command: cleanup` summary on the story).
evidence_unwritable_alert() {
    local story="$1" title="$2" item="$3" ref="$4" target="$5" since="$6" kind="$7" text="${8:-}"
    local since_ts now_ts minutes
    if [[ -z "$since" ]]; then
        echo "Warning: the start of the missing $item evidence on #$target is unknown; no PO alert in this run." >&2
        return 0
    fi
    since_ts=$(iso_to_ts "$since")
    now_ts=$(date -u +%s)
    [[ "$since_ts" -gt 0 ]] || return 0
    minutes=$(( (now_ts - since_ts) / 60 ))
    [[ $minutes -ge $EVIDENCE_UNWRITABLE_MINUTES ]] || return 0
    echo "${LOG_PREFIX}[RESUME SKIP] #$story: the $item evidence on #$target has been missing for $minutes min and the story cannot be written; PO alert queued"
    register_actionable_event "evidence_unwritable" "$story" "$since:$item:$ref" \
        "$(jq -nc --arg st "$title" --arg sn "$story" --arg iu "https://github.com/$REPO/issues/$story" \
                  --arg item "$item" --arg ref "$ref" --arg tn "$target" \
                  --arg tu "https://github.com/$REPO/issues/$target" --argjson min "$minutes" \
                  --arg kind "$kind" --arg text "$text" --arg gave "$(evidence_gave_up_marker "$item" "$ref")" \
                  '{story_title: $st, story_number: $sn, issue_url: $iu, item: $item, ref: $ref,
                    target_number: $tn, target_url: $tu, minutes: $min, has_pending_text: ($text != ""),
                    resolve_kind: $kind, resolve_text: $text, gave_up_marker: $gave}')"
}

# evidence_record_failure <story> <title> <item> <ref> <what> [<target> <since> <kind> [<text>]]
# Records one failed run. Returns 1 while retries remain, 2 when this run is the
# last one. With the optional arguments, a failed write of the marker or of the
# give-up blocker on the story also checks the unwritable-story alert (#372).
evidence_record_failure() {
    local story="$1" title="$2" item="$3" ref="$4" what="$5" count run unwritable=false
    count=$(evidence_failure_count "$story" "$item" "$ref")
    run=$(( count + 1 ))
    post_comment "$story" "Dispatcher: $what could not be written to GitHub (failed run $run of $EVIDENCE_RETRY_MAX). It is retried on the next run.

$(evidence_failed_marker "$item" "$ref")" || unwritable=true
    if [[ $run -ge $EVIDENCE_RETRY_MAX ]] && ! marker_holds "$story" "$(evidence_gave_up_marker "$item" "$ref")" 0; then
        post_blocker_once "$story" "$title" "external" "$(evidence_gave_up_marker "$item" "$ref")" \
            "the evidence ($what) is posted by hand, then the PO posts /unblock" \
            "the dispatcher failed $EVIDENCE_RETRY_MAX runs in a row to write $what; no further retry until /unblock. The text is in the evidence-pending comment ($item) on the PR or issue." \
            "/unblock" "$story" "a reply on GitHub" \
            "the dispatcher continues; the PO first posts the evidence ($item) by hand on the PR or issue" \
            || unwritable=true
    fi
    if $unwritable && [[ $# -ge 8 ]]; then
        evidence_unwritable_alert "$story" "$title" "$item" "$ref" "$6" "$7" "$8" "${9:-}"
    fi
    [[ $run -lt $EVIDENCE_RETRY_MAX ]] && return 1
    return 2
}

# evidence_retry <target> <item> <ref> <story> <title> [<expected-head>]
# Posts the pending evidence of <item> on <target> (a PR or an issue) once,
# through `hpw dispatcher write retry-pending` (issue #432), which also counts a
# failed run on the story. This shim keeps the return codes and log lines:
#   0  nothing is pending, it is stale, or the evidence is posted (now or earlier)
#   1  still missing: this run's write failed, or a read failed; retries remain
#   2  still missing and retrying has stopped (blocker posted, or /unblock needed)
# With <expected-head>, evidence recorded for another head is never posted.
# The give-up blocker is posted here, through post_blocker_once (#433 moves it).
evidence_retry() {
    local target="$1" item="$2" ref="$3" story="$4" title="$5" expected_head="${6:-}"
    local rc=0 result reason head error payload pending_at recorded args unwritable=false
    args=(retry-pending --target "$target" --item "$item" --ref "$ref" --story "$story")
    [[ -n "$expected_head" ]] && args+=(--expected-head "$expected_head")
    dispatcher_write "${args[@]}" || rc=$?
    # Read every field now: post_blocker_once below writes through the block too,
    # which replaces WRITE_JSON.
    result=$(write_field result)
    reason=$(write_field reason)
    head=$(write_field head)
    error=$(write_field error)
    payload=$(write_field payload)
    pending_at=$(write_field pending_at)
    recorded=$(write_field failure_recorded)
    # The block tried to post the text in this run.
    if [[ "$reason" == now || "$reason" == write-failed || "$reason" == limit ]]; then
        echo "${LOG_PREFIX}[RESUME] #$story: posting the missing $item evidence on #$target"
    fi
    case "$result" in
        none)
            case "$reason" in
                malformed)   echo "${LOG_PREFIX}[RESUME SKIP] #$story: the $item evidence-pending comment on #$target is malformed; ignored" >&2 ;;
                undecodable) echo "${LOG_PREFIX}[RESUME SKIP] #$story: the $item evidence payload on #$target could not be decoded; ignored" >&2 ;;
            esac
            return 0 ;;
        stale)
            echo "${LOG_PREFIX}[RESUME SKIP] #$story: the $item evidence on #$target is for head ${head:0:7}, not ${expected_head:0:7}; not posted"
            return 0 ;;
        posted)
            return 0 ;;
        dry-run)
            echo "${LOG_PREFIX}[RESUME] #$story: posting the missing $item evidence on #$target"
            echo "[DRY RUN] Would post comment on #$target:"
            write_field payload | sed 's/^/  /'
            return 0 ;;
        missing)
            if [[ "$reason" == unreadable ]]; then
                echo "Warning: could not read the comments on #$target; the $item evidence is not retried in this run." >&2
                return 1
            fi
            echo "Warning: the $item evidence on #$target could not be posted; retried on the next run." >&2
            [[ "$recorded" == true ]] || unwritable=true ;;
        gave-up)
            if [[ "$reason" == stopped ]]; then
                echo "${LOG_PREFIX}[RESUME SKIP] #$story: the $item evidence on #$target is still missing; retrying stopped after $EVIDENCE_RETRY_MAX runs, waiting for a PO /unblock line"
                return 2
            fi
            echo "Warning: the $item evidence on #$target could not be posted; retrying stops after $EVIDENCE_RETRY_MAX runs." >&2
            [[ "$recorded" == true ]] || unwritable=true
            post_blocker_once "$story" "$title" "external" "$(evidence_gave_up_marker "$item" "$ref")" \
                "the evidence (the $item evidence on #$target) is posted by hand, then the PO posts /unblock" \
                "the dispatcher failed $EVIDENCE_RETRY_MAX runs in a row to write the $item evidence on #$target; no further retry until /unblock. The text is in the evidence-pending comment ($item) on the PR or issue." \
                "/unblock" "$story" "a reply on GitHub" \
                "the dispatcher continues; the PO first posts the $item evidence by hand on #$target" \
                || unwritable=true ;;
        *)
            echo "Warning: the $item evidence on #$target could not be retried ($error); retried on the next run." >&2
            return 1 ;;
    esac
    if $unwritable; then
        evidence_unwritable_alert "$story" "$title" "$item" "$ref" "$target" "$pending_at" payload "$payload"
    fi
    [[ "$result" == gave-up ]] && return 2
    return 1
}

# The cleanup closing summary is written on a story that is already Done, so no
# board state leads back to it. When only its pending copy is on the story, the
# story also carries this label; one listing of the label finds every such
# story, however old. The label is only an index: what is posted is still read
# from the dispatcher's own evidence-pending comment.
EVIDENCE_PENDING_LABEL="evidence:pending"
EVIDENCE_PENDING_LABEL_PATH="evidence%3Apending"

# label_pending_cleanup <issue> — 0 when the story now carries the label. The
# block creates the label first when the repository does not have it yet.
label_pending_cleanup() {
    if $DRY_RUN; then
        echo "[DRY RUN] Would add the $EVIDENCE_PENDING_LABEL label to #$1"
    fi
    dispatcher_write label --number "$1" --add "$EVIDENCE_PENDING_LABEL"
}

# retry_pending_cleanup_summaries — posts the pending closing summary of every
# story that carries the label, and removes the label once nothing is pending.
# Never stops the run: other stories are not blocked by it.
retry_pending_cleanup_summaries() {
    local issues n title rc
    resolve_dispatcher_login || return 0
    issues=$(gh api --paginate "repos/$REPO/issues?state=all&labels=$EVIDENCE_PENDING_LABEL_PATH&per_page=100" \
        --jq '.[] | select(.pull_request == null) | .number' 2>/dev/null) || {
        echo "Warning: could not list the issues labelled $EVIDENCE_PENDING_LABEL; pending cleanup summaries are retried on a later run." >&2
        return 0
    }
    for n in $issues; do
        title=$(gh api "repos/$REPO/issues/$n" --jq '.title' 2>/dev/null) || title=""
        rc=0
        evidence_retry "$n" "cleanup-summary" "issue$n" "$n" "$title" || rc=$?
        # 0: posted now or earlier, or nothing of the dispatcher's own is pending.
        [[ $rc -eq 0 ]] || continue
        $DRY_RUN && echo "[DRY RUN] Would remove the $EVIDENCE_PENDING_LABEL label from #$n"
        if ! dispatcher_write label --number "$n" --remove "$EVIDENCE_PENDING_LABEL"; then
            echo "Warning: could not remove the $EVIDENCE_PENDING_LABEL label from #$n; removed on a later run." >&2
        fi
    done
    return 0
}

# ─── Utility: start a Claude Code session on the subscription (#314, ADR-012) ─
# Runs Claude Code on the runner in this checkout with the task prompt on
# stdin, signed in with the cleaned subscription token and with every
# ANTHROPIC_* variable removed (scripts/lib/claude-session.sh). Bounded by
# --max-turns AGENT_MAX_TURNS and a `timeout` of the wall-clock time left of
# AGENT_MAX_WALLCLOCK_SECONDS since DISPATCH_JOB_START_TS.
#
# After the session ends, logs one "[session tool]" line per tool call and one
# "[SESSION]" summary line (stderr). Returns 0 with the result text on stdout
# only when the stream has a `result` with subtype "success" and is_error
# false, and Claude Code exited 0. Every other outcome returns non-zero with a
# "[SESSION ERROR]" line on stderr; a provider usage limit stop returns
# CLAUDE_LIMIT_STOP_RC with a "[SESSION RATE LIMIT]" line. The stream is
# parsed by message type, not line order, and kept in a temporary directory
# that is removed before returning. The token, the full stream and the init
# message are never printed; the token is also masked in the lines that are.

# Exit code of run_claude_code_session() and invoke_executor_command() for a
# session stopped by a provider usage limit (issue #316); 1 stays "failed".
# CLAUDE_LIMIT_RESET_TS then holds the reset time as Unix seconds, or is empty.
CLAUDE_LIMIT_STOP_RC=75
CLAUDE_LIMIT_RESET_TS=""

CLAUDE_SESSION_ARGS=(-p --output-format stream-json --verbose
                     --permission-mode bypassPermissions --strict-mcp-config)

run_claude_code_session() {
    CLAUDE_LIMIT_RESET_TS=""
    local alias="$1" token="$2" task_prompt="$3" slash_command="$4" target_arg="$5"
    local work rc=0
    work=$(mktemp -d)
    _claude_code_session "$work" "$alias" "$token" "$task_prompt" "$slash_command" "$target_arg" || rc=$?
    rm -rf "$work"
    return "$rc"
}

_claude_code_session() {
    local work="$1" alias="$2" token="$3" task_prompt="$4" slash_command="$5" target_arg="$6"
    local label="/$slash_command #$target_arg"
    local elapsed remaining
    elapsed=$(( $(date +%s) - DISPATCH_JOB_START_TS ))
    remaining=$(( AGENT_MAX_WALLCLOCK_SECONDS - elapsed ))
    if (( remaining <= 0 )); then
        echo "[SESSION ERROR] $label not started: no time left of AGENT_MAX_WALLCLOCK_SECONDS (${AGENT_MAX_WALLCLOCK_SECONDS}s) since job start (elapsed ${elapsed}s)" >&2
        return 1
    fi

    printf '%s' "$task_prompt" > "$work/prompt.md"
    echo "Starting Claude Code ($alias) for $label; at most $AGENT_MAX_TURNS turns and ${remaining}s" >&2
    local session_rc=0
    # stdout and stderr go to files, not a pipe: a process the session leaves
    # running cannot hold the step open.
    ( cd "$REPO_ROOT" && claude_scrubbed_exec "$token" \
          timeout "$remaining" "$CLAUDE_BIN" "${CLAUDE_SESSION_ARGS[@]}" \
          --model "$alias" --max-turns "$AGENT_MAX_TURNS" \
          < "$work/prompt.md" > "$work/stream.jsonl" 2> "$work/stderr.txt" ) || session_rc=$?

    jq -cR 'fromjson? // empty | select(type == "object")' "$work/stream.jsonl" > "$work/events.jsonl" 2>/dev/null || : > "$work/events.jsonl"

    # One line per tool call, the input cut to 200 characters.
    jq -r --arg tok "$token" '
        select(.type == "assistant") | .message.content[]? | select(type == "object" and .type == "tool_use")
        | (if (.input | type) == "object" and (.input.command | type) == "string"
           then .input.command else (.input | tojson) end) as $in
        | "[session tool] \(.name // "unknown"): \($in | split($tok) | join("[redacted]") | gsub("[\r\n]+"; " ") | .[0:200])"
        ' "$work/events.jsonl" >&2 2>/dev/null || true

    local init result api_key_source
    init=$(jq -c 'select(.type == "system" and .subtype == "init")' "$work/events.jsonl" | tail -1)
    result=$(jq -c 'select(.type == "result")' "$work/events.jsonl" | tail -1)
    api_key_source=$(jq -r '(.apiKeySource // "missing") | tostring' <<< "${init:-null}")

    if [[ -n "$result" ]]; then
        jq -r --arg label "$label" --arg alias "$alias" --arg aks "$api_key_source" '
            (.usage // {}) as $u
            | "[SESSION] \($label) on \($alias): \(.subtype // "unknown"), \(.num_turns // "?") turns, "
              + "\(((.duration_ms // 0) / 1000) | round) s, apiKeySource \($aks), "
              + "input \(($u.input_tokens // 0) + ($u.cache_creation_input_tokens // 0) + ($u.cache_read_input_tokens // 0)) / output \($u.output_tokens // 0) tokens"
            ' <<< "$result" >&2
    fi

    if [[ $session_rc -eq 124 ]]; then
        echo "[SESSION ERROR] $label stopped by the wall-clock bound after ${remaining}s (AGENT_MAX_WALLCLOCK_SECONDS=${AGENT_MAX_WALLCLOCK_SECONDS})" >&2
        return 1
    fi

    # 401: the token was rejected. Same checks and wording as the allowance
    # probe (#317 AC8).
    local result_text
    result_text=$(jq -r '[.result, .error] | map(strings) | join(" ")' <<< "${result:-null}" 2>/dev/null || true)
    if jq -e '.api_error_status == 401' <<< "${result:-null}" >/dev/null 2>&1 \
        || grep -qE 'API Error: 401|401 Unauthorized|OAuth access token is invalid|authentication_error' \
            <<< "$result_text"$'\n'"$(cat "$work/stderr.txt")"; then
        echo "[SESSION ERROR] $label: the subscription token was rejected (401). Run 'claude setup-token' again and save the CLAUDE_CODE_OAUTH_TOKEN secret with nothing before or after the token" >&2
        return 1
    fi

    if [[ -n "$init" || $session_rc -eq 0 ]] && [[ "$api_key_source" != "none" ]]; then
        echo "[SESSION ERROR] apiKeySource=$api_key_source; only the subscription token may be used" >&2
        return 1
    fi

    local reset_ts="" limit_rc=0
    reset_ts=$(claude_limit_stop "$work/events.jsonl") || limit_rc=$?
    if [[ $limit_rc -eq 0 ]]; then
        CLAUDE_LIMIT_RESET_TS="$reset_ts"
        local reset_text="unknown"
        [[ -n "$reset_ts" ]] && reset_text=$(date -u -d "@$reset_ts" +%Y-%m-%dT%H:%MZ 2>/dev/null || echo "unknown")
        echo "[SESSION RATE LIMIT] $label stopped at a provider usage limit; resets $reset_text" >&2
        return "$CLAUDE_LIMIT_STOP_RC"
    fi

    if [[ $session_rc -ne 0 ]]; then
        echo "[SESSION ERROR] $label: Claude Code exited with code $session_rc" >&2
        tail -n 5 "$work/stderr.txt" | jq -rR --arg tok "$token" 'split($tok) | join("[redacted]")' >&2 2>/dev/null || true
        return 1
    fi
    if [[ -z "$result" ]]; then
        echo "[SESSION ERROR] $label: the stream has no result message" >&2
        return 1
    fi
    if ! jq -e '.subtype == "success" and .is_error == false' <<< "$result" >/dev/null 2>&1; then
        echo "[SESSION ERROR] $label: result $(jq -r '"subtype \(.subtype // "missing"), is_error \(.is_error)"' <<< "$result"); not treating as success" >&2
        return 1
    fi

    jq -r --arg tok "$token" '(.result // "") | tostring | split($tok) | join("[redacted]")' <<< "$result"
}

# ─── Utility: subscription allowance check before a session start (#317) ────
# Runs scripts/dispatcher-allowance.sh (ADR-012) and acts on its decision:
#   exit 0 (start)  — return 0; the session starts as before.
#   exit 1 (refuse) — before /implement: log [RESERVE SKIP] and write nothing;
#                     the scheduler may choose the story again on a later run.
#                     Before the /implement of a fix round (issue #293): log
#                     [RESERVE SKIP] and write nothing. The resume pass tries
#                     the fix round again on a later run.
#                     Before /review: one comment on the
#                     story naming the step, the window, the share left, the
#                     reserve and the reset time; exit 0. A later poll tries it again.
#   exit 2 (error)  — log [ALLOWANCE ERROR] and fail the job without a
#                     dispatcher_error Slack message; after /implement, the
#                     story gets the same comment with the reason.
# Every non-start path sets DISPATCH_HANDLED=true and exits the script.

allowance_comment() {
    local step="$1" decision_json="$2"
    jq -r --arg step "$step" --arg issue "$ISSUE_NUMBER" '
        def line($name; $w): "- \($name): \($w.remaining_percent)% left, reserve \($w.reserve_percent)%, resets \($w.resets_at // "unknown")";
        . as $d
        | [ ["five-hour window", .five_hour], ["weekly window", .weekly] ]
            | map(select(.[1].remaining_percent != null)) as $read
        | ($read | map(select(.[1].remaining_percent < .[1].reserve_percent))) as $below
        | (if $d.decision == "refuse"
           then "/\($step) was not started for #\($issue): the subscription allowance is below the reserve the PO set."
           else "/\($step) was not started for #\($issue): the subscription allowance could not be read, so nothing starts."
           end) as $head
        | ( if $d.decision == "refuse" and ($below | length) > 0 then $below
            elif $d.decision == "refuse" then []
            else $read end
            | map(line(.[0]; .[1])) ) as $lines
        | ["## Subscription allowance check", "", $head, ""]
          + (if ($lines | length) > 0 then $lines + [""] else [] end)
          + ["Reason: \($d.reason)", "",
             "The story stays at its current step. The dispatcher tries /\($step) again on a later poll."]
        | join("\n")' <<< "$decision_json"
}

# newest_own_comment_body <issue> — the body of the newest comment of the
# dispatcher's own account (Block 2), empty when there is none or the comments
# cannot be read (the caller then posts, as before).
newest_own_comment_body() {
    local own
    own=$(bot_comments_json "$1" 2>/dev/null) || return 0
    jq -r 'last | .body // ""' <<< "$own" 2>/dev/null || true
}

# Posts the allowance comment unless it is already the story's newest comment
# for this step (issue #293): a resume entry is tried again on every run, and
# a refusal that repeats must not add a comment each time.
post_allowance_comment() {
    local step="$1" decision_json="$2" newest
    newest=$(newest_own_comment_body "$ISSUE_NUMBER")
    if [[ "$newest" == "## Subscription allowance check"* \
          && "$newest" == *"/$step was not started for #$ISSUE_NUMBER:"* ]]; then
        echo "#$ISSUE_NUMBER: the allowance comment for /$step is already the newest comment; not posting it again"
        return 0
    fi
    post_comment "$ISSUE_NUMBER" "$(allowance_comment "$step" "$decision_json")"
}

check_subscription_allowance() {
    local step="$1"
    if $DRY_RUN; then
        echo "[DRY RUN] Would check subscription allowance before /$step"
        return 0
    fi

    local decision_json rc=0
    decision_json=$(bash "$ALLOWANCE_SCRIPT") || rc=$?
    [[ $rc -eq 0 ]] && return 0

    if ! jq -e 'type == "object" and (.decision | type) == "string"' <<< "$decision_json" >/dev/null 2>&1; then
        decision_json=$(jq -n --argjson rc "$rc" '{decision: "error", reason: "allowance check exited \($rc) without a decision", five_hour: {}, weekly: {}}')
        rc=2
    fi

    LAST_ACTION="allowance check before /$step for #$ISSUE_NUMBER"
    if [[ $rc -eq 1 ]]; then
        if [[ "$step" == "implement" ]] && $FIX_ROUND_SESSION; then
            echo "[RESERVE SKIP] #$ISSUE_NUMBER: $RESUMED_ROUND not started; story stays in $RESUMED_ROUND_PLACE and the $RESUMED_ROUND is tried again on a later run"
        elif [[ "$step" == "implement" ]]; then
            echo "[RESERVE SKIP] #$ISSUE_NUMBER: /implement not started; the scheduler may choose the story again on a later poll"
        else
            echo "[RESERVE SKIP] #$ISSUE_NUMBER: /$step not started; commenting on the story"
            post_allowance_comment "$step" "$decision_json"
        fi
        DISPATCH_HANDLED=true
        exit 0
    fi

    echo "[ALLOWANCE ERROR] #$ISSUE_NUMBER: /$step not started: $(jq -r '.reason' <<< "$decision_json")" >&2
    if [[ "$step" == "implement" ]] && $FIX_ROUND_SESSION; then
        echo "#$ISSUE_NUMBER stays in $RESUMED_ROUND_PLACE; the $RESUMED_ROUND is tried again on a later run" >&2
    elif [[ "$step" == "implement" ]]; then
        echo "#$ISSUE_NUMBER: /implement not started; the scheduler may choose the story again on a later poll" >&2
    else
        post_allowance_comment "$step" "$decision_json"
    fi
    DISPATCH_HANDLED=true
    exit 1
}

# ─── Utility: usage limit before a session start (#320) ─────────────────────
# The PO caps the sessions the dispatcher starts per UTC day with
# USAGE_LIMIT_SESSIONS_PER_DAY (scripts/dispatcher-usage-limit.sh). Checked
# before the allowance probe, so a stop by the limit spends no probe turn.
#   exit 0 (start)  — return 0.
#   exit 1 (refuse) — same placement as a refusal by the reserve: before
#                     /implement the story goes back to "Ready for
#                     implementation"; before a fix round it keeps its place
#                     and nothing is written; before /review, /merge or
#                     /cleanup one comment says so. The first stop of a UTC
#                     day sets the step output usage_limit_reached=true, which
#                     the workflow turns into one Slack notification. Exit 0:
#                     no other session starts in this run.
#   exit 2 (error)  — [USAGE LIMIT ERROR] from the script; fail the job without
#                     a dispatcher_error Slack message.
# The session is counted by record_session_start, just before it starts.

usage_limit_comment() {
    local step="$1" count="$2" limit="$3"
    local head tail
    if [[ -n "$limit" ]]; then
        head="/$step was not started for #$ISSUE_NUMBER: the dispatcher has started $count of $limit sessions today, the daily limit the PO set. New sessions start again at 00:00 UTC."
    else
        head="/$step was not started for #$ISSUE_NUMBER: USAGE_LIMIT_SESSIONS_PER_DAY is not set or is not a whole number of zero or more, so nothing starts."
    fi
    tail="The story stays at its current step. The dispatcher tries /$step again on a later poll."
    printf '## Usage limit\n\n%s\n\n%s\n' "$head" "$tail"
}

# Posts the comment unless it is already the story's newest comment for this
# step: a resume entry is tried again on every run.
post_usage_limit_comment() {
    local step="$1" count="$2" limit="$3" newest
    newest=$(newest_own_comment_body "$ISSUE_NUMBER")
    if [[ "$newest" == "## Usage limit"* \
          && "$newest" == *"/$step was not started for #$ISSUE_NUMBER:"* ]]; then
        echo "#$ISSUE_NUMBER: the usage limit comment for /$step is already the newest comment; not posting it again"
        return 0
    fi
    post_comment "$ISSUE_NUMBER" "$(usage_limit_comment "$step" "$count" "$limit")"
}

check_usage_limit() {
    local step="$1"
    if $DRY_RUN; then
        echo "[DRY RUN] Would check usage limit before /$step"
        return 0
    fi

    local out rc=0 count="" limit=""
    out=$(bash "$USAGE_LIMIT_SCRIPT" check) || rc=$?
    [[ $rc -eq 0 ]] && return 0
    read -r count limit <<< "$out"
    LAST_ACTION="usage limit check before /$step for #$ISSUE_NUMBER"

    if [[ $rc -eq 1 ]]; then
        echo "[USAGE LIMIT SKIP] #$ISSUE_NUMBER: /$step not started; $count of $limit sessions today"
        if [[ "$step" == "implement" ]] && $FIX_ROUND_SESSION; then
            echo "#$ISSUE_NUMBER stays in $RESUMED_ROUND_PLACE; the $RESUMED_ROUND is tried again on a later run"
        elif [[ "$step" == "implement" ]]; then
            echo "#$ISSUE_NUMBER: /implement not started; the scheduler may choose the story again on a later poll"
        else
            post_usage_limit_comment "$step" "$count" "$limit"
        fi
        if bash "$USAGE_LIMIT_SCRIPT" notify-due && [[ -n "${GITHUB_OUTPUT:-}" ]]; then
            echo "usage_limit_reached=true" >> "$GITHUB_OUTPUT"
        fi
        DISPATCH_HANDLED=true
        exit 0
    fi

    if [[ "$step" == "implement" ]] && $FIX_ROUND_SESSION; then
        echo "#$ISSUE_NUMBER stays in $RESUMED_ROUND_PLACE; the $RESUMED_ROUND is tried again on a later run" >&2
    elif [[ "$step" == "implement" ]]; then
        echo "#$ISSUE_NUMBER: /implement not started; the scheduler may choose the story again on a later poll" >&2
    else
        post_usage_limit_comment "$step" "" ""
    fi
    DISPATCH_HANDLED=true
    exit 1
}

# Counts one session, just before it starts: after the usage limit and the
# allowance check passed, so a refused start does not count, and a session
# that later fails or is stopped by a provider limit still does.
record_session_start() {
    bash "$USAGE_LIMIT_SCRIPT" record || {
        echo "[USAGE LIMIT ERROR] could not record the session start — starting nothing" >&2
        return 1
    }
}

# ─── Utility: push a stopped /implement session's commits (issue #511) ───────
# A dispatcher /implement session (Step E1 or the continue step, never a fix or
# conflict round) that stops with an error or at a usage limit may leave commits
# on the story branch that are not on the remote; a runner is removed, so they
# would be lost. push_stopped_session_commits <issue> pushes them with an
# ordinary `git push` (no force, no rebase, no commit, no retry) and leaves:
#   SESSION_PUSH_RAN     true once it has run (the record texts read it)
#   SESSION_PUSH_PUSHED  number of commits it put on the remote
#   SESSION_PUSH_TEXT    the result: "N commit(s) pushed", "none pending",
#                        "push failed: <cause>; N commit(s) not on the remote",
#                        or "no story branch checked out; nothing pushed"
#   SESSION_PUSH_STATE   the sentence for the record: result, branch, head,
#                        uncommitted changes, and the pytest note
# It never changes the run's exit code. Uncommitted changes are only named.
SESSION_PUSH_RAN=false
SESSION_PUSH_PUSHED=0
SESSION_PUSH_TEXT=""
SESSION_PUSH_STATE=""

# unpushed_commit_count — commits ahead of @{upstream}, or of origin/main when the
# branch has no remote branch yet (the one count the pause record also uses).
unpushed_commit_count() {
    git -C "$REPO_ROOT" rev-list --count '@{upstream}..HEAD' 2>/dev/null \
        || git -C "$REPO_ROOT" rev-list --count 'origin/main..HEAD' 2>/dev/null || echo 0
}

push_stopped_session_commits() {
    local issue="$1" branch count dirty=false cause head had_upstream=false rc=0
    SESSION_PUSH_RAN=true SESSION_PUSH_PUSHED=0 SESSION_PUSH_TEXT="" SESSION_PUSH_STATE=""
    branch=$(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
    [[ -n "$(git -C "$REPO_ROOT" status --porcelain 2>/dev/null)" ]] && dirty=true
    if [[ -z "$branch" || "$branch" == "main" || ! "$branch" =~ issue-${issue}([^0-9]|$) ]]; then
        SESSION_PUSH_TEXT="no story branch checked out; nothing pushed"
    elif $DRY_RUN; then
        SESSION_PUSH_TEXT="none pending"
    else
        count=$(unpushed_commit_count)
        git -C "$REPO_ROOT" rev-parse --abbrev-ref '@{upstream}' >/dev/null 2>&1 && had_upstream=true
        if [[ "$count" -eq 0 ]]; then
            SESSION_PUSH_TEXT="none pending"
        else
            if $had_upstream; then
                cause=$(git -C "$REPO_ROOT" push origin HEAD 2>&1) || rc=$?
            else
                cause=$(git -C "$REPO_ROOT" push -u origin HEAD 2>&1) || rc=$?
            fi
            if [[ $rc -eq 0 ]]; then
                SESSION_PUSH_PUSHED="$count"
                SESSION_PUSH_TEXT="$count commit(s) pushed"
            else
                cause=$(tail -n 1 <<< "$cause" | tr -d '\r' | cut -c1-200)
                SESSION_PUSH_TEXT="push failed: ${cause:-exit $rc}; $count commit(s) not on the remote"
            fi
        fi
    fi
    if [[ "$SESSION_PUSH_PUSHED" -gt 0 ]]; then
        echo "[SESSION PUSH] #$issue: pushed $SESSION_PUSH_PUSHED commit(s) to $branch" >&2
    else
        echo "[SESSION PUSH] #$issue: $SESSION_PUSH_TEXT" >&2
    fi
    head=$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || true)
    SESSION_PUSH_STATE="$SESSION_PUSH_TEXT"
    [[ -n "$branch" ]] && SESSION_PUSH_STATE+="; branch $branch"
    [[ -n "$head" ]] && SESSION_PUSH_STATE+=", head ${head:0:7}"
    if $dirty; then
        SESSION_PUSH_STATE+="; uncommitted changes were left in the working tree (never committed or pushed)"
    else
        SESSION_PUSH_STATE+="; no uncommitted changes"
    fi
    if [[ "$SESSION_PUSH_PUSHED" -gt 0 ]]; then
        SESSION_PUSH_STATE+="; pytest was not run on the pushed head; a draft PR with a red or missing pytest check is the normal state during implementation"
    fi
}

# ─── Utility: pause at a provider usage limit (issue #316) ───────────────────
# A session stopped by a provider usage limit (invoke_executor_command()
# returned CLAUDE_LIMIT_STOP_RC) ends by itself at the reset, so it is not a
# blocker and needs no PO action. pause_at_usage_limit <step> <target> <issue>:
#   - no board status is written (issue #478); a new /implement starts again
#     when the scheduler chooses the story on a later run; a fix round
#     that pushed a new head before the stop (issue #446) gets the merge-owner
#     marker for that head and the usual hand-off first, in this run (issues
#     #446, #447); the record names no board status;
#   - no mid-cycle blocker and no attempt marker is written, so the resume
#     pass (or the next selection) starts the same step again once the usage
#     limit and the allowance check let it;
#   - one "## Paused at a provider usage limit" comment records what was left
#     behind, unless it is already the story's newest comment for this step and
#     PR head; no Slack message and no actionable event;
#   - the run exits 0 and starts no other session.
# Only pushed commits survive a runner; the comment counts what was lost.

paused_comment() {
    local step="$1" target="$2" issue="$3" branch="$4" pr_number="$5" pr_head="$6" \
          reset_ts="$7" unpushed="$8" dirty="$9" next="${10}" round="${11:-}" \
          push_text="${12:-}" push_pushed="${13:-0}"
    local reset_text="unknown — the dispatcher checks the allowance on every poll"
    [[ -n "$reset_ts" ]] && reset_text=$(date -u -d "@$reset_ts" +%Y-%m-%dT%H:%MZ 2>/dev/null || echo "$reset_text")
    local pr_text="no PR yet"
    [[ -n "$pr_number" ]] && pr_text="#$pr_number, head \`${pr_head}\`"
    local dirty_text="no uncommitted changes"
    [[ "$dirty" == "true" ]] && dirty_text="uncommitted changes"
    printf '## Paused at a provider usage limit\n\n'
    printf -- '- Step: `/%s %s` for #%s%s\n' "$step" "$target" "$issue" "${round:+ ($round)}"
    printf -- '- Branch: %s\n' "${branch:-unknown}"
    printf -- '- PR: %s\n' "$pr_text"
    printf -- '- Resets: %s\n' "$reset_text"
    if [[ -n "$push_text" ]]; then
        printf -- '- Pushed when the session stopped: %s, %s\n' "$push_text" "$dirty_text"
        [[ "$push_pushed" -gt 0 ]] && printf -- '- pytest was not run on the pushed head; a draft PR with a red or missing pytest check is the normal state during implementation\n'
        printf '\nOnly pushed commits survive; uncommitted changes are never committed or pushed and are redone by the next start.\n\n'
    else
        printf -- '- Not pushed when the session stopped: %s commit(s), %s\n\n' "$unpushed" "$dirty_text"
        printf 'Only pushed commits survive; anything not pushed is redone by the next start.\n\n'
    fi
    printf 'Next: %s\n\nNo PO action is needed.\n' "$next"
}

pause_at_usage_limit() {
    local step="$1" target="$2" issue="$3"
    local pr_json pr_number pr_head branch unpushed dirty next reset_ts round=""
    reset_ts="$CLAUDE_LIMIT_RESET_TS"
    LAST_ACTION="pausing #$issue at a provider usage limit"
    pr_json=$(find_linked_pr_json "$issue" 2>/dev/null || true)
    pr_number=$(jq -r '.number // empty' <<< "${pr_json:-null}" 2>/dev/null || true)
    pr_head=$(jq -r '.head.sha // empty' <<< "${pr_json:-null}" 2>/dev/null || true)
    branch=$(jq -r '.head.ref // empty' <<< "${pr_json:-null}" 2>/dev/null || true)
    [[ -n "$branch" ]] || branch=$(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
    unpushed=$(unpushed_commit_count)
    dirty=false
    [[ -n "$(git -C "$REPO_ROOT" status --porcelain 2>/dev/null)" ]] && dirty=true

    if [[ "$step" == "implement" ]] && $CONFLICT_ROUND_SESSION; then
        # Issue #449: a stopped conflict round is never resumed. This record is
        # for the PO's information only: no status is written, and the
        # dispatcher never reads it back.
        round="conflict round"
        next="the story stays where it is. The next run decides from the PR as it is then: a fresh conflict round while the PR still conflicts with main, or one blocker when the PR is clean but its head has no merge-owner evidence."
    elif [[ "$step" == "implement" ]] && $FIX_ROUND_SESSION; then
        next="the fix round is tried again on a later poll, once the usage limit and the allowance check allow it."
        local handed_off=false
        # Issue #446: a fix round that pushed a new head before the stop is
        # finished here, from GitHub facts read now: merge owner for the new
        # head, then the usual hand-off. Nothing is read back on a later run.
        # A PR that is still a draft was re-drafted by the round and never made
        # ready (its pytest check was not confirmed): the head is not ready for
        # review, so nothing is recorded and no blocker is posted.
        # Issue #447: the session may already have written "In review" before
        # the stop; the hand-off leaves that status where it is.
        if [[ -n "$FIX_ROUND_START_HEAD" && -n "$pr_head" && "${pr_head,,}" != "${FIX_ROUND_START_HEAD,,}" ]]; then
          if [[ "$(jq -r '.draft // false' <<< "${pr_json:-null}" 2>/dev/null)" == "true" ]]; then
            next="the fix round pushed head \`${pr_head}\` but the PR is still a draft, so the head is not ready for review: no merge owner is recorded and nothing is handed off. The unfinished handoff is not continued by this run."
          else
            FIX_ROUND_SESSION=false
            record_merge_owner "$issue" "$FIX_ROUND_START_HEAD" || exit 1
            hand_off_to_codex_review_loop "$FIX_ROUND_START_HEAD" "$FIX_ROUND_BLOCKER_BEFORE"
            handed_off=true
            FIX_ROUND_SESSION=true
          fi
        fi
        # No board status is named: the board writer sets it after this run (issue #478).
        if $handed_off; then
            next="the fix round pushed head \`${pr_head}\` before the stop; it was recorded as the merge owner's head and handed off to the Codex review loop in this run. Codex reviews it, and any findings start a new fix round."
        fi
    elif [[ "$step" == "refine" ]]; then
        next="a later \`--refine $issue\` starts a fresh session from the issue as it is on GitHub then, once the usage limit and the allowance check allow it. Nothing is written to the board."
    elif [[ "$step" == "implement" ]]; then
        next="/implement starts again for #$issue on a later poll, once the usage limit and the allowance check allow it, and continues on the existing branch and PR."
    else
        next="the story stays in \"In review\" and /$step is tried again on a later poll, once the usage limit and the allowance check allow it."
    fi

    local body newest pr_text="no PR yet"
    [[ -n "$pr_number" ]] && pr_text="#$pr_number, head \`$pr_head\`"
    body=$(paused_comment "$step" "$target" "$issue" "$branch" "$pr_number" "$pr_head" "$reset_ts" "$unpushed" "$dirty" "$next" "$round" \
        "$($SESSION_PUSH_RAN && echo "$SESSION_PUSH_TEXT")" "$SESSION_PUSH_PUSHED")
    newest=$(newest_own_comment_body "$issue")
    if [[ "$newest" == "## Paused at a provider usage limit"* \
          && "$newest" == *"- Step: \`/$step $target\` for #$issue"* \
          && "$newest" == *"- PR: $pr_text"* ]]; then
        echo "#$issue: the pause record for /$step is already the newest comment; not posting it again"
    else
        post_comment "$issue" "$body" \
            || echo "Warning: could not post the pause record on #$issue" >&2
    fi
    DISPATCH_HANDLED=true
    echo "#$issue paused at a provider usage limit; no other session is started in this run"
    exit 0
}

# ─── Utility: invoke an executor command (issue #254, issue #314) ────────────
# Resolves provider/model from the data-driven tables above, loads the
# corresponding .claude/commands/*.md file as the task prompt — the same
# instructions a manually-run command follows — substitutes $ARGUMENTS, and
# starts the session: Claude Code on the subscription for the "claude-code"
# provider (run_claude_code_session).
#
# The optional third argument (issue #263) lets a caller invoke a command
# under a *different* executor label than the story's own $EXECUTOR_LABEL —
# used by the "In review" resume entry to run /review under the executor
# REVIEW_EXECUTOR_ROUTING names instead of the story's own label. It defaults to $EXECUTOR_LABEL, so
# every other call site (/implement) is unaffected. /merge and /cleanup never
# come through here (issue #264).

invoke_executor_command() {
    local slash_command="$1"
    local target_arg="$2"
    local executor_label="${3:-$EXECUTOR_LABEL}"

    # First of all (issue #503): a recorded failure stop starts nothing and
    # spends no usage-limit count and no allowance probe.
    check_failure_stop "$slash_command"

    # Then: an executor with no provider row starts nothing, and spends no
    # usage-limit count and no allowance probe.
    local provider="${EXECUTOR_PROVIDER[$executor_label]:-}"
    local model="${EXECUTOR_MODEL[$executor_label]:-}"
    if [[ -z "$provider" || -z "$model" ]]; then
        echo "Error: No provider/model entry for executor '$executor_label' in EXECUTOR_PROVIDER/EXECUTOR_MODEL." >&2
        return 1
    fi

    check_usage_limit "$slash_command"
    check_subscription_allowance "$slash_command"

    local routing_value="${EXECUTOR_ROUTING[$executor_label]:-}"
    local executor_secret="${routing_value##*:}"
    local secret_value=""
    [[ -n "$executor_secret" ]] && secret_value="${!executor_secret:-}"
    # A secret saved with stray whitespace fails with a 401 (ADR-012 trial).
    secret_value=$(claude_clean_token "$secret_value")
    if [[ -z "$executor_secret" || -z "$secret_value" ]]; then
        echo "Error: Secret '$executor_secret' is not set in the environment." >&2
        return 1
    fi

    local command_file="$COMMANDS_DIR/${slash_command}.md"
    if [[ ! -f "$command_file" ]]; then
        echo "Error: Command definition not found: $command_file" >&2
        return 1
    fi

    local task_prompt
    task_prompt=$(sed "s/\$ARGUMENTS/$target_arg/g" "$command_file")

    if $DRY_RUN; then
        echo "[DRY RUN] Would start Claude Code ($model) on the subscription for /$slash_command $target_arg"
        return 0
    fi

    # Fail closed (issue #666): with no valid App token no session starts and
    # the run stops red; a later run starts it once the token can be renewed.
    app_token_require "/$slash_command #$target_arg" || exit 1

    # Fail closed: a session that cannot be counted does not start.
    record_session_start || return 1

    case "$provider" in
        claude-code)
            run_claude_code_session "$model" "$secret_value" "$task_prompt" "$slash_command" "$target_arg"
            ;;
        *)
            echo "Error: Unknown provider '$provider' for executor '$executor_label'." >&2
            return 1
            ;;
    esac
}

# ─── Utility: linked PR facts for the hand-off and resume entries (#293) ─────
# Thin shims (ADR-014 §2) over the one linked-PR rule, `hpw dispatcher
# in-flight linked` (inflight_linked in scripts/lib/in-flight.sh, issue #556).
# find_linked_pr_json prints the linked open PR as one JSON object (number,
# draft, head.sha), or nothing; it reads every page of the open PRs.
# find_merged_linked_pr <issue> [<open-linked-pr-json>] prints the number of the
# merged PR that closes the issue, looking at the 100 most recently updated
# closed PRs, only when `hpw dispatcher in-flight plan` puts the story in the
# finish step (issue #708): a story with an open linked PR is not finished.
# Both return 1 when a read or the rule fails.

find_linked_pr_json() {
    local issue_num="$1" prs links
    # Endpoint first, then --paginate: every page of the open PRs (gh takes the flag in either place).
    prs=$(gh api "repos/$REPO/pulls?state=open&per_page=100" --paginate | jq -s 'add // []') || return 1
    links=$(inflight_linked "[$issue_num]" "$prs" '[]') || return 1
    jq -c --arg n "$issue_num" '.linked[$n] // empty' <<< "$links"
}

find_merged_linked_pr() {
    local issue_num="$1" open_pr="${2:-}" closed links merged out
    closed=$(gh api "repos/$REPO/pulls?state=closed&sort=updated&direction=desc&per_page=100") || return 1
    links=$(inflight_linked "[$issue_num]" '[]' "$closed") || return 1
    merged=$(jq -r --arg n "$issue_num" '.merged[$n] // empty' <<< "$links") || return 1
    out=$(jq -cn --argjson n "$issue_num" --arg open "$open_pr" --arg merged "$merged" \
            '($open | if . == "" then null else fromjson | {number, draft: (.draft // false), head: (.head.sha // "")} end) as $pr
             | [{number: $n, pr: $pr, merged: ($merged != "")}]' \
        | "$HPW_BIN" dispatcher in-flight plan --repo "$REPO" --input -) || return 1
    jq -e '.result == "read"' <<< "$out" >/dev/null 2>&1 || return 1
    jq -r --argjson n "$issue_num" --arg merged "$merged" 'if any(.finish[]; .number == $n) then $merged else empty end' <<< "$out"
}

# ─── Utility: fix-round facts from the bookkeeping job's marker (#293) ───────
# The codex-review-bookkeeping job records findings on a PR head with its hidden
# marker (action=move-in-implementation). The dispatcher reads only this marker;
# it never parses Codex comments or reviews (the recognizer lives in
# review_policy.py). A marker in a comment by any other account is ignored.

bookkeeping_login() {
    if [[ -z "$CODEX_BOOKKEEPING_LOGIN" ]]; then
        marker_block whoami \
            && CODEX_BOOKKEEPING_LOGIN=$(jq -r '.bookkeeping // empty' <<< "$MARKER_JSON" 2>/dev/null || true)
        [[ -n "$CODEX_BOOKKEEPING_LOGIN" ]] \
            || echo "Warning: could not resolve the bookkeeping job's account; no fix round can be recognised." >&2
    fi
    echo "$CODEX_BOOKKEEPING_LOGIN"
}

# fix_round_facts <issue> <pr> <head> — the one fix-round rule, `hpw dispatcher
# in-flight fix-round` (in_flight.py decide_fix_round, issue #652), for PR <pr>
# at <head>. Sets FIX_ROUND_JSON to its fields: `due` (the bookkeeping job's
# findings marker names the head), `attempted` (the dispatcher's fix-round
# attempt marker for the head holds and no newer findings marker supersedes
# it), `start` (due and not attempted) and `heads` (every head with findings).
# 0 when read; 3 when a login, the story's or the PR's comments cannot be read,
# and FIX_ROUND_JSON is empty (fail closed: the caller decides nothing).
FIX_ROUND_JSON=""

fix_round_facts() {
    local issue_num="$1" pr_number="$2" head="$3" login story_comments pr_comments out
    FIX_ROUND_JSON=""
    resolve_dispatcher_login || return 3
    login=$(bookkeeping_login)
    [[ -n "$login" ]] || return 3
    story_comments=$(gh api --paginate "repos/$REPO/issues/$issue_num/comments?per_page=100" 2>/dev/null \
        | jq -s 'add // []') || return 3
    pr_comments=$(gh api --paginate "repos/$REPO/issues/$pr_number/comments?per_page=100" 2>/dev/null \
        | jq -s 'add // []') || return 3
    # Comment lists go through stdin, not the argument list, so a long thread fits.
    out=$(printf '%s\n%s\n' "$story_comments" "$pr_comments" \
        | jq -sc --argjson pr "$pr_number" --arg head "$head" \
            '{pr: {number: $pr, head: $head}, story_comments: .[0], pr_comments: .[1]}' \
        | "$HPW_BIN" dispatcher in-flight fix-round --dispatcher "$DISPATCHER_LOGIN" --bookkeeping "$login" \
            2>/dev/null) || return 3
    FIX_ROUND_JSON="$out"
}

# ─── Utility: paginated project board fetch (D1 fix) ──────────────────────────
# Walks every page of project items via cursor pagination (capped at 50 pages /
# 5000 items as a runaway-loop safety valve) instead of the previous hard cap
# of the first 100 items. Returns a BOARD_DATA-shaped JSON object:
#   {data:{repository:{projectsV2:{nodes:[{id, fields:{nodes:[...]}, items:{nodes:[...]}}]}}}}
# Project id and field definitions are captured from the first page only
# (they do not vary per page).

fetch_board_data() {
    local cursor="" page_count=0 max_pages=50
    local project_id="" page has_next
    # Items accumulate on disk, not in a shell variable passed via --argjson:
    # past ~100 project items (each carrying a full issue body) the growing
    # JSON blob exceeds the OS argument-length limit ("Argument list too
    # long"). jq reads file contents directly, which has no such limit.
    local tmp_dir items_file fields_file page_file
    tmp_dir="$(mktemp -d)"
    items_file="$tmp_dir/items.json"
    fields_file="$tmp_dir/fields.json"
    echo '[]' > "$items_file"
    echo '[]' > "$fields_file"

    while :; do
        page_count=$(( page_count + 1 ))
        if [[ "$page_count" -gt "$max_pages" ]]; then
            echo "Warning: hit ${max_pages}-page pagination cap ($((max_pages * 100)) items); board results may be incomplete." >&2
            break
        fi

        if [[ -z "$cursor" ]]; then
            page=$(board_gh api graphql -f query='
            query($owner: String!, $repo: String!) {
              repository(owner: $owner, name: $repo) {
                projectsV2(first: 1) {
                  nodes {
                    id
                    fields(first: 30) {
                      nodes {
                        ... on ProjectV2SingleSelectField { id name options { id name } }
                      }
                    }
                    items(first: 100) {
                      pageInfo { hasNextPage endCursor }
                      nodes {
                        id
                        updatedAt
                        content { ... on Issue { number title body updatedAt } }
                        fieldValues(first: 20) {
                          nodes {
                            ... on ProjectV2ItemFieldSingleSelectValue {
                              name
                              field { ... on ProjectV2SingleSelectField { name } }
                            }
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
            ' -f owner="$OWNER" -f repo="$REPO_NAME") || { rm -rf "$tmp_dir"; return 1; }
        else
            page=$(board_gh api graphql -f query='
            query($owner: String!, $repo: String!, $after: String) {
              repository(owner: $owner, name: $repo) {
                projectsV2(first: 1) {
                  nodes {
                    id
                    fields(first: 30) {
                      nodes {
                        ... on ProjectV2SingleSelectField { id name options { id name } }
                      }
                    }
                    items(first: 100, after: $after) {
                      pageInfo { hasNextPage endCursor }
                      nodes {
                        id
                        updatedAt
                        content { ... on Issue { number title body updatedAt } }
                        fieldValues(first: 20) {
                          nodes {
                            ... on ProjectV2ItemFieldSingleSelectValue {
                              name
                              field { ... on ProjectV2SingleSelectField { name } }
                            }
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
            ' -f owner="$OWNER" -f repo="$REPO_NAME" -f after="$cursor") || { rm -rf "$tmp_dir"; return 1; }
        fi

        if [[ "$page_count" -eq 1 ]]; then
            project_id=$(echo "$page" | jq -r '.data.repository.projectsV2.nodes[0].id // empty')
            echo "$page" | jq -c '.data.repository.projectsV2.nodes[0].fields.nodes' > "$fields_file"
        fi

        page_file="$tmp_dir/page_${page_count}.json"
        echo "$page" | jq '.data.repository.projectsV2.nodes[0].items.nodes' > "$page_file"
        jq -s 'add' "$items_file" "$page_file" > "$tmp_dir/items_new.json"
        mv "$tmp_dir/items_new.json" "$items_file"
        rm -f "$page_file"

        has_next=$(echo "$page" | jq -r '.data.repository.projectsV2.nodes[0].items.pageInfo.hasNextPage')
        cursor=$(echo "$page" | jq -r '.data.repository.projectsV2.nodes[0].items.pageInfo.endCursor')

        [[ "$has_next" == "true" ]] || break
    done

    jq -n --arg pid "$project_id" --slurpfile fields "$fields_file" --slurpfile items "$items_file" \
        '{data:{repository:{projectsV2:{nodes:[{id:$pid, fields:{nodes:$fields[0]}, items:{nodes:$items[0]}}]}}}}'
    rm -rf "$tmp_dir"
}

# ─── Refinement session (issue #319, F2.5) ───────────────────────────────────
# --refine <n> starts one /refine session and ends the run. It reuses
# invoke_executor_command(), so the usage limit, the allowance check, the token
# cleaning and the session count are the implementation session's. It runs no
# resume pass, no /implement, no branch, no push, no PR and no board write: the
# /refine command writes the board status itself. A refinement decision blocker
# answered with /unblock needs nothing here: a fresh session reads the answer.
# The tier comes from the issue's type, not from its executor: label.

# Executor tier of a refinement session by issue type (data, not logic): Epic and
# Feature refinement slice scope and write criteria, the rest fills a known format.
declare -A REFINE_TIER_BY_TYPE=(
    ["epic"]="claude-code-opus"
    ["feature"]="claude-code-opus"
    ["default"]="claude-code-sonnet"
)

refine_executor_label() {
    local labels="$1" native="$2" lbl t=""
    for lbl in $labels; do
        [[ "$lbl" == type:* ]] && { t="${lbl#type:}"; break; }
    done
    [[ -n "$t" ]] || t=$(tr '[:upper:]' '[:lower:]' <<< "$native")
    echo "${REFINE_TIER_BY_TYPE[$t]:-${REFINE_TIER_BY_TYPE[default]}}"
}

run_refine() {
    local n="$REFINE_ISSUE" issue title labels native label rc=0
    LAST_ACTION="refinement of #$n"
    issue=$(gh api "repos/$REPO/issues/$n") || {
        echo "Error: Could not fetch issue #$n from $REPO." >&2; exit 1; }
    title=$(jq -r '.title // ""' <<< "$issue")
    labels=$(jq -r '[.labels[].name] | join(" ")' <<< "$issue")
    native=$(jq -r '.type.name? // ""' <<< "$issue")
    label=$(refine_executor_label "$labels" "$native")
    $DRY_RUN || echo "[REFINE] #$n: starting /refine on ${EXECUTOR_MODEL[$label]}"
    invoke_executor_command "refine" "$n" "$label" || rc=$?
    [[ $rc -eq $CLAUDE_LIMIT_STOP_RC ]] && pause_at_usage_limit "refine" "$n" "$n"
    if [[ $rc -ne 0 ]]; then
        check_and_notify_decision_blocker "$n" "$title"
        post_failed_session_blocker "$n" "$title" "refine"
        DISPATCH_HANDLED=true
        exit 1
    fi
    $DRY_RUN || echo "[REFINE] #$n: /refine finished"
    notify_open_decision_blocker "$n" "$title"
    drain_actionable_events
    DISPATCH_HANDLED=true
    exit 0
}

# Before the refinement, the resume pass and the scheduler (issue #503): a
# recorded failure stop ends the run here.
check_failure_stop ""

if [[ -n "$REFINE_ISSUE" ]]; then
    run_refine
fi

# ─── Fetch project board data (paginated) ──────────────────────────────────────

LAST_ACTION="fetching project board"
echo "Fetching project board..."
BOARD_DATA=$(fetch_board_data) || {
    echo "Error: Failed to fetch project board data." >&2; exit 1
}

PROJECT_ID=$(echo "$BOARD_DATA" | jq -r '.data.repository.projectsV2.nodes[0].id // empty')
[[ -n "$PROJECT_ID" ]] || { echo "Error: No GitHub Projects (v2) board found on $REPO." >&2; exit 1; }

# Issue #478: no Status option is required here. The dispatcher writes no
# board status, and the board writer reports a missing option per item.

# ─── Executable issue types (issue #256) ──────────────────────────────────────
# Used by the resume pass below and by Step 1b.

# The rule is `classify_executable_type` in
# src/headless_pr_workflow/dispatcher/admission.py (issue #557); this shim only
# calls `hpw dispatcher admission type`.
#
# admission_issue_type <space-separated labels> <native issue type name>
# Prints the detected type ("type:story", or "native issue type 'Bug'") and
# returns 0 when executable. Otherwise prints why it is not and returns 1. When
# the rule cannot be read it prints "unsupported type: unreadable" and returns
# 1 (fail closed: the story is not started).
admission_issue_type() {
    local out detail
    out=$("$HPW_BIN" dispatcher admission type --labels "$1" --native "$2" 2>/dev/null) || true
    detail=$(jq -r 'if type == "object" then (.detail // "") else "" end' <<< "$out" 2>/dev/null) || detail=""
    if [[ -n "$detail" ]] && jq -e '.ok == true and .result == "executable"' <<< "$out" >/dev/null 2>&1; then
        echo "$detail"
        return 0
    fi
    echo "${detail:-unsupported type: unreadable}"
    return 1
}

# admission_executor <space-separated labels> sets EXECUTOR_LABEL to the first
# executor: label (the routing one) and STORY_EXECUTOR_LABEL_COUNT to how many
# there are; the rule is `executor_labels` in admission.py. Returns 1, with
# both empty/0, when there is none or the rule cannot be read.
admission_executor() {
    local out
    EXECUTOR_LABEL=""
    STORY_EXECUTOR_LABEL_COUNT=0
    out=$("$HPW_BIN" dispatcher admission executor --labels "$1" 2>/dev/null) || true
    jq -e '.ok == true and (.count | type == "number")' <<< "$out" >/dev/null 2>&1 || return 1
    EXECUTOR_LABEL=$(jq -r '.first' <<< "$out")
    STORY_EXECUTOR_LABEL_COUNT=$(jq -r '.count' <<< "$out")
}

# ─── Utility: board facts from the current $BOARD_DATA snapshot ──────────────

# board_item_id_of <issue> — the board item of the issue, for the status writes
# that stay until #461. No status is read: the item is looked up by number.
board_item_id_of() {
    local issue_num="$1"
    echo "$BOARD_DATA" | jq -r --argjson n "$issue_num" '
        [.data.repository.projectsV2.nodes[0].items.nodes[]
         | select((.content | type) == "object" and .content.number == $n) | .id][0] // empty'
}

# ─── New work from the scheduler (issue #474, ADR-010) ───────────────────────
# The scheduler (`hpw dispatcher scheduler next`, issue #473) decides which new
# work starts; the dispatcher only acts on its result and reads no board
# status to choose it. It is
# asked right before new work starts, after the work in flight, so the decision
# uses fresh facts. --in-implementation lists the stories with a draft linked
# PR or a fix round due (they count for the WIP limit and the file overlap);
# --in-flight lists every other story with work in flight, found from pull
# request facts by scripts/lib/in-flight.sh (issue #475): the scheduler never
# starts a listed story, so a story in review or merge is not started again,
# and these stories do not count for the WIP limit. No board status is read.

# The readers scripts/lib/in-flight.sh calls, and its inputs (issue #475).
MERGE_GATE_SCRIPT="${MERGE_GATE_SCRIPT:-$SCRIPT_DIR/merge-gate-summary}"

inflight_get_all() {
    local path="$1" sep='?'
    [[ "$path" == *"?"* ]] && sep='&'
    gh api --paginate "${path}${sep}per_page=100" | jq -s 'add // []'
}

inflight_get_page() {
    gh api "$1"
}

# The check runs of a commit (issue #578): the silent stop of a draft PR reads its newest green `pytest` check.
inflight_get_check_runs() {
    gh api "repos/$REPO/commits/$1/check-runs?check_name=pytest&per_page=100"
}

# inflight_prepare — the accounts the markers are read under, as the poll reads
# them. Without the dispatcher's account no fix round or pending hand-off is
# found in this run (a warning says so); every story with a linked PR is still
# in a step or a scheduler list, so none is started again as new work.
inflight_prepare() {
    INFLIGHT_BOT="" INFLIGHT_BK=""
    INFLIGHT_PO="$DECISION_BLOCKER_PO_LOGIN"
    if resolve_dispatcher_login; then
        INFLIGHT_BOT="${DISPATCHER_MARKER_LOGINS:-$DISPATCHER_LOGIN}"
        INFLIGHT_BK=$(bookkeeping_login)
    else
        echo "Warning: could not resolve the dispatcher's account; no fix round or pending hand-off is found in this run." >&2
    fi
}

# Issues /implement was started for in this job. Carried across the
# `exec bash "$0"` tail calls in the environment, like DISPATCH_JOB_START_TS, so
# the run never starts the same story twice when the facts lag behind.
DISPATCH_RUN_STARTED_ISSUES="${DISPATCH_RUN_STARTED_ISSUES:-}"
export DISPATCH_RUN_STARTED_ISSUES

ask_scheduler() {
    local -a extra=()
    if ! inflight_prepare || ! inflight_compute; then
        # Fail closed: without the work in flight the scheduler could start a story that is in review.
        echo "[SCHEDULER] unreadable: the work in flight could not be read" >&2
        SCHEDULER_RESULT="unreadable"; SCHEDULER_ISSUE=""; SCHEDULER_ACTION="null"
        return 0
    fi
    inflight_scheduler_lists
    $DRY_RUN && extra+=(--dry-run)
    # Stories this run skipped or started are unavailable to the decision, but
    # are not work in flight, so they do not count for the WIP limit.
    local unavailable
    unavailable=$(printf '%s\n' $NON_EXECUTABLE_ISSUES $DISPATCH_RUN_STARTED_ISSUES $HAND_OFF_RESUMED_ISSUES \
        | grep -E '^[1-9][0-9]*$' | sort -un | paste -sd, -) || unavailable=""
    [[ -n "$unavailable" ]] && extra+=(--exclude "$unavailable")
    scheduler_next "$IN_IMPLEMENTATION_LIST" "$IN_FLIGHT_LIST" ${extra[@]+"${extra[@]}"}
}

# next_new_work — ask the scheduler and act on its result. It returns only for
# `implement #N`, with NEXT_ISSUE=N; the caller runs /implement #N.
#   refine #N    → one /refine session through run_refine(), which ends the run
#   idle         → no new work, exit 0 (the run log has `[SCHEDULER] idle`)
#   unreadable   → no new work, exit 0 (the run log has `[SCHEDULER] unreadable: ...`)
#   implement #N for a story this run already started or skipped → exit 0
next_new_work() {
    LAST_ACTION="asking the scheduler for new work"
    echo "Asking the scheduler for new work..."
    ask_scheduler
    case "$SCHEDULER_RESULT" in
        refine)
            echo "Scheduler: refine #$SCHEDULER_ISSUE; one refinement session, then the run ends."
            REFINE_ISSUE="$SCHEDULER_ISSUE"
            ISSUE_NUMBER="$SCHEDULER_ISSUE"
            run_refine
            ;;
        implement)
            if [[ " $NON_EXECUTABLE_ISSUES $DISPATCH_RUN_STARTED_ISSUES $HAND_OFF_RESUMED_ISSUES " == *" $SCHEDULER_ISSUE "* ]]; then
                echo "Scheduler: implement #$SCHEDULER_ISSUE, which this run already started or skipped; no new work. Dispatcher exiting cleanly."
                DISPATCH_HANDLED=true
                exit 0
            fi
            NEXT_ISSUE="$SCHEDULER_ISSUE"
            echo "Scheduler: implement #$NEXT_ISSUE"
            ;;
        *)
            echo "No new work: the scheduler result is \"$SCHEDULER_RESULT\". Dispatcher exiting cleanly."
            DISPATCH_HANDLED=true
            exit 0
            ;;
    esac
}

# ─── Utility: /merge and /cleanup, shared by Steps E3/E4 and the resume pass ─
# One merge attempt per PR head (issue #293): when /merge fails, the mid-cycle
# blocker records the head it was tried on. The story stays in the merge step,
# and the resume pass skips it until the PR has a new head or the PO posts a
# standalone `/unblock` line after the blocker. Without this a blocked merge
# would start a model session on every poll.

# /merge and /cleanup start no model session (issue #264): the scripts decide
# from GitHub and git facts alone, so there is no allowance check, no executor
# budget increment and no executor tier. Their step-by-step parity with
# .claude/commands/merge.md and cleanup.md is in
# docs/DISPATCHER-MERGE-CLEANUP-MAP.md.
run_phase_script() {
    local script="$1" label="$2"
    shift 2
    if $DRY_RUN; then
        echo "[DRY RUN] Would run $(basename "$script") $* --repo $REPO ($label, no model session)"
        return 0
    fi
    # Issue #666: the phase starts with a fresh App token, or not at all.
    app_token_require "$label" || exit 1
    bash "$script" "$@" --repo "$REPO"
}

# Merge ownership evidence (docs/MERGE-POLICY.md, issue #264): right after the
# dispatcher's own /implement session, the PR carries a marker naming the head
# that session produced. scripts/dispatcher-merge.sh merges only a head with
# this marker on a comment of the dispatcher's own account, so a head pushed by
# anyone else (a manual /implement, a human) is never merged by the dispatcher.
merge_owner_marker() {
    dispatcher_marker "action=merge-owner pr=$1 head=$2"
}

record_merge_owner() {
    local issue_num="$1" head_before="${2:-}" pr_json pr_number head_sha
    pr_json=$(find_linked_pr_json "$issue_num" 2>/dev/null) || pr_json=""
    pr_number=$(jq -r '.number // empty' <<< "$pr_json" 2>/dev/null)
    head_sha=$(jq -r '.head.sha // empty' <<< "$pr_json" 2>/dev/null)
    if [[ -z "$pr_number" || -z "$head_sha" ]]; then
        echo "Warning: no linked PR head for #$issue_num; merge ownership not recorded (the merge will block)." >&2
        return 0
    fi
    if [[ -n "$head_before" && "$head_sha" == "$head_before" ]]; then
        echo "Note: /implement pushed no new head on PR #$pr_number; merge ownership not recorded for $head_sha." >&2
        return 0
    fi
    local marker attempt
    marker=$(merge_owner_marker "$pr_number" "$head_sha")
    for attempt in 1 2 3; do
        post_comment "$pr_number" "$marker" 1 && return 0  # this loop is the retry
        sleep "${COMMENT_RETRY_DELAY:-2}"
    done
    # Issue #348: leave the marker as an evidence-pending comment, so a later run
    # posts it for exactly this head before the merge (ensure_merge_owner).
    echo "Warning: could not record merge ownership on PR #$pr_number; recording it as pending for head ${head_sha:0:7}." >&2
    local pending
    pending=$(evidence_pending_comment "merge-owner" "$head_sha" "$marker")
    for attempt in 1 2 3; do
        post_comment "$pr_number" "$pending" 1 && return 0
        sleep "${COMMENT_RETRY_DELAY:-2}"
    done
    # Neither form is on GitHub, so no later run could tell that this head is
    # the session's own. Fail the run (an unexpected exit, so the dispatcher
    # sends its dispatcher_error) instead of advancing without ownership.
    echo "Error: could not record merge ownership or its pending copy on PR #$pr_number; stopping before the hand-off so the story does not advance without it." >&2
    # Issue #540: say the true reason on the story now, with the marker the next run
    # reads, so it does not post a neutral blocker that cannot know the cause.
    local cause="${LAST_POST_CAUSE:-unknown}"
    post_blocker_once "$issue_num" "${TARGET_TITLE:-}" "resource" \
        "$(merge_owner_missing_marker "$pr_number" "$head_sha")" \
        "the PO merges PR #$pr_number by hand with /merge $pr_number and then runs /cleanup $pr_number (docs/TAKEOVER-RULES.md → Merge Takeover)" \
        "the merge-owner record could not be written for head ${head_sha:0:7} on PR #$pr_number (the dispatcher's own session pushed it, but the comment write failed after 6 attempts); cause: $cause; the dispatcher does not merge it" \
        "/merge" "$pr_number" "Claude Code or Codex" \
        "the PO runs /cleanup $pr_number (Merge Takeover)" \
        || echo "Warning: could not post the merge-owner blocker on #$issue_num (${LAST_POST_CAUSE:-unknown})." >&2
    return 1
}

# record_failed_session_owner <issue> <head-before> — issue #578 (E10, third case): a
# dispatcher /implement session that exits non-zero may still have pushed a head. That head
# is the dispatcher's own work, so it gets the merge-owner marker (or its evidence-pending
# copy) after the failed-session blocker, and a continued session that pushes nothing still
# reaches the merge. No new head: no marker. A write that fails never changes the failing
# exit code of the run.
record_failed_session_owner() {
    record_merge_owner "$1" "${2:-}" || echo "Warning: the merge owner of the failed session's head on #$1 could not be recorded." >&2
    return 0
}

# ensure_merge_owner <pr> <head> — before a merge: posts a pending owner marker
# for exactly this head (issue #348). 0: go on to the merge script, which still
# decides; 1: the marker is still missing, do not merge in this run.
ensure_merge_owner() {
    local pr_number="$1" head_sha="$2"
    [[ -n "$head_sha" ]] || return 0
    evidence_retry "$pr_number" "merge-owner" "pr$pr_number-${head_sha:0:7}" "$ISSUE_NUMBER" "$TARGET_TITLE" "$head_sha"
    [[ $? -eq 0 ]]
}

# po_merged_decision_pr <pr> — issue #505. 0 when PR <pr> is a decision-document
# PR the PO merged by hand (ADR-011): /merge refuses it, so no `Merge gate:`
# confirmation can exist. All three facts are read from GitHub now: the PR is
# merged and its body closes this story, merged_by is DECISION_BLOCKER_PO_LOGIN,
# and a changed file matches the decision-document rule of dispatcher-merge.sh
# (same regex; keep the two in step). A failed read is not evidence: 1, with
# the reason logged.
po_merged_decision_pr() {
    local pr_number="$1" facts files decision_files
    if ! facts=$(gh api "repos/$REPO/pulls/$pr_number" --jq \
        '[((.merged_at != null) | tostring), (.merged_by.login // ""),
          (((.body // "") | ascii_downcase | test("(closes|fixes|resolves)[[:space:]]+#'"$ISSUE_NUMBER"'\\b")) | tostring)] | join("|")' 2>/dev/null); then
        echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: PR #$pr_number could not be read for the PO-merge check; handled as an unconfirmed merge" >&2
        return 1
    fi
    local merged merger closes
    IFS='|' read -r merged merger closes <<< "$facts"
    [[ "$merged" == "true" && "$closes" == "true" ]] || return 1
    if [[ -z "$merger" ]]; then
        echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: merged_by of PR #$pr_number is not readable; handled as an unconfirmed merge" >&2
        return 1
    fi
    [[ -n "$DECISION_BLOCKER_PO_LOGIN" && "$merger" == "$DECISION_BLOCKER_PO_LOGIN" ]] || return 1
    if ! files=$(gh api --paginate "repos/$REPO/pulls/$pr_number/files?per_page=100" --jq '.[].filename' 2>/dev/null); then
        echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: the changed files of PR #$pr_number could not be read; handled as an unconfirmed merge" >&2
        return 1
    fi
    # Source of the rule: scripts/dispatcher-merge.sh (decision documents, ADR-011).
    decision_files=$(grep -E '^(specs/[0-9]+-[^/]+/|docs/decisions/ADR-[^/]*\.md$)' <<< "$files" || true)
    [[ -n "$decision_files" ]]
}

# settle_merge_confirmation <pr> — after a completed merge: posts a pending
# confirmation once. 0: the confirmation is on the PR (or nothing is pending),
# cleanup may follow; 1: it is still missing. The story then stays in the merge step:
# the next run retries it, and after the give-up blocker it waits for the PO.
settle_merge_confirmation() {
    local pr_number="$1" rc own gave
    evidence_retry "$pr_number" "merge-confirmation" "pr$pr_number" "$ISSUE_NUMBER" "$TARGET_TITLE"
    rc=$?
    [[ $rc -eq 0 ]] || return "$rc"
    # No pending comment does not prove the confirmation exists: the merge
    # script can fail after the merge before it wrote either (for example when
    # the summary cannot be generated). Require the dispatcher's own
    # confirmation (its exact `Merge gate:` line) on the PR.
    if own=$(bot_comments_json "$pr_number") \
        && jq -e 'any(.[]; ((.body // "") | contains("action=evidence-pending") | not)
                           and ((.body // "") | test("(^|\n)Merge gate:")))' <<< "$own" >/dev/null; then
        return 0
    fi
    # Issue #505: the PO merged a decision-document PR by hand; the dispatcher
    # never merges it, so no confirmation is expected. No marker, no failure.
    if po_merged_decision_pr "$pr_number"; then
        echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: PR #$pr_number changes decision documents and the PO merged it; no merge confirmation from the dispatcher is expected"
        return 0
    fi
    # The PO accepted the gap: the give-up blocker was posted and then unblocked.
    gave=$(evidence_gave_up_marker "merge-confirmation-missing" "pr$pr_number")
    if own=$(bot_comments_json "$ISSUE_NUMBER") \
        && jq -e --arg g "$gave" 'any(.[]; (.body // "") | contains($g))' <<< "$own" >/dev/null \
        && ! marker_holds "$ISSUE_NUMBER" "$gave" 0; then
        echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: the missing merge confirmation on PR #$pr_number was waived with /unblock"
        return 0
    fi
    # The give-up blocker stands: no further failure is recorded until /unblock.
    if marker_holds "$ISSUE_NUMBER" "$gave" 0; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$ISSUE_NUMBER: PR #$pr_number is merged but carries no merge confirmation from the dispatcher; retrying stopped after $EVIDENCE_RETRY_MAX runs, waiting for a PO /unblock line"
        return 2
    fi
    echo "${LOG_PREFIX}[RESUME SKIP] #$ISSUE_NUMBER: PR #$pr_number is merged but carries no merge confirmation from the dispatcher; cleanup waits" >&2
    evidence_record_failure "$ISSUE_NUMBER" "$TARGET_TITLE" "merge-confirmation-missing" "pr$pr_number" \
        "the merge confirmation on PR #$pr_number (no confirmation and no pending text exist)" \
        "$pr_number" "$(pr_merged_at "$pr_number")" merge-gate
    rc=$?
    return $(( rc == 0 ? 1 : rc ))
}

# evidence_is_pending <target> <item> — 0 when the dispatcher's own account left
# an evidence-pending comment for <item> on <target>.
evidence_is_pending() {
    local own
    own=$(bot_comments_json "$1") || return 1
    jq -e --arg m "action=evidence-pending item=$2 " \
        'any(.[]; (.body // "") | contains($m))' <<< "$own" >/dev/null
}

pr_is_merged() {
    [[ "$(gh api "repos/$REPO/pulls/$1" --jq '(.merged_at != null) | tostring' 2>/dev/null)" == "true" ]]
}

merge_attempt_marker() {
    dispatcher_marker "action=merge-attempt pr=$1 head=$2"
}

# decision_files_text <space-separated files> — the first 5 files, then
# "and <k> more", so the Slack text cap never cuts the PR number or the
# instruction (issue #502).
decision_files_text() {
    local -a list
    read -r -a list <<< "$1"
    local n=${#list[@]} shown
    if (( n > 5 )); then
        shown="${list[*]:0:5}"
        shown="${shown// /, }, and $((n - 5)) more"
    else
        shown="${list[*]}"
        shown="${shown// /, }"
    fi
    printf '%s' "$shown"
}

run_merge_or_block() {
    local pr_number="$1" head_sha="$2" marker=""
    [[ -n "$head_sha" ]] && marker=$(merge_attempt_marker "$pr_number" "$head_sha")
    LAST_ACTION="running the merge script for PR #$pr_number"
    # The script's stderr is kept for the decision-document blocker (issue #502)
    # and passed on unchanged.
    local merge_err merge_rc=0
    merge_err=$(mktemp) || merge_err=/dev/null
    run_phase_script "$MERGE_SCRIPT" "/merge" --pr "$pr_number" 2>"$merge_err" || merge_rc=$?
    [[ "$merge_err" == /dev/null ]] || cat "$merge_err" >&2
    if [[ $merge_rc -ne 0 ]]; then
        # The script exits 1 after a completed merge only when the confirmation
        # comment was not posted. That is not a merge blocker (#348): the
        # evidence-pending comment it left is retried by settle_merge_confirmation.
        # Only when the script left the pending comment: a failure before it
        # (for example the summary generation) must still block.
        if pr_is_merged "$pr_number" && evidence_is_pending "$pr_number" "merge-confirmation"; then
            echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: PR #$pr_number is merged but its confirmation comment was not posted; retried on a later run"
            return 0
        fi
        if [[ $merge_rc -eq 3 ]]; then
            # Exit 3: the PR changes decision documents; the PO merges it
            # personally (ADR-011). A planned step, not a failure (issue #502).
            local files cause
            files=$(sed -n 's/^.*Files: //p' "$merge_err" | head -n 1)
            files=$(decision_files_text "$files")
            cause="PR #$pr_number changes decision documents (ADR-011): ${files:-(files not reported)}. The PO reviews and merges it personally in GitHub. This is a planned step, not a failure."
            post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "merge" "$marker" "$cause" \
                "The PO has reviewed and merged PR #$pr_number in GitHub, then replies with a line that is exactly /unblock." \
                "waiting for the PO to review and merge PR #$pr_number; the story stays in the merge step" \
                "/unblock" "$ISSUE_NUMBER" "a reply on GitHub" \
                "the dispatcher continues after the PO has reviewed and merged PR #$pr_number in GitHub"
        else
            post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "merge" "$marker" "" "" "" \
                "/merge" "$pr_number"
        fi
        [[ "$merge_err" == /dev/null ]] || rm -f "$merge_err"
        DISPATCH_HANDLED=true
        exit 1
    fi
    [[ "$merge_err" == /dev/null ]] || rm -f "$merge_err"
    echo "✓ /merge completed for PR #$pr_number"
}

# cleanup_evidence_recorded <issue> — 0 when the dispatcher's own account left
# the cleanup closing summary on the story, or left its pending copy and the
# story carries the label that leads a later run back to it.
cleanup_evidence_recorded() {
    local own
    own=$(bot_comments_json "$1") || return 1
    if jq -e 'any(.[]; (.body // "") | test("(^|\n)Command: cleanup\n"))' <<< "$own" >/dev/null; then
        return 0
    fi
    jq -e 'any(.[]; (.body // "") | contains("action=evidence-pending item=cleanup-summary "))' <<< "$own" >/dev/null \
        && label_pending_cleanup "$1"
}

finish_story() {
    LAST_ACTION="invoking /cleanup for #$ISSUE_NUMBER"
    echo ""
    echo "── E4: /cleanup for #$ISSUE_NUMBER ─────────────────────────────────────"
    # Issue #478: no "Done" is written; the board writer shows it from the
    # merged PR. /cleanup runs from the merged-PR fact alone.
    # Cleanup failure is non-fatal: the PR is merged; log and continue to loop.
    if ! run_phase_script "$CLEANUP_SCRIPT" "/cleanup" --issue "$ISSUE_NUMBER"; then
        echo "Warning: /cleanup failed for #$ISSUE_NUMBER; the PR is merged but cleanup did not complete." >&2
        # Issue #348: when neither the closing summary nor its labelled pending
        # text is on the story, nothing leads a later run back to it. While the
        # story stays open with its merged PR, the finish step of the next run
        # (scripts/lib/in-flight.sh) reruns cleanup, until the give-up limit.
        if ! cleanup_evidence_recorded "$ISSUE_NUMBER"; then
            local rc=0 merged_pr merged_at=""
            merged_pr=$(find_merged_linked_pr "$ISSUE_NUMBER" 2>/dev/null || true)
            [[ -z "$merged_pr" ]] || merged_at=$(pr_merged_at "$merged_pr")
            evidence_record_failure "$ISSUE_NUMBER" "$TARGET_TITLE" "cleanup-summary-unrecorded" "issue$ISSUE_NUMBER" \
                "the cleanup closing summary on #$ISSUE_NUMBER (neither it nor a pending copy could be posted)" \
                "$ISSUE_NUMBER" "$merged_at" cleanup-summary || rc=$?
            if [[ $rc -eq 1 ]]; then
                echo "${LOG_PREFIX}[RESUME] #$ISSUE_NUMBER: the cleanup closing summary is not on GitHub; the next run reruns cleanup" >&2
                return 0
            fi
        fi
    fi
    echo "✓ Story #$ISSUE_NUMBER completed (Done)."

    # Feature/epic closure check (issue #179)
    LAST_ACTION="feature/epic closure check after #$ISSUE_NUMBER Done"
    notify_closure_if_complete "$ISSUE_NUMBER" || true
}

# ─── Utility: hand a story to the Codex review loop after /implement (#293) ──
# For a story whose executor has a CODEX_REVIEW_LOOP_ROUTING row. The
# dispatcher starts no /review session, adds nothing to a review budget and
# posts no review request (/implement posts it, issue #292). It writes no board
# status (issue #478): the non-draft PR is the fact the board writer shows as
# "In review" in the same run. It only checks the session's outcome:
#   - no linked open PR, or a draft PR: mid-cycle blocker for /implement,
#     exit 1;
#   - a fix round that is due on the head the PR already had before the
#     session means the session pushed no commit. The blocker records that
#     head, so the same findings do not start a session on every poll. This
#     holds whatever status the session left the story in. Exceptions (issue
#     #357, no_push_round_is_expected): a round that declared a decision
#     blocker, and the post-waiver round once the session has posted a review
#     request after the PO's /unblock; the post-waiver round without that
#     request gets a blocker naming the missing request;
#   - a fix round that is due on a new head means Codex answered, and the
#     bookkeeping job acted, while the session was still running. Nothing is
#     written and nothing is recorded: the next run starts that fix round.
#
# Argument: the PR head before the /implement session, or empty when the story
# had no open PR then.

continue_attempt_marker() {
    dispatcher_marker "action=continue-attempt pr=$1 head=$2"
}

fix_round_attempt_marker() {
    dispatcher_marker "action=fix-round-attempt pr=$1 head=$2"
}

# A pending hand-off is matched by PR, not by head. Since issue #478 no new
# pending marker is posted (no status write can fail); one left by an earlier
# run is cancelled by the "done" marker the resume pass posts, so it is
# completed once. hand_off_pending_marker is the marker those runs wrote; the
# one rule (in_flight.py hand_off_pending) matches it up to `head=`.
hand_off_pending_marker() {
    dispatcher_marker "action=hand-off-pending pr=$1 head=$2"
}

hand_off_done_marker() {
    dispatcher_marker "action=hand-off-done pr=$1"
}

# hand_off_pending_facts <issue> <pr> — the one pending hand-off rule, `hpw
# dispatcher in-flight hand-off` (in_flight.py hand_off_pending, issue #648),
# for PR <pr> on story <issue>: the newest own pending marker for the PR, any
# head, with no later done marker and no later PO /unblock. Sets HAND_OFF_JSON
# to its fields (`pending`, `word`, `pending_at`). 0 when read; 3 when the
# login or the story's comments cannot be read, and HAND_OFF_JSON is empty
# (fail closed: the caller completes nothing).
HAND_OFF_JSON=""

hand_off_pending_facts() {
    local issue_num="$1" pr_number="$2" story_comments out
    HAND_OFF_JSON=""
    resolve_dispatcher_login || return 3
    story_comments=$(gh api --paginate "repos/$REPO/issues/$issue_num/comments?per_page=100" 2>/dev/null \
        | jq -s 'add // []') || return 3
    # The comment list goes through stdin, not the argument list, so a long thread fits.
    out=$(jq -c --argjson pr "$pr_number" '{pr: {number: $pr}, story_comments: .}' <<< "$story_comments" \
        | "$HPW_BIN" dispatcher in-flight hand-off --dispatcher "${DISPATCHER_MARKER_LOGINS:-$DISPATCHER_LOGIN}" \
            2>/dev/null) || return 3
    HAND_OFF_JSON="$out"
}

# complete_pending_hand_off <issue> <item-id> <pr> <draft> — posts the "done"
# marker for a story whose earlier hand-off is still pending (a marker left by
# a run before issue #478, when the "In review" write failed). No board status
# is written: the board writer shows the non-draft PR as "In review". Does
# nothing when the PR is a draft, when the one rule (hand_off_pending_facts)
# finds no pending hand-off, or when its facts cannot be read. A story it
# handled is not started as new work in this run; when the marker cannot be
# posted the story is also kept out of the next-story search.
HAND_OFF_RESUMED_ISSUES=""

complete_pending_hand_off() {
    local issue_num="$1" item_id="$2" pr_number="$3" pr_draft="$4"
    [[ "$pr_draft" != "true" ]] || return 0
    if ! hand_off_pending_facts "$issue_num" "$pr_number"; then
        echo "Warning: could not read the hand-off markers on #$issue_num; treating them as absent." >&2
        return 0
    fi
    [[ "$(jq -r '.pending' <<< "$HAND_OFF_JSON")" == "true" ]] || return 0

    echo "${LOG_PREFIX}[RESUME] #$issue_num: completing the hand-off on PR #$pr_number"
    HAND_OFF_RESUMED_ISSUES="${HAND_OFF_RESUMED_ISSUES:+$HAND_OFF_RESUMED_ISSUES }$issue_num"
    if post_comment "$issue_num" "## Recovery Comment
Detected: a pending hand-off for #$issue_num on PR #$pr_number.
Action: the hand-off is complete; PR #$pr_number is ready for review, and the board writer shows the story's status.

$(hand_off_done_marker "$pr_number")"; then
        RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
    else
        echo "Warning: could not post the hand-off done marker on #$issue_num; the hand-off is retried on the next run." >&2
        NON_EXECUTABLE_ISSUES="${NON_EXECUTABLE_ISSUES:+$NON_EXECUTABLE_ISSUES }$issue_num"
    fi
    return 0
}

# Whether a fix round that pushed no commit is expected (issue #357). Sets
# NO_PUSH_ROUND_REASON and returns 0 when the story's latest decision blocker
# was declared during the session (different from $1, the latest one before it)
# and is still open: only Out of scope findings remain. Returns 0 as well when
# the PO's /unblock follows the latest blocker: the post-waiver round has
# nothing left to fix, but only while no later findings result has moved the
# story back to implementation (a waiver already consumed by an earlier round
# does not excuse a later unrelated Blocker). Returns 1 otherwise, and when the
# comments cannot be read.
NO_PUSH_ROUND_REASON=""
NO_PUSH_ROUND_MISSING_REQUEST=false

# codex_review_trigger_phrase — CODEX_REVIEW_TRIGGER_PHRASE from
# REVIEW_POLICY_FILE, lowercased; prints nothing when it cannot be read.
codex_review_trigger_phrase() {
    sed -n 's/^CODEX_REVIEW_TRIGGER_PHRASE = "\(.*\)"[[:space:]]*$/\1/p' "$REVIEW_POLICY_FILE" 2>/dev/null \
        | head -n 1 | tr '[:upper:]' '[:lower:]'
}

# review_request_after <pr> <time> — 0 when a PR conversation comment by a
# non-Bot account, created after <time>, has the trigger phrase as its first
# line (is_codex_review_request in review_policy.py). 1 otherwise, and when the
# phrase or the comments cannot be read.
review_request_after() {
    local pr_number="$1" since="$2" phrase count
    phrase=$(codex_review_trigger_phrase)
    [[ -n "$phrase" ]] || return 1
    count=$(gh api --paginate "repos/$REPO/issues/$pr_number/comments?per_page=100" 2>/dev/null \
        | jq -rs --arg phrase "$phrase" --arg since "$since" '
            [add // [] | .[]
             | select((.user.type // "") != "Bot" and (.created_at // "") > $since
                      and (((.body // "") | gsub("^\\s+"; "") | split("\n")[0]
                            | gsub("^\\s+|\\s+$"; "") | ascii_downcase) == $phrase))]
            | length') || return 1
    [[ -n "$count" && "$count" != "0" ]]
}

no_push_round_is_expected() {
    local blocker_before="$1" pr_number="${2:-}" blocker_json created unblocked unblocked_at login moved_after
    NO_PUSH_ROUND_REASON=""
    NO_PUSH_ROUND_MISSING_REQUEST=false
    blocker_json=$(latest_decision_blocker_json "$ISSUE_NUMBER") || return 1
    [[ -n "$blocker_json" ]] || return 1
    created=$(jq -r '.created_at' <<< "$blocker_json")
    unblocked=$(jq -r '.unblocked' <<< "$blocker_json")
    if [[ "$unblocked" == "true" ]]; then
        unblocked_at=$(jq -r '.unblocked_at' <<< "$blocker_json")
        login=$(bookkeeping_login)
        [[ -n "$login" && -n "$pr_number" ]] || return 1
        moved_after=$(marker_list_json "$pr_number" "$BOOKKEEPING_FIX_MARKER" bookkeeping) || return 1
        moved_after=$(jq -r --arg since "$unblocked_at" '[.[] | select(.created_at > $since)] | length' <<< "$moved_after") || return 1
        [[ "$moved_after" == "0" ]] || return 1
        # The round ends only with a fresh review request: the head's latest
        # review event is still the waived findings result, so without a newer
        # request the bookkeeping job would act on it again and the attempt
        # marker below would never be superseded.
        if ! review_request_after "$pr_number" "$unblocked_at"; then
            NO_PUSH_ROUND_MISSING_REQUEST=true
            return 1
        fi
        NO_PUSH_ROUND_REASON="post-waiver round: the PO's /unblock follows the decision blocker"
        return 0
    fi
    if [[ "$created" != "$blocker_before" ]]; then
        NO_PUSH_ROUND_REASON="waiting for the PO's decision"
        return 0
    fi
    return 1
}

hand_off_to_codex_review_loop() {
    local head_before="${1:-}" blocker_before="${2:-}"
    local reviewer="${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]}"
    local pr_json pr_number pr_draft pr_head
    LAST_ACTION="hand-off to the Codex review loop for #$ISSUE_NUMBER"
    pr_json=$(find_linked_pr_json "$ISSUE_NUMBER")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_draft=$(jq -r '.draft // false' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")

    if $DRY_RUN; then
        local pr_label="the PR /implement opens"
        [[ -n "$pr_number" ]] && pr_label="PR #$pr_number"
        echo "[DRY RUN] Would hand #$ISSUE_NUMBER to the Codex review loop ($reviewer) on $pr_label: no /review session and no board status write"
        return 0
    fi

    if [[ -z "$pr_number" ]]; then
        # Issue #533: a session that ended without a PR because the story has an
        # open Blocked Declaration from a session or a person keeps that
        # declaration as the record: no second blocker, no po_blocker event, no
        # failed run. An unreadable answer keeps the blocker below (fail closed).
        local session_blocker="" session_blocker_rc=0
        session_blocker=$(DECISION_BLOCKER_PO_LOGIN="${DECISION_BLOCKER_PO_LOGIN:-}" \
            "$HPW_BIN" dispatcher session-blocker read --repo "$REPO" --issue "$ISSUE_NUMBER" 2>/dev/null) \
            || session_blocker_rc=$?
        if [[ $session_blocker_rc -eq 0 ]] \
                && [[ "$(jq -r '.outcome // empty' <<< "$session_blocker" 2>/dev/null)" == "open_blocker" ]]; then
            echo "[HANDOFF] #$ISSUE_NUMBER: /implement ended without a PR; open Blocked Declaration (Type: $(jq -r '.type' <<< "$session_blocker")) from $(jq -r '.declared_by' <<< "$session_blocker"): $(jq -r '.url' <<< "$session_blocker"); no dispatcher blocker"
            return 0
        fi
        # Issue #507: a session whose result is a finding (a trusted Session
        # Summary with `Next: finding`) opens no PR by design: no blocker, no
        # po_blocker event, no failed run. The PO reads the finding and closes.
        if [[ $session_blocker_rc -eq 0 ]] \
                && [[ "$(jq -r '.outcome // empty' <<< "$session_blocker" 2>/dev/null)" == "finding" ]]; then
            echo "[HANDOFF] #$ISSUE_NUMBER: /implement ended without a PR; finding recorded in $(jq -r '.url' <<< "$session_blocker"); no dispatcher blocker, ready to read and close"
            return 0
        fi
        echo "Error: No linked open PR found for #$ISSUE_NUMBER after /implement." >&2
        post_failed_session_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement"
        DISPATCH_HANDLED=true
        exit 1
    fi
    if [[ "$pr_draft" == "true" ]]; then
        if pr_conflicts_with_main "$pr_number"; then
            echo "Error: PR #$pr_number for #$ISSUE_NUMBER is still a draft after /implement: it conflicts with main, so no CI run can start." >&2
            post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement" "" \
                "PR #$pr_number conflicts with main (merge conflict with main); GitHub starts no CI run for a conflicting PR, so the required pytest check cannot run until it is resolved" \
                "the PR branch is merged with main and the conflict resolved" "" \
                "/implement" "$ISSUE_NUMBER" "Claude Code or Codex" \
                "the PR conflict with main is resolved on the PR branch; the PO then replies /unblock on #$ISSUE_NUMBER and the dispatcher resumes the story"
        else
            echo "Error: PR #$pr_number for #$ISSUE_NUMBER is still a draft after /implement." >&2
            post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement"
        fi
        DISPATCH_HANDLED=true
        exit 1
    fi

    # Findings already recorded on the new head (the one fix-round rule, issue
    # #652); facts that cannot be read count as no findings, as before.
    local due=false
    if [[ -n "$pr_head" ]] && fix_round_facts "$ISSUE_NUMBER" "$pr_number" "$pr_head"; then
        due=$(jq -r '.due == true' <<< "$FIX_ROUND_JSON")
    fi

    # A session that pushed nothing would otherwise be handed off, and the
    # bookkeeping job would act on the same head and start the same round again.
    if $due && [[ -n "$head_before" && "${head_before,,}" == "${pr_head,,}" ]] \
            && no_push_round_is_expected "$blocker_before" "$pr_number"; then
        # A round with only Out of scope findings (the session declared a
        # decision blocker) or the post-waiver round (the PO's /unblock follows
        # the blocker) pushes nothing by design (issue #357). Record the attempt
        # so the round does not start again on this head.
        post_comment "$ISSUE_NUMBER" "Dispatcher: /implement completed on PR #$pr_number at head ${pr_head:0:7} without a new commit ($NO_PUSH_ROUND_REASON); no further fix round starts on this head until the PR has a new head or the PO posts /unblock.

$(fix_round_attempt_marker "$pr_number" "$pr_head")" \
            || echo "Warning: could not record the fix-round attempt for PR #$pr_number head ${pr_head:0:7}; the next run may start the round again." >&2
        if [[ "$NO_PUSH_ROUND_REASON" == "waiting for the PO's decision" ]]; then
            echo "#$ISSUE_NUMBER: the round pushed nothing and waits for the PO's decision."
            echo "[HANDOFF] #$ISSUE_NUMBER: waiting for the PO on PR #$pr_number; no review request, no status change"
            return 0
        fi
        due=false
    fi
    if $due && [[ -n "$head_before" && "${head_before,,}" == "${pr_head,,}" ]] && $NO_PUSH_ROUND_MISSING_REQUEST; then
        echo "Error: the post-waiver /implement for #$ISSUE_NUMBER pushed nothing and posted no review request on PR #$pr_number after the PO's /unblock." >&2
        post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement" \
            "$(fix_round_attempt_marker "$pr_number" "$pr_head")" \
            "the post-waiver /implement pushed no commit and posted no review request on PR #$pr_number after the PO's /unblock; the latest Codex result on head ${pr_head:0:7} is still the waived findings" \
            "a review request for head ${pr_head:0:7} is posted on PR #$pr_number and the PO posts /unblock" "" \
            "/implement" "$ISSUE_NUMBER" "Claude Code or Codex" \
            "the review request for head ${pr_head:0:7} is posted on PR #$pr_number; the PO then replies /unblock on #$ISSUE_NUMBER and the dispatcher resumes the story"
        DISPATCH_HANDLED=true
        exit 1
    fi
    if $due && [[ -n "$head_before" && "${head_before,,}" == "${pr_head,,}" ]]; then
        echo "Error: /implement for #$ISSUE_NUMBER pushed no new commit to PR #$pr_number; the findings recorded for head ${pr_head:0:7} are still open." >&2
        post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement" \
            "$(fix_round_attempt_marker "$pr_number" "$pr_head")"
        DISPATCH_HANDLED=true
        exit 1
    fi

    # The non-draft PR keeps the story out of new work (scripts/lib/in-flight.sh),
    # so no status write is needed to stop a second /implement (issue #478).
    if $due; then
        echo "#$ISSUE_NUMBER: findings are already recorded for the new head ${pr_head:0:7}; the next run starts the fix round."
    fi
    echo "[HANDOFF] #$ISSUE_NUMBER: handed to the Codex review loop ($reviewer) on PR #$pr_number; no /review session started"
}

# ─── Resume pass (issue #293) ─────────────────────────────────────────────────
# Runs once at the start of every run, before new work, and decides everything
# from GitHub facts read now: the linked PR, its merge gates and comment
# markers, through scripts/lib/in-flight.sh and `hpw dispatcher in-flight plan`
# (issue #475). No board status chooses a story; moving a card starts nothing.
# Order: the merge step (and the finish step), then due fix rounds, then
# hand-offs that are still pending, then the review step, then conflict rounds
# (issue #409). A story whose spec record is stale gets no fix round, conflict
# round, /review or /merge (resume_session_allowed, F2.7).
#
# load_story_context sets the per-story globals the session helpers read
# (ISSUE_NUMBER, TARGET_*, EXECUTOR_LABEL). It returns 1 with
# STORY_SKIP_REASON set when the item is not an executable story with a known
# executor: label.

RESUME_SESSIONS=0
STORY_SKIP_REASON=""
STORY_EXECUTOR_LABEL_COUNT=0
LOG_PREFIX=""
$DRY_RUN && LOG_PREFIX="[DRY RUN] "

load_story_context() {
    local issue_num="$1" item_id="$2" detail lbl
    STORY_SKIP_REASON=""
    TARGET=$(gh api "repos/$REPO/issues/$issue_num") || {
        STORY_SKIP_REASON="the issue could not be read"; return 1
    }
    ISSUE_NUMBER="$issue_num"
    TARGET_TITLE=$(echo "$TARGET" | jq -r '.title')
    TARGET_BODY=$(echo "$TARGET" | jq -r '.body // ""')
    TARGET_LABELS=$(echo "$TARGET" | jq -r '[.labels[].name] | join(" ")')
    TARGET_NATIVE_TYPE=$(echo "$TARGET" | jq -r '.type.name? // ""')
    if ! detail=$(admission_issue_type "$TARGET_LABELS" "$TARGET_NATIVE_TYPE"); then
        STORY_SKIP_REASON="not an executable Story, Task, or Bug ($detail)"
        return 1
    fi
    admission_executor "$TARGET_LABELS" || true
    if [[ -z "$EXECUTOR_LABEL" || -z "${EXECUTOR_ROUTING[$EXECUTOR_LABEL]+x}" ]]; then
        STORY_SKIP_REASON="no known executor: label"
        return 1
    fi
}

# ─── Stale spec record (issue #475, F2.7) ────────────────────────────────────
# Before a fix round, conflict round, /review or /merge starts, the facts of
# `hpw dispatcher facts read` (#283) are read once per run. A story whose spec
# record is older than its Epic's current spec commit gets no such session
# until it is re-refined; the scheduler chooses that (#473, step 2). When the
# facts cannot be read, no such session starts in this run. Finishing a merged
# PR starts no session and is not held back.
RESUME_FACTS_STATE=""   # "", read or unreadable
RESUME_FACTS_JSON=""
RESUME_FACTS_ERROR=""

read_resume_facts() {
    [[ -z "$RESUME_FACTS_STATE" ]] || return 0
    local out rc=0
    out=$("$HPW_BIN" dispatcher facts read --repo "$REPO" 2>/dev/null) || rc=$?
    if [[ $rc -eq 0 ]] && jq -e 'type == "object" and .result == "read"' <<< "$out" >/dev/null 2>&1; then
        RESUME_FACTS_STATE=read
        RESUME_FACTS_JSON="$out"
    else
        RESUME_FACTS_STATE=unreadable
        RESUME_FACTS_ERROR=$(jq -r '.error // empty' <<< "$out" 2>/dev/null || true)
        [[ -n "$RESUME_FACTS_ERROR" ]] || RESUME_FACTS_ERROR="hpw dispatcher facts read exited $rc"
        echo "${LOG_PREFIX}[RESUME SKIP] facts unreadable: $RESUME_FACTS_ERROR; no in-flight session in this run" >&2
    fi
}

# resume_session_allowed <issue> — 0 when a fix round, conflict round, /review
# or /merge may start for the story; 1 (with the log line) when its spec
# record is stale or its facts cannot be read.
resume_session_allowed() {
    local issue_num="$1" entry reason record_commit epic_commit
    read_resume_facts
    [[ "$RESUME_FACTS_STATE" == "read" ]] || return 1
    entry=$(jq -c --argjson n "$issue_num" '[.issues[]? | select(.number == $n)][0] // empty' <<< "$RESUME_FACTS_JSON")
    # No entry: no parent Epic or no merged spec; such a story is never stale (#283).
    [[ -n "$entry" ]] || return 0
    reason=$(jq -r '[.reasons[]? | select(startswith("unreadable:"))][0] // empty' <<< "$entry")
    if [[ -n "$reason" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: facts unreadable (${reason#unreadable: }); trying again on the next run" >&2
        return 1
    fi
    if [[ "$(jq -r '.stale // false' <<< "$entry")" == "true" ]]; then
        record_commit=$(jq -r '.record.commit // "none"' <<< "$entry")
        epic_commit=$(jq -r --argjson e "$(jq '.epic // 0' <<< "$entry")" \
            '[.epics[]? | select(.number == $e)][0].spec.commit // "unknown"' <<< "$RESUME_FACTS_JSON")
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: stale spec record (${record_commit:0:7} is older than the Epic's ${epic_commit:0:7}); no fix round, conflict round, /review or /merge until it is re-refined"
        return 1
    fi
    return 0
}

# A story in the merge step (issue #475): an open, non-draft linked PR whose
# merge gates pass on its current head, ignoring mergeability (in-flight.sh), or
# a story whose linked PR is already merged (finish). The merge gates inside
# /merge still decide whether the PR merges.
resume_in_merge_story() {
    local issue_num="$1" item_id="$2"
    local pr_json pr_number pr_draft pr_head merged_pr
    if ! load_story_context "$issue_num" "$item_id"; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: $STORY_SKIP_REASON" >&2
        return 0
    fi
    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_draft=$(jq -r '.draft // false' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")

    if [[ -n "$pr_number" && "$pr_draft" != "true" ]]; then
        resume_session_allowed "$issue_num" || return 0
        if [[ -n "$pr_head" ]] && marker_holds "$issue_num" "$(merge_attempt_marker "$pr_number" "$pr_head")" 0; then
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: /merge was already tried on PR #$pr_number at head ${pr_head:0:7}; waiting for a new head or a PO /unblock line"
            return 0
        fi
        # Issue #409: a conflicting PR gets no /merge. A failed read keeps
        # today's path: the merge gate reads the PR itself and decides.
        local mergeability
        if mergeability=$(pr_mergeability "$pr_number"); then
            case "$mergeability" in
                unknown)
                    echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: GitHub has not computed mergeability for PR #$pr_number yet; trying again on the next run"
                    return 0 ;;
                conflicting)
                    if is_review_loop_story; then
                        # No /merge for a conflicting PR; the rule decides
                        # whether a conflict round is owed (issue #449).
                        check_review_loop_pr "$issue_num" "$item_id" "Mergeable" "$pr_number" || true
                    else
                        block_merge_conflict "$issue_num" "$pr_number" "$pr_head"
                    fi
                    return 0 ;;
            esac
        fi
        if ! ensure_merge_owner "$pr_number" "$pr_head"; then
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: the merge owner marker for PR #$pr_number at head ${pr_head:0:7} is still missing; /merge waits for the retry"
            return 0
        fi
        # Issue #406: a head with no merge-owner evidence (after ensure_merge_owner
        # posted a pending copy) was pushed outside a dispatcher session. The
        # gate in dispatcher-merge.sh would refuse it: say so once, run no /merge.
        # Evidence that cannot be read runs no /merge either (issue #651).
        if [[ -n "$pr_head" ]]; then
            local evidence_rc=0
            head_merge_owner_evidence "$pr_number" "$pr_head" || evidence_rc=$?
            if [[ $evidence_rc -eq 3 ]]; then
                echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: could not read the merge-owner evidence on PR #$pr_number at head ${pr_head:0:7}; the next run decides again"
                return 0
            fi
            if [[ $evidence_rc -ne 0 ]]; then
                block_ownerless_head "$issue_num" "$pr_number" "$pr_head" in-merge
                return 0
            fi
        fi
        echo ""
        echo "${LOG_PREFIX}[RESUME] #$issue_num: /merge PR #$pr_number"
        RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
        run_merge_or_block "$pr_number" "$pr_head"
        refresh_board_after_resumed_story
        settle_merge_confirmation "$pr_number" || return 0
        finish_story
        return 0
    fi

    # The finish step is the in-flight plan's answer for the PR facts read again here (issue #708).
    merged_pr=$(find_merged_linked_pr "$issue_num" "$pr_json")
    if [[ -n "$merged_pr" ]]; then
        echo ""
        echo "${LOG_PREFIX}[RESUME] #$issue_num: PR #$merged_pr is already merged; Done and /cleanup"
        RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
        refresh_board_after_resumed_story
        settle_merge_confirmation "$merged_pr" || return 0
        finish_story
        return 0
    fi

    # No open non-draft PR and no merged PR: nothing is in the merge step. The
    # retired in-merge-without-pr blocker reported a board status that no PR
    # fact supports (issue #475).
}

# A review-loop story with a fix round due (issue #475): the bookkeeping job recorded findings
# on the PR's current head. The story already holds its place within the WIP
# limit, so the WIP and file-overlap checks are not run against it again; the
# allowance check inside invoke_executor_command() still applies.
resume_fix_round() {
    local issue_num="$1" item_id="$2"
    local pr_json pr_number pr_draft pr_head round attempt_marker blocker_before fix_rc=0
    load_story_context "$issue_num" "$item_id" || return 0
    [[ "$STORY_EXECUTOR_LABEL_COUNT" -eq 1 && -n "${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]:-}" ]] || return 0

    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_draft=$(jq -r '.draft // false' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")
    [[ -n "$pr_number" && -n "$pr_head" ]] || return 0

    # The one fix-round rule (issue #652). Facts that cannot be read decide
    # nothing this run: no fix round, no hand-off, no conflict round.
    fix_round_facts "$issue_num" "$pr_number" "$pr_head" || fix_rc=$?
    if [[ $fix_rc -ne 0 ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: could not read the fix-round facts on PR #$pr_number at head ${pr_head:0:7}; the next run decides again"
        return 0
    fi
    if [[ "$(jq -r '.due' <<< "$FIX_ROUND_JSON")" != "true" ]]; then
        # No fix round is due. If an earlier hand-off could not write
        # "In review", finish it now; otherwise the bookkeeping job would
        # never act on Codex's answer.
        complete_pending_hand_off "$issue_num" "$item_id" "$pr_number" "$pr_draft"
        [[ " $HAND_OFF_RESUMED_ISSUES " == *" $issue_num "* ]] && return 0
        # Issue #449: the rule decides from the PR as it is now: an owed
        # conflict round, or one blocker for a clean head with no merge owner.
        check_review_loop_pr "$issue_num" "$item_id" "In implementation" "$pr_number" || true
        return 0
    fi

    # One marker per head: the count is the number of this round.
    round=$(jq -r '.heads | length' <<< "$FIX_ROUND_JSON")
    if [[ "$round" -gt "$CODEX_FIX_ROUND_MAX" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: fix round $round on PR #$pr_number is above the maximum of $CODEX_FIX_ROUND_MAX; no session started"
        post_blocker_once "$issue_num" "$TARGET_TITLE" "resource" \
            "$(dispatcher_marker "action=fix-round-max pr=$pr_number")" \
            "the findings on PR #$pr_number are fixed by hand, or CODEX_FIX_ROUND_MAX is raised and the PO posts /unblock" \
            "PR #$pr_number has had $CODEX_FIX_ROUND_MAX automatic fix rounds and Codex still has findings on head ${pr_head:0:7}; branch and commits intact" \
            "/implement" "$issue_num" "Claude Code or Codex" \
            "the PO replies /unblock on #$issue_num and the dispatcher continues (or raises CODEX_FIX_ROUND_MAX first)"
        return 0
    fi

    # Attempted: the attempt marker for this head holds (a later PO /unblock
    # lifts it) and no newer findings marker for the head supersedes it (issue
    # #357: after the post-waiver no-push round a new Blocker that Codex finds
    # on the unchanged head must start a round).
    attempt_marker=$(fix_round_attempt_marker "$pr_number" "$pr_head")
    if [[ "$(jq -r '.attempted' <<< "$FIX_ROUND_JSON")" == "true" ]]; then
        # A round that ended without a push (issue #357) records its attempt
        # before the "In review" write; if that write failed, the pending
        # hand-off is finished here, without a new /implement, or the story
        # would stay "In implementation" for good. The one rule matches it by
        # PR, not by head (issue #648, as #478).
        complete_pending_hand_off "$issue_num" "$item_id" "$pr_number" "$pr_draft"
        [[ " $HAND_OFF_RESUMED_ISSUES " == *" $issue_num "* ]] && return 0
        # Issue #449: a completed fix round on this head does not hide an owed
        # conflict round or a head left without a merge owner.
        check_review_loop_pr "$issue_num" "$item_id" "In implementation" "$pr_number" && return 0
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: the fix round was already tried on PR #$pr_number at head ${pr_head:0:7}; waiting for a new head or a PO /unblock line"
        return 0
    fi

    resume_session_allowed "$issue_num" || return 0
    echo ""
    echo "${LOG_PREFIX}[RESUME] #$issue_num: fix round $round of $CODEX_FIX_ROUND_MAX, /implement on PR #$pr_number"
    RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
    LAST_ACTION="invoking /implement for #$issue_num (fix round $round)"
    # The allowance check must not put this story back to "Ready for
    # implementation": it is unfinished work that holds its place.
    FIX_ROUND_SESSION=true
    blocker_before=$(decision_blocker_created_at "$issue_num")
    FIX_ROUND_START_HEAD="$pr_head"
    FIX_ROUND_BLOCKER_BEFORE="$blocker_before"
    local session_rc=0
    invoke_executor_command "implement" "$issue_num" || session_rc=$?
    [[ $session_rc -eq $CLAUDE_LIMIT_STOP_RC ]] && pause_at_usage_limit "implement" "$issue_num" "$issue_num"
    if [[ $session_rc -ne 0 ]]; then
        check_and_notify_decision_blocker "$issue_num" "$TARGET_TITLE"
        post_failed_session_blocker "$issue_num" "$TARGET_TITLE" "implement" "$attempt_marker"
        record_failed_session_owner "$issue_num" "$pr_head"
        DISPATCH_HANDLED=true
        exit 1
    fi
    FIX_ROUND_SESSION=false
    echo "✓ /implement completed for #$issue_num"
    notify_open_decision_blocker "$issue_num" "$TARGET_TITLE"
    record_merge_owner "$issue_num" "$pr_head" || exit 1
    hand_off_to_codex_review_loop "$pr_head" "$blocker_before"
}

# Continue step (issue #578, E10): a draft PR left by a failed /implement session (after the
# PO's /unblock) or by a silent stop (a green pytest check older than CONTINUE_DRAFT_AFTER_MINUTES,
# no hand-off) gets /implement again on its existing branch and PR. `hpw dispatcher in-flight plan`
# decides which stories are listed; this step re-reads the PR, records one attempt marker per head
# before the session, and ends a failed session as any failed /implement session ends.
resume_continue_draft() {
    local issue_num="$1" item_id="$2" entry reason minutes
    local pr_json pr_number pr_draft pr_head attempt_marker blocker_before
    load_story_context "$issue_num" "$item_id" || return 0
    entry=$(jq -c --argjson n "$issue_num" '[.continue[]? | select(.number == $n)][0] // empty' <<< "$INFLIGHT_JSON")
    reason=$(jq -r '.reason // empty' <<< "$entry")
    minutes=$(jq -r '.minutes // empty' <<< "$entry")
    if [[ "$STORY_EXECUTOR_LABEL_COUNT" -ne 1 || -z "${EXECUTOR_LABEL:-}" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: draft PR cannot be continued: the story has no single known executor label"
        return 0
    fi
    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_draft=$(jq -r '.draft // false' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")
    [[ -n "$pr_number" && -n "$pr_head" && "$pr_draft" == "true" ]] || {
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: the linked PR is no longer an open draft; nothing to continue"
        return 0; }

    attempt_marker=$(continue_attempt_marker "$pr_number" "$pr_head")
    if marker_holds "$issue_num" "$attempt_marker" 0; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: /implement was already continued on PR #$pr_number at head ${pr_head:0:7}; waiting for a new head or a PO /unblock line"
        return 0
    fi
    resume_session_allowed "$issue_num" || return 0
    # An executor with no provider row is never started here (executor:codex stays with its own worker).
    if [[ -z "${EXECUTOR_PROVIDER[$EXECUTOR_LABEL]:-}" || -z "${EXECUTOR_MODEL[$EXECUTOR_LABEL]:-}" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: draft PR cannot be continued: executor '$EXECUTOR_LABEL' has no provider entry"
        return 0
    fi
    local why="failed session after /unblock"
    [[ "$reason" == "silent" ]] && why="silent stop after ${minutes:-$CONTINUE_DRAFT_AFTER_MINUTES} minutes"
    echo ""
    echo "${LOG_PREFIX}[RESUME] #$issue_num: continue /implement on PR #$pr_number ($why)"
    RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
    LAST_ACTION="invoking /implement for #$issue_num (continue)"
    # Like a fix round: unfinished work keeps its place, the allowance check must not reset it.
    FIX_ROUND_SESSION=true
    blocker_before=$(decision_blocker_created_at "$issue_num")
    FIX_ROUND_START_HEAD="$pr_head"
    FIX_ROUND_BLOCKER_BEFORE="$blocker_before"
    local session_rc=0
    invoke_executor_command "implement" "$issue_num" || session_rc=$?
    # Issue #511: a stopped continue session's unpushed commits reach the remote first.
    [[ $session_rc -ne 0 ]] && push_stopped_session_commits "$issue_num"
    if [[ $session_rc -eq $CLAUDE_LIMIT_STOP_RC ]]; then
        [[ "$SESSION_PUSH_PUSHED" -gt 0 ]] && record_failed_session_owner "$issue_num" "$pr_head"
        pause_at_usage_limit "implement" "$issue_num" "$issue_num"
    fi
    if [[ $session_rc -ne 0 ]]; then
        check_and_notify_decision_blocker "$issue_num" "$TARGET_TITLE"
        post_failed_session_blocker "$issue_num" "$TARGET_TITLE" "implement" "$attempt_marker" "" "" "execution loop halted after /implement failed; board reflects last successful state; $SESSION_PUSH_STATE"
        record_failed_session_owner "$issue_num" "$pr_head"
        DISPATCH_HANDLED=true
        exit 1
    fi
    FIX_ROUND_SESSION=false
    echo "✓ /implement completed for #$issue_num (continue)"
    # One attempt per head: the marker is written after a session that ran, never before the start, so a start
    # refused by the usage limit or the allowance, or a pause at a provider limit, leaves the draft eligible.
    # A session that ran and left the PR a draft is not continued again on this head.
    if ! $DRY_RUN; then
        post_comment "$issue_num" "$attempt_marker" 1 || echo "Warning: the continue attempt marker for PR #$pr_number could not be written." >&2
    fi
    notify_open_decision_blocker "$issue_num" "$TARGET_TITLE"
    record_merge_owner "$issue_num" "$pr_head" || exit 1
    if [[ -n "${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]:-}" ]]; then
        hand_off_to_codex_review_loop "$pr_head" "$blocker_before"
    fi
}

# ─── Conflict round (issue #409, issue #449) ─────────────────────────────────
# A merge can make another dispatcher PR conflict with main. A review-loop
# story (one executor: label with a CODEX_REVIEW_LOOP_ROUTING row) whose PR
# conflicts gets one /implement session, the conflict round: it merges main
# into the PR branch, resolves the conflict and pushes. The new head gets the
# merge-owner marker and the usual hand-off to the Codex review loop, so it
# merges only through the unchanged gates. Rules:
#   - one rule decides whether a round is owed, from GitHub facts read now
#     (conflict_round_rule in scripts/lib/conflict-round.sh, which
#     scripts/dispatcher-poll.sh uses too): the story is a review-loop story,
#     whatever its board status; its open, non-draft PR conflicts; no fix round
#     is due; the story has no open blocker; and no conflict-round attempt
#     marker holds for the PR's current head;
#   - a stopped round (a usage-limit pause, a cancelled run, a failed write of
#     the pause record) is never resumed. Nothing records an open round: the
#     next run applies the same rule to the PR as it is then;
#   - rounds run at the end of the resume pass, after every /merge of the run,
#     so each starts from the newest main;
#   - the story moves to "In implementation" only once the usage limit and the
#     allowance check let the session start, so a refused start changes
#     nothing;
#   - success is judged from the PR, not from a new head: after a session that
#     exits 0, a PR that no longer conflicts gets merge-owner evidence for its
#     current head and the hand-off; a PR that still conflicts, or a failed
#     session, gets one blocker that carries the attempt marker for the PR's
#     current head (one po_blocker event);
#   - a round is not a fix round: only the bookkeeping job's findings markers
#     count toward CODEX_FIX_ROUND_MAX.
# Other stories (for example executor:codex) get no session: one blocker per
# head names the conflict (block_merge_conflict).
#
# The same rule finds a review-loop story in the review step (or with a fix
# round already tried) whose PR is clean but whose head has no merge-owner
# evidence: a session stopped after its push, before the hand-off finished. It
# gets one blocker per head and no session (block_ownerless_head). A head in
# the merge step without
# that evidence is checked by resume_in_merge_story itself (issue #406): the
# same blocker, with the text for a head pushed outside a dispatcher session.

is_review_loop_story() {
    [[ "$STORY_EXECUTOR_LABEL_COUNT" -eq 1 && -n "${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]:-}" ]]
}

conflict_round_attempt_marker() {
    dispatcher_marker "action=conflict-round-attempt pr=$1 head=$2"
}

merge_conflict_marker() {
    dispatcher_marker "action=merge-conflict pr=$1 head=$2"
}

merge_owner_missing_marker() {
    dispatcher_marker "action=merge-owner-missing pr=$1 head=$2"
}

# conflict_round_state <issue> <pr> — prints "<word> <head>": the word of
# conflict_round_rule for the story's PR and the PR head it read. 1 when a
# login, the PR or a comment list cannot be read.
conflict_round_state() {
    local issue_num="$1" pr_number="$2" login detail story_comments pr_comments word
    resolve_dispatcher_login || return 1
    login=$(bookkeeping_login)
    [[ -n "$login" ]] || return 1
    detail=$(gh api "repos/$REPO/pulls/$pr_number" 2>/dev/null) || return 1
    story_comments=$(gh api --paginate "repos/$REPO/issues/$issue_num/comments?per_page=100" 2>/dev/null \
        | jq -s 'add // []') || return 1
    pr_comments=$(gh api --paginate "repos/$REPO/issues/$pr_number/comments?per_page=100" 2>/dev/null \
        | jq -s 'add // []') || return 1
    word=$(printf '%s\n%s\n%s\n' "$detail" "$story_comments" "$pr_comments" \
        | conflict_round_rule "${DISPATCHER_MARKER_LOGINS:-$DISPATCHER_LOGIN}" "$login" "$DECISION_BLOCKER_PO_LOGIN") || return 1
    [[ -n "$word" ]] || return 1
    echo "$word $(jq -r '.head.sha // ""' <<< "$detail")"
}

CONFLICT_ROUND_QUEUE=()
CONFLICT_ROUND_ISSUES=""

queue_conflict_round() {
    local issue_num="$1" item_id="$2" from_status="$3"
    [[ " $CONFLICT_ROUND_ISSUES " == *" $issue_num "* ]] && return 0
    CONFLICT_ROUND_ISSUES="${CONFLICT_ROUND_ISSUES:+$CONFLICT_ROUND_ISSUES }$issue_num"
    CONFLICT_ROUND_QUEUE+=("$issue_num|$item_id|$from_status")
}

# check_review_loop_pr <issue> <item> <status> <pr> — the resume pass applies
# the rule to a review-loop story's linked PR. It queues an owed conflict
# round, and for a story "In implementation" or "In review" it posts the
# blocker for a clean head without merge-owner evidence. Returns 0 when the
# rule found a conflict or an ownerless head (the caller does nothing else for
# the PR in this run), 1 when the PR needs nothing from this rule or cannot be
# read.
check_review_loop_pr() {
    local issue_num="$1" item_id="$2" status="$3" pr_number="$4" result state head
    if ! result=$(conflict_round_state "$issue_num" "$pr_number"); then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: could not read PR #$pr_number or the comments; the next run decides again" >&2
        return 1
    fi
    state="${result%% *}"
    head="${result#* }"
    case "$state" in
        owed)
            echo "${LOG_PREFIX}[RESUME] #$issue_num: PR #$pr_number conflicts with main; the conflict round starts after this run's merges"
            queue_conflict_round "$issue_num" "$item_id" "$status" ;;
        tried)
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: the conflict round was already tried on PR #$pr_number at head ${head:0:7}; waiting for a new head or a PO /unblock line" ;;
        blocked)
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number conflicts with main, but the story has an open blocker; no conflict round until the PO posts /unblock" ;;
        ownerless)
            [[ "$status" != "Mergeable" ]] || return 1
            block_ownerless_head "$issue_num" "$pr_number" "$head" ;;
        ownerless-reported)
            [[ "$status" != "Mergeable" ]] || return 1
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number head ${head:0:7} has no merge-owner evidence; the blocker is already posted" ;;
        *)
            return 1 ;;
    esac
    return 0
}

# head_merge_owner_evidence <pr> <head> — the one merge-owner-evidence rule,
# `hpw dispatcher marker merge-owner` (marker.py, issue #651): 0 when the
# dispatcher's own account left the merge-owner marker for exactly this head on
# the PR, or its evidence-pending copy; 1 when it did not; 3 when the account or
# the PR comments cannot be read (fail closed: the caller runs no /merge).
head_merge_owner_evidence() {
    local rc=0
    "$HPW_BIN" dispatcher marker merge-owner --repo "$REPO" --pr "$1" --head "$2" >/dev/null 2>&1 || rc=$?
    [[ $rc -le 1 ]] || rc=3
    return "$rc"
}

# block_ownerless_head <issue> <pr> <head> [in-merge] — one blocker per head, sent as one
# po_blocker event; no session. Posted once per head even after a PO /unblock
# on the same head: only a new head, or the PO's merge takeover, changes what
# the dispatcher can do.
block_ownerless_head() {
    local issue_num="$1" pr_number="$2" pr_head="$3" where="${4:-}" marker own unblocked_when state next_step ns_command ns_number ns_where ns_then
    marker=$(merge_owner_missing_marker "$pr_number" "$pr_head")
    if ! own=$(bot_comments_json "$issue_num"); then
        echo "Warning: could not read the comments of #$issue_num; the missing merge owner on PR #$pr_number is checked again on the next run" >&2
        return 0
    fi
    if jq -e --arg m "$marker" 'any(.[]; (.body // "") | contains($m))' <<< "$own" >/dev/null; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number head ${pr_head:0:7} has no merge-owner evidence; the blocker is already posted"
        return 0
    fi
    unblocked_when="the PO follows docs/TAKEOVER-RULES.md → Merge Takeover for PR #$pr_number, or pushes a new head and posts /unblock"
    state="the merge owner is missing for head ${pr_head:0:7} on PR #$pr_number: a session stopped after its push, before the hand-off finished; the dispatcher starts no session for this head"
    # docs/TAKEOVER-RULES.md → Merge Takeover (issue #606).
    ns_command="hpw pr-takeover"; ns_number="$pr_number"; ns_where="Claude Code or Codex"
    ns_then="the PO follows Merge Takeover for PR #$pr_number and the merge continues"
    if [[ "$where" == "in-merge" ]]; then
        ns_command="/merge"
        ns_then="the PO runs /cleanup $pr_number (Merge Takeover)"
        unblocked_when="the PO merges PR #$pr_number by hand with /merge $pr_number and then runs /cleanup $pr_number (docs/TAKEOVER-RULES.md → Merge Takeover)"
        state="the merge owner is missing for head ${pr_head:0:7} on PR #$pr_number: no dispatcher merge-owner record exists for this head (for example a manual fix round, or a failed record write the run could not report), so the dispatcher cannot show that its own session pushed it and does not merge it"
    fi
    next_step=$(blocker_next_step "$ns_command" "$ns_number" "$ns_where" "$ns_then") || next_step=""
    echo "BLOCKED: posting resource blocker on #$issue_num"
    if ! post_comment "$issue_num" "## Blocked Declaration
Type: resource
Declared by: $DECLARED_BY
Blocks: #$issue_num — $TARGET_TITLE
Unblocked when: $unblocked_when
Owner: PO (@LauraMardones)
State of in-progress work: $state${next_step:+
$next_step}

$marker"; then
        echo "Warning: could not post the merge-owner blocker on #$issue_num; the next run tries again." >&2
        return 0
    fi
    register_po_blocker "$issue_num" "$TARGET_TITLE" "resource" "$unblocked_when" "$state" "" "$next_step"
    echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number head ${pr_head:0:7} has no merge-owner evidence; blocker posted"
}

# A review-loop story in the review step: the Codex review loop answers it,
# so no /review session starts. The rule may still owe a conflict round or find an
# ownerless head.
check_review_loop_story_in_review() {
    local issue_num="$1" item_id="$2" pr_number
    pr_number=$(jq -r '.number // empty' <<< "$(find_linked_pr_json "$issue_num")")
    [[ -n "$pr_number" ]] || return 0
    check_review_loop_pr "$issue_num" "$item_id" "In review" "$pr_number" || true
}

# block_merge_conflict <issue> <pr> <head> — a story in the merge step with no
# conflict round: one blocker per head that names the conflict (AC 8).
block_merge_conflict() {
    local issue_num="$1" pr_number="$2" pr_head="$3"
    echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number conflicts with main; no /merge, and executor:$EXECUTOR_LABEL gets no conflict round"
    post_blocker_once "$issue_num" "$TARGET_TITLE" "external" \
        "$(merge_conflict_marker "$pr_number" "$pr_head")" \
        "the PR branch is merged with main and the conflict resolved, or the PO posts /unblock" \
        "merge conflict with main on PR #$pr_number at head ${pr_head:0:7}; /merge was not run, and the dispatcher starts no session for executor:$EXECUTOR_LABEL" \
        "/unblock" "$issue_num" "a reply on GitHub" \
        "the dispatcher continues; the PO first resolves the conflict in Claude Code or Codex on the branch of PR #$pr_number" \
        || echo "Warning: could not post the merge-conflict blocker on #$issue_num; the next run tries again." >&2
}

reset_conflict_round_session() {
    FIX_ROUND_SESSION=false
    CONFLICT_ROUND_SESSION=false
    RESUMED_ROUND="fix round"
    RESUMED_ROUND_PLACE='"In implementation"'
}

# pytest_green_on_head <head> — 0 only when the newest run of the required
# pytest check on <head> completed with success. 1 when it failed, is still
# running, is absent, or the check runs cannot be read.
pytest_green_on_head() {
    local head="$1" runs
    runs=$(gh api "repos/$REPO/commits/$head/check-runs?check_name=pytest&per_page=100" 2>/dev/null) || return 1
    jq -e '[.check_runs[]? | select(.name == "pytest")] | sort_by(.started_at // "") | last
           | . != null and .status == "completed" and .conclusion == "success"' <<< "$runs" >/dev/null 2>&1
}

# conflict_round_blocker <pr> <head> <cause> — AC 6: one blocker that names the
# conflict with main and carries the attempt marker; never returns.
# A fourth argument "session-failed" counts the round as a failed session (#503).
conflict_round_blocker() {
    local pr_number="$1" pr_head="$2" cause="$3" post=post_mid_cycle_blocker
    [[ "${4:-}" == session-failed ]] && post=post_failed_session_blocker
    "$post" "$ISSUE_NUMBER" "$TARGET_TITLE" "implement" \
        "$(conflict_round_attempt_marker "$pr_number" "$pr_head")" \
        "merge conflict with main on PR #$pr_number: $cause. This blocker is the PO's only alert for this conflict." \
        "the PR branch is merged with main and the conflict resolved, or the PO posts /unblock" "" \
        "/implement" "$ISSUE_NUMBER" "Claude Code or Codex" \
        "the conflict with main on PR #$pr_number is resolved on the PR branch; the PO then replies /unblock on #$ISSUE_NUMBER and the dispatcher resumes the story"
    # Issue #578: a head the failed session pushed is the dispatcher's own (5th argument: the head before).
    [[ "${4:-}" == session-failed ]] && record_failed_session_owner "$ISSUE_NUMBER" "${5:-}"
    DISPATCH_HANDLED=true
    exit 1
}

run_conflict_round() {
    local issue_num="$1" item_id="$2" from_status="$3"
    local pr_json pr_number pr_head blocker_before after_head
    load_story_context "$issue_num" "$item_id" || return 0
    is_review_loop_story || return 0
    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")
    [[ -n "$pr_number" && -n "$pr_head" ]] || return 0
    resume_session_allowed "$issue_num" || return 0

    echo ""
    echo "${LOG_PREFIX}[RESUME] #$issue_num: PR #$pr_number conflicts with main; conflict round, /implement on PR #$pr_number"
    RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
    LAST_ACTION="invoking /implement for #$issue_num (conflict round)"
    # FIX_ROUND_SESSION: the allowance check and the usage limit keep the
    # story's place; no board status is written before or after the session
    # (issue #478).
    FIX_ROUND_SESSION=true
    CONFLICT_ROUND_SESSION=true
    RESUMED_ROUND="conflict round"
    RESUMED_ROUND_PLACE="\"$from_status\""
    blocker_before=$(decision_blocker_created_at "$issue_num")
    local session_rc=0 round_start_head="$pr_head"
    invoke_executor_command "implement" "$issue_num" || session_rc=$?
    # A pause posts the standard record and ends the run; the next run decides
    # from the PR (issue #449).
    [[ $session_rc -eq $CLAUDE_LIMIT_STOP_RC ]] && pause_at_usage_limit "implement" "$issue_num" "$issue_num"
    # The attempt marker names the head the PR has now: a session may push
    # before it fails, and that head is the one tried.
    if ! $DRY_RUN; then
        after_head=$(jq -r '.head.sha // empty' <<< "$(find_linked_pr_json "$issue_num" 2>/dev/null || true)" 2>/dev/null || true)
        [[ -n "$after_head" ]] && pr_head="$after_head"
    fi
    if [[ $session_rc -ne 0 ]]; then
        check_and_notify_decision_blocker "$issue_num" "$TARGET_TITLE"
        conflict_round_blocker "$pr_number" "$pr_head" "the conflict round (/implement) failed" session-failed "$round_start_head"
    fi
    reset_conflict_round_session
    echo "✓ /implement completed for #$issue_num (conflict round)"
    notify_open_decision_blocker "$issue_num" "$TARGET_TITLE"
    # Success is judged from the PR as it is now, not from a new head.
    if ! $DRY_RUN && pr_conflicts_with_main "$pr_number"; then
        conflict_round_blocker "$pr_number" "$pr_head" \
            "the PR still conflicts with main at head ${pr_head:0:7} after the conflict round"
    fi
    # The round keeps the PR Ready for review even when its pytest check is
    # not green (implement.md step 10), so a red head must not be handed off:
    # nothing would request its review.
    if ! $DRY_RUN && ! pytest_green_on_head "$pr_head"; then
        conflict_round_blocker "$pr_number" "$pr_head" \
            "the required pytest check is not green on head ${pr_head:0:7} after the conflict round, so it was not handed to the review loop"
    fi
    record_merge_owner "$issue_num" || exit 1
    hand_off_to_codex_review_loop "$(jq -r '.head.sha // empty' <<< "$pr_json")" "$blocker_before"
}

run_conflict_rounds() {
    local entry n id from
    for entry in ${CONFLICT_ROUND_QUEUE[@]+"${CONFLICT_ROUND_QUEUE[@]}"}; do
        IFS='|' read -r n id from <<< "$entry"
        run_conflict_round "$n" "$id" "$from"
        drain_actionable_events
    done
    CONFLICT_ROUND_QUEUE=()
}

# A review-loop story whose hand-off is pending (the dispatcher's own
# hand-off-pending marker without hand-off-done, issue #475): the status
# writes of its run failed. It is completed here, before new work, so it is
# not started a second time.
resume_pending_hand_off() {
    local issue_num="$1" item_id="$2"
    local pr_json pr_number
    load_story_context "$issue_num" "$item_id" || return 0
    [[ "$STORY_EXECUTOR_LABEL_COUNT" -eq 1 && -n "${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]:-}" ]] || return 0
    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    [[ -n "$pr_number" ]] || return 0
    complete_pending_hand_off "$issue_num" "$item_id" "$pr_number" "$(jq -r '.draft // false' <<< "$pr_json")"
}

# A story in the review step (an open, non-draft linked PR outside the merge
# step, issue #475) whose executor has a REVIEW_EXECUTOR_ROUTING row (issue
# #315, F308.9): its PR was implemented outside the dispatcher, so no Codex
# review loop answers it. /review runs on the PR under the executor the table
# names, through invoke_executor_command(), so the usage limit and the
# allowance check apply. When the PR's merge gates then put it in the merge
# step, the merge and cleanup scripts run as for any story in the merge step.
# Otherwise the entry ends: fixes are made outside the dispatcher.
# One /review attempt per PR head: a failed /review records the head in its
# blocker, and a later run skips that head until the PR has a new head or the
# PO posts /unblock (same rule as "one merge attempt per head").
review_attempt_marker() {
    dispatcher_marker "action=review-attempt pr=$1 head=$2"
}

resume_review_story() {
    local issue_num="$1" item_id="$2"
    local review_label pr_json pr_number pr_draft pr_head marker
    if ! load_story_context "$issue_num" "$item_id"; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: $STORY_SKIP_REASON" >&2
        return 0
    fi
    # A story that uses the Codex review loop waits for Codex Cloud: no
    # /review session. Its PR may conflict with main after another merge (a
    # conflict round, issue #409), or a stopped session may have left its head
    # without a merge owner (one blocker, issue #449).
    if is_review_loop_story; then
        check_review_loop_story_in_review "$issue_num" "$item_id"
        return 0
    fi
    if [[ "$STORY_EXECUTOR_LABEL_COUNT" -ne 1 ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: \"In review\" needs exactly one executor: label to pick a reviewer; it has $STORY_EXECUTOR_LABEL_COUNT"
        return 0
    fi
    review_label="${REVIEW_EXECUTOR_ROUTING[$EXECUTOR_LABEL]:-}"
    if [[ -z "$review_label" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: no review path for executor:$EXECUTOR_LABEL in REVIEW_EXECUTOR_ROUTING or CODEX_REVIEW_LOOP_ROUTING"
        return 0
    fi

    pr_json=$(find_linked_pr_json "$issue_num")
    pr_number=$(jq -r '.number // empty' <<< "$pr_json")
    pr_draft=$(jq -r '.draft // false' <<< "$pr_json")
    pr_head=$(jq -r '.head.sha // empty' <<< "$pr_json")
    if [[ -z "$pr_number" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: no linked open PR"
        return 0
    fi
    if [[ "$pr_draft" == "true" ]]; then
        echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: PR #$pr_number is a draft"
        return 0
    fi
    marker=""
    if [[ -n "$pr_head" ]]; then
        marker=$(review_attempt_marker "$pr_number" "$pr_head")
        if marker_holds "$issue_num" "$marker" 0; then
            echo "${LOG_PREFIX}[RESUME SKIP] #$issue_num: /review was already tried on PR #$pr_number head ${pr_head:0:7}; waiting for a new head or /unblock"
            return 0
        fi
    fi

    resume_session_allowed "$issue_num" || return 0
    echo ""
    echo "${LOG_PREFIX}[RESUME] #$issue_num: /review on PR #$pr_number under $review_label"
    RESUME_SESSIONS=$(( RESUME_SESSIONS + 1 ))
    LAST_ACTION="invoking /review for #$issue_num"
    local session_rc=0
    invoke_executor_command "review" "$pr_number" "$review_label" || session_rc=$?
    [[ $session_rc -eq $CLAUDE_LIMIT_STOP_RC ]] && pause_at_usage_limit "review" "$pr_number" "$issue_num"
    if [[ $session_rc -ne 0 ]]; then
        check_and_notify_decision_blocker "$issue_num" "$TARGET_TITLE"
        post_failed_session_blocker "$issue_num" "$TARGET_TITLE" "review" "$marker" "" "" "" \
            "/review" "$pr_number"
        DISPATCH_HANDLED=true
        exit 1
    fi
    $DRY_RUN && return 0
    echo "✓ /review completed for PR #$pr_number"
    notify_open_decision_blocker "$issue_num" "$TARGET_TITLE"

    # Record the head as reviewed before anything else: when /review leaves the
    # story "In review" (a failed board write, a finding awaiting PO waiver), the
    # next poll must not review the same head again.
    if [[ -n "$marker" ]]; then
        post_comment "$issue_num" "Dispatcher: /review completed on PR #$pr_number at head ${pr_head:0:7}; no further /review runs on this head until the PR has a new head or the PO posts /unblock.

$marker" || echo "Warning: could not record the /review attempt for PR #$pr_number head ${pr_head:0:7}; the next run may review it again." >&2
    fi

    refresh_board_after_resumed_story
    # The merge runs only when the PR's gate facts put it in the merge step
    # (issue #475); the board status decides nothing.
    pr_head=$(jq -r '.head.sha // empty' <<< "$(find_linked_pr_json "$issue_num" 2>/dev/null || true)" 2>/dev/null || true)
    if [[ -n "$pr_head" ]] && inflight_gates_pass "$pr_number" "$pr_head"; then
        resume_in_merge_story "$issue_num" "$item_id"
        return 0
    fi
    echo "${LOG_PREFIX}[RESUME] #$issue_num: /review left PR #$pr_number outside the merge step; no merge"
}

# The closure check of each finished story reads $BOARD_DATA. Re-read it after
# every story the resume pass finishes, so the last two stories of a feature
# finished in one pass see each other as Done.
refresh_board_after_resumed_story() {
    $DRY_RUN && return 0
    BOARD_DATA=$(fetch_board_data) || {
        echo "Error: Failed to fetch project board data." >&2; exit 1
    }
}

# One delivery attempt after each item, so an alert queued by one story is not
# held back by the next one (issue #349).
run_resume_pass() {
    local list count i
    retry_pending_cleanup_summaries
    # Every step finds its stories from pull request facts, whatever their board
    # status (issue #475); a failed read starts no in-flight session.
    if ! inflight_prepare || ! inflight_compute; then
        echo "${LOG_PREFIX}[RESUME SKIP] the work in flight could not be read; no in-flight session in this run" >&2
        return 0
    fi
    local plan="$INFLIGHT_JSON"

    # The merge step, then the finish step.
    list=$(jq -c '.merge + .finish' <<< "$plan")
    count=$(jq 'length' <<< "$list")
    for ((i=0; i < count; i++)); do
        resume_row_story resume_in_merge_story "$(jq -r ".[$i].number" <<< "$list")"
        drain_actionable_events
    done

    list=$(jq -c '.fix_round' <<< "$plan")
    count=$(jq 'length' <<< "$list")
    for ((i=0; i < count; i++)); do
        resume_row_story resume_fix_round "$(jq -r ".[$i].number" <<< "$list")"
        drain_actionable_events
    done

    list=$(jq -c '.continue' <<< "$plan")
    count=$(jq 'length' <<< "$list")
    for ((i=0; i < count; i++)); do
        resume_row_story resume_continue_draft "$(jq -r ".[$i].number" <<< "$list")"
        drain_actionable_events
    done

    list=$(jq -c '.hand_off' <<< "$plan")
    count=$(jq 'length' <<< "$list")
    for ((i=0; i < count; i++)); do
        resume_row_story resume_pending_hand_off "$(jq -r ".[$i].number" <<< "$list")"
        drain_actionable_events
    done

    list=$(jq -c '.review' <<< "$plan")
    count=$(jq 'length' <<< "$list")
    for ((i=0; i < count; i++)); do
        resume_row_story resume_review_story "$(jq -r ".[$i].number" <<< "$list")"
        drain_actionable_events
    done

    # Last: every /merge of this run is done, so each round starts from the
    # newest main (issue #409).
    run_conflict_rounds
}

# resume_row_story <function> <issue> — runs a resume step for a story found
# from the facts, with its board item for the status writes that stay until #461.
resume_row_story() {
    "$1" "$2" "$(board_item_id_of "$2")"
}

REQUESTED_ISSUE="$ISSUE_NUMBER"
if ! $RESUME_PASS_DONE; then
    LAST_ACTION="resume pass"
    echo "Checking for resumable work (merge step, fix rounds, hand-offs, reviews)..."
    run_resume_pass
    RESUME_PASS_DONE=true
    ISSUE_NUMBER="$REQUESTED_ISSUE"
    if [[ $RESUME_SESSIONS -gt 0 && $DRY_RUN == false ]]; then
        echo "Re-fetching board after the resume pass..."
        BOARD_DATA=$(fetch_board_data) || {
            echo "Error: Failed to fetch project board data." >&2; exit 1
        }
    fi
fi

if $RESUME_ONLY; then
    echo "Resume pass finished ($RESUME_SESSIONS resumed). Dispatcher exiting cleanly."
    DISPATCH_HANDLED=true
    exit 0
fi

# ─── Steps 3 and 4: no stale rollback (issue #478) ───────────────────────────
# The stale recovery wrote "In implementation" back to an earlier status, and
# the decision-blocker resume wrote the status after a PO `/unblock`. Both were
# board writes only: since issue #475 the scheduler and the resume pass decide
# from pull request facts and comments, never from a board status, so the
# writes changed no session. The board writer shows each story's status from
# the same facts.

# The scheduled run (issue #474): one scheduler decision for new work, after
# the work in flight above.
if $SCHEDULED; then
    next_new_work
    ISSUE_NUMBER="$NEXT_ISSUE"
fi

# A story whose pending hand-off the resume pass just handled already has its
# work on the PR. It is not started as new work in this run.
if [[ " $HAND_OFF_RESUMED_ISSUES " == *" $ISSUE_NUMBER "* ]]; then
    echo "#$ISSUE_NUMBER: its hand-off was handled by the resume pass; /implement is not started again. Dispatcher exiting cleanly."
    DISPATCH_HANDLED=true
    exit 0
fi

# ─── Utility: skip a story for this run and go on (issues #256, #315, #474) ──
# Adds the story to the run's skip list (carried across the recursive exec by
# --non-executable-issues), then asks the scheduler again (next_new_work): it
# starts the scheduler's next action or exits 0. It writes nothing: no board
# status, comment, blocker, Slack message, session count or allowance probe. It
# never returns.

skip_story_and_continue() {
    local skipped="$1" action="$2"
    NON_EXECUTABLE_ISSUES="${NON_EXECUTABLE_ISSUES:+$NON_EXECUTABLE_ISSUES }$skipped"
    LAST_ACTION="$action for #$skipped; asking the scheduler for the next story"
    echo "After $action of #$skipped:"
    next_new_work
    echo "Found next story: #$NEXT_ISSUE — re-running full pre-flight + execution cycle."
    _NEXT_ARGS=(--repo "$REPO" --issue "$NEXT_ISSUE" --resume-pass-done \
        --non-executable-issues "$NON_EXECUTABLE_ISSUES")
    $DRY_RUN && _NEXT_ARGS+=(--dry-run)
    DISPATCH_HANDLED=true
    drain_actionable_events
    exec bash "$0" "${_NEXT_ARGS[@]}"
}

# ─── Step 1: Fetch target story ───────────────────────────────────────────────

LAST_ACTION="fetching target story #$ISSUE_NUMBER"
echo "Fetching target story #$ISSUE_NUMBER..."
TARGET=$(gh api "repos/$REPO/issues/$ISSUE_NUMBER") || {
    echo "Error: Could not fetch issue #$ISSUE_NUMBER from $REPO." >&2; exit 1
}

TARGET_TITLE=$(echo "$TARGET" | jq -r '.title')
TARGET_BODY=$(echo "$TARGET" | jq -r '.body // ""')
TARGET_LABELS=$(echo "$TARGET" | jq -r '[.labels[].name] | join(" ")')
TARGET_NATIVE_TYPE=$(echo "$TARGET" | jq -r '.type.name? // ""')

# ─── Step 1b: Executable issue-type guard (issue #256) ───────────────────────
# Only Stories, Tasks, and Bugs are executable units for /implement. Anything
# else the run was asked to implement (an Epic, a Feature, or an item with
# missing or unsupported type metadata) is skipped with one warning, excluded
# for the rest of this run, and the scheduler is asked again. This runs before
# Step 2 so a non-executable item never reaches the executor-label check,
# which stays fatal for executable items.

LAST_ACTION="issue-type check for #$ISSUE_NUMBER"
if ! ISSUE_TYPE_DETAIL=$(admission_issue_type "$TARGET_LABELS" "$TARGET_NATIVE_TYPE"); then
    echo "Warning: #$ISSUE_NUMBER is not an executable Story, Task, or Bug ($ISSUE_TYPE_DETAIL); skipping it for this run and continuing selection." >&2
    skip_story_and_continue "$ISSUE_NUMBER" "non-executable skip"
fi
echo "Issue type: $ISSUE_TYPE_DETAIL (executable)"

# ─── Step 2: Executor label routing ──────────────────────────────────────────

# format_executor_hint — "executor:a, executor:b, ..." from EXECUTOR_ROUTING,
# sorted so the hint is stable across runs.
format_executor_hint() {
    printf '%s\n' "${!EXECUTOR_ROUTING[@]}" | sort \
        | awk '{ printf "%sexecutor:%s", (NR > 1 ? ", " : ""), $0 }'
}

LAST_ACTION="executor label routing for #$ISSUE_NUMBER"
admission_executor "$TARGET_LABELS" || true

if [[ -z "$EXECUTOR_LABEL" ]]; then
    echo "Error: No executor: label found on #$ISSUE_NUMBER." >&2
    echo "       Labels present: ${TARGET_LABELS:-"(none)"}" >&2
    echo "       Add one of: $(format_executor_hint)" >&2
    exit 1
fi

ROUTING_ENTRY="${EXECUTOR_ROUTING[$EXECUTOR_LABEL]+x}"
if [[ -z "$ROUTING_ENTRY" ]]; then
    echo "Error: Unrecognised executor label 'executor:$EXECUTOR_LABEL' on #$ISSUE_NUMBER." >&2
    echo "       Known executors: $(printf 'executor:%s  ' "${!EXECUTOR_ROUTING[@]}")" >&2
    exit 1
fi

# An executor with no EXECUTOR_PROVIDER row is not started for /implement
# (issue #315, ADR-012): a table lookup, not a branch on the executor name.
if [[ -z "${EXECUTOR_PROVIDER[$EXECUTOR_LABEL]:-}" ]]; then
    echo "Warning: #$ISSUE_NUMBER has executor:$EXECUTOR_LABEL, which the dispatcher does not start for /implement (no subscription mechanism, ADR-012); skipping it for this run and continuing selection." >&2
    skip_story_and_continue "$ISSUE_NUMBER" "executor skip"
fi

ROUTING_VALUE="${EXECUTOR_ROUTING[$EXECUTOR_LABEL]}"
EXECUTOR_TYPE="${ROUTING_VALUE%%:*}"
EXECUTOR_SECRET="${ROUTING_VALUE##*:}"
echo "Executor: $EXECUTOR_TYPE (secret: $EXECUTOR_SECRET)"

# ─── Step 5: WIP limit check ──────────────────────────────────────────────────
# Policy: at most WIP_LIMIT_IMPLEMENTATION parallel stories In implementation
# (docs/PROJECT-STATUS.md, docs/DISPATCHER-CONFIG.md)

LAST_ACTION="WIP limit check"
# The pre-flight judges the target against the other stories (issue #496) and
# leaves the target out. Issue #478: it reads the work in implementation from
# pull request facts, read fresh now, as the scheduler's --in-implementation list
# does (scripts/lib/in-flight.sh: a fix round due or a draft PR in the continue step, issue #578). It reads
# no board status: the board writer sets it only after this run, so a story
# merged, finished or handed off earlier in the run would still count there.
if ! inflight_prepare || ! inflight_compute; then
    echo "Error: could not read the work in flight for the WIP pre-flight of #$ISSUE_NUMBER; /implement not started." >&2
    exit 1
fi
IN_IMPL_ITEMS="[]"
for active_num in $(jq -r --argjson target "$ISSUE_NUMBER" '.in_implementation[] | select(. != $target)' <<< "$INFLIGHT_JSON"); do
    active_issue=$(gh api "repos/$REPO/issues/$active_num") || {
        echo "Error: could not read #$active_num for the WIP pre-flight of #$ISSUE_NUMBER; /implement not started." >&2
        exit 1
    }
    IN_IMPL_ITEMS=$(jq -c --argjson i "$active_issue" \
        '. + [{number: $i.number, title: ($i.title // ""), body: ($i.body // "")}]' <<< "$IN_IMPL_ITEMS")
done
# The WIP limit and the file overlap are decided by `check_start` in
# src/headless_pr_workflow/dispatcher/admission.py (issue #557), the code the
# scheduler uses; this step passes the facts and prints the result.
LAST_ACTION="WIP limit and file overlap check"
if ! START_JSON=$(jq -cn --arg body "$TARGET_BODY" --argjson active "$IN_IMPL_ITEMS" --argjson limit "$WIP_LIMIT" \
        '{target_body: $body, active: $active, limit: $limit}' | "$HPW_BIN" dispatcher admission start) \
        && ! jq -e '.result == "wip-limit" or .result == "file-overlap"' <<< "$START_JSON" >/dev/null 2>&1; then
    echo "Error: could not decide the WIP limit and file overlap of #$ISSUE_NUMBER; /implement not started." >&2
    exit 1
fi
ACTIVE_WIP_COUNT=$(jq -r '.count' <<< "$START_JSON")
echo "Active WIP count: $ACTIVE_WIP_COUNT (limit: $WIP_LIMIT)"

if [[ "$(jq -r '.result' <<< "$START_JSON")" == "wip-limit" ]]; then
    active_list=$(echo "$IN_IMPL_ITEMS" | jq -r '.[] | "  #\(.number) \(.title)"')
    echo "FAIL: WIP limit reached ($ACTIVE_WIP_COUNT >= $WIP_LIMIT)"
    echo "$active_list"
    unblocked_when="Fewer than $WIP_LIMIT stories have work in implementation (a fix round due or a draft PR a session is about to continue)"
    post_conflict_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "$unblocked_when"
fi

# ─── Step 6: File overlap check ───────────────────────────────────────────────

LAST_ACTION="file overlap check"
TARGET_FILE_LIST=$(jq -r '.target_files // [] | .[]' <<< "$START_JSON")

if [[ -z "$TARGET_FILE_LIST" ]]; then
    echo "Warning: No '## Files affected' section found on #$ISSUE_NUMBER; skipping file overlap check."
else
    echo "Target files:"
    echo "$TARGET_FILE_LIST" | sed 's/^/  /'

    if [[ "$(jq -r '.result' <<< "$START_JSON")" == "file-overlap" ]]; then
        OVERLAP_DETAILS=$(jq -r '.overlaps[] | "  \(.path) (owned by #\(.number) \"\(.title)\")"' <<< "$START_JSON")$'\n'
        echo "FAIL: File overlap detected:"
        echo "$OVERLAP_DETAILS"
        unblocked_when="The overlapping files are no longer owned by a story with work in implementation: $(echo "$OVERLAP_DETAILS" | head -1 | sed 's/^ *//')"
        post_conflict_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "$unblocked_when"
    fi
fi

# ─── All checks passed ────────────────────────────────────────────────────────

echo ""
echo "✓ Executor routing:  $EXECUTOR_TYPE (secret: $EXECUTOR_SECRET)"
echo "✓ WIP limit:         $ACTIVE_WIP_COUNT active / $WIP_LIMIT limit"
echo "✓ File overlap:      none"
echo ""
echo "Pre-flight passed for #$ISSUE_NUMBER — proceed to executor invocation."

# ─── Execution loop ───────────────────────────────────────────────────────────
# The dispatcher writes no board status (issue #478); the board writer step of
# the workflow shows each story's status from the facts the sessions leave.

# ─── Utility: go on to the scheduler's next new work (issue #474) ───────────
# Called when this story's run ends: after the hand-off to the Codex review
# loop (issue #293). The next story comes from a new scheduler call, not from
# the board. It never returns: it exits 0, runs one refinement session (which
# ends the run), or replaces this process with the next story's run.

continue_with_next_new_work() {
    echo ""
    next_new_work

    echo "Found next story: #$NEXT_ISSUE — re-running full pre-flight + execution cycle."

    _NEXT_ARGS=(--repo "$REPO" --issue "$NEXT_ISSUE" --resume-pass-done)
    [[ -n "$NON_EXECUTABLE_ISSUES" ]] && _NEXT_ARGS+=(--non-executable-issues "$NON_EXECUTABLE_ISSUES")
    $DRY_RUN && _NEXT_ARGS+=(--dry-run)

    if $DRY_RUN; then
        echo "[DRY RUN] Would exec: bash $0 ${_NEXT_ARGS[*]}"
        DISPATCH_HANDLED=true
        exit 0
    fi

    DISPATCH_HANDLED=true
    drain_actionable_events
    exec bash "$0" "${_NEXT_ARGS[@]}"
}

# ─── Step E1: /implement ──────────────────────────────────────────────────────

LAST_ACTION="invoking /implement for #$ISSUE_NUMBER"
echo ""
echo "── E1: /implement #$ISSUE_NUMBER ───────────────────────────────────────"
# No board status is written (issue #478): the draft PR /implement opens is the
# fact the board writer shows as "In implementation". The story is not started
# twice in this run (DISPATCH_RUN_STARTED_ISSUES) nor in a later one (the open
# PR puts it in the in-flight lists).
DISPATCH_RUN_STARTED_ISSUES="${DISPATCH_RUN_STARTED_ISSUES:+$DISPATCH_RUN_STARTED_ISSUES }$ISSUE_NUMBER"
export DISPATCH_RUN_STARTED_ISSUES
# The PR head before the session, if the story already has an open PR: the
# hand-off uses it to tell "pushed nothing" from "Codex already answered".
HEAD_BEFORE_IMPLEMENT=$(find_linked_pr_json "$ISSUE_NUMBER" | jq -r '.head.sha // empty')
BLOCKER_BEFORE_IMPLEMENT=$(decision_blocker_created_at "$ISSUE_NUMBER")
SESSION_RC=0
invoke_executor_command "implement" "$ISSUE_NUMBER" || SESSION_RC=$?
# Issue #511: a stopped session's unpushed commits reach the remote before the blocker or pause record.
[[ $SESSION_RC -ne 0 ]] && push_stopped_session_commits "$ISSUE_NUMBER"
if [[ $SESSION_RC -eq $CLAUDE_LIMIT_STOP_RC ]]; then
    [[ "$SESSION_PUSH_PUSHED" -gt 0 ]] && record_failed_session_owner "$ISSUE_NUMBER" "$HEAD_BEFORE_IMPLEMENT"
    pause_at_usage_limit "implement" "$ISSUE_NUMBER" "$ISSUE_NUMBER"
fi
if [[ $SESSION_RC -ne 0 ]]; then
    check_and_notify_decision_blocker "$ISSUE_NUMBER" "$TARGET_TITLE"
    post_failed_session_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "implement" "" "" "" "execution loop halted after /implement failed; board reflects last successful state; $SESSION_PUSH_STATE"
    record_failed_session_owner "$ISSUE_NUMBER" "$HEAD_BEFORE_IMPLEMENT"
    DISPATCH_HANDLED=true
    exit 1
fi
echo "✓ /implement completed for #$ISSUE_NUMBER"
notify_open_decision_blocker "$ISSUE_NUMBER" "$TARGET_TITLE"
record_merge_owner "$ISSUE_NUMBER" "$HEAD_BEFORE_IMPLEMENT" || exit 1

# ─── Review path (issue #293) ─────────────────────────────────────────────────
# Table lookup, not a branch on an executor name: a story whose executor has a
# CODEX_REVIEW_LOOP_ROUTING row is handed to the Codex review loop and this
# run goes on to the next ready story. Every other story has no review path.

if [[ -n "${CODEX_REVIEW_LOOP_ROUTING[$EXECUTOR_LABEL]:-}" ]]; then
    echo ""
    echo "── Hand-off: #$ISSUE_NUMBER to the Codex review loop ───────────────────"
    hand_off_to_codex_review_loop "$HEAD_BEFORE_IMPLEMENT" "$BLOCKER_BEFORE_IMPLEMENT"
    continue_with_next_new_work
fi

# ─── No review path ───────────────────────────────────────────────────────────
# An executor in neither review table has no review step: stop with a mid-cycle
# blocker so a typo or a new tier never skips review silently. The review of a
# story with a REVIEW_EXECUTOR_ROUTING row (a Codex-implemented PR) is a resume
# entry, not a step of this run (issue #315).

LAST_ACTION="review path for #$ISSUE_NUMBER"
echo "Error: No review path for executor 'executor:$EXECUTOR_LABEL' in REVIEW_EXECUTOR_ROUTING or CODEX_REVIEW_LOOP_ROUTING." >&2
post_mid_cycle_blocker "$ISSUE_NUMBER" "$TARGET_TITLE" "review"
DISPATCH_HANDLED=true
exit 1
}; exit $?
