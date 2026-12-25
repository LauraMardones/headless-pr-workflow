#!/usr/bin/env bash
# Scheduled WSL 2 launcher that claims one item and starts a sandboxed Codex session.
#
# The scheduled WSL 2 launcher of the local Codex worker (issue #788, ADR-012 →
# WSL 2 amendment, spec 518 decisions A–D). Windows Task Scheduler runs it every
# 30 minutes as `bash -lc ~/.hpw/codex-run.sh`, where `~/.hpw/codex-run.sh` is a
# link to this file. Outside the Codex sandbox it reads the Codex allowance and
# claims one item; only a successful claim with an item starts one sandboxed
# `codex exec` session, with the claim's invocation JSON in its prompt.
#
# Usage:
#   scripts/codex-run.sh [--dry-run]
#
# Environment:
#   HPW_REPO                    repository (default LauraMardones/headless-pr-workflow)
#   CODEX_RUN_TIMEOUT_SECONDS   bound of the `codex exec` session (default 14400, four hours)
#   CODEX_BIN                   the Codex CLI (default codex)
#   HPW_VENV                    Python venv with the repository installed (default ~/dev/hpw-venv)
#   HPW_LOG_DIR                 folder of the daily log codex-run-YYYYMMDD.log (default ~/.hpw/logs)
#
# Before the allowance read the launcher brings its clone to the current origin/main (issue #825):
# fetch origin main, refuse a dirty tree, checkout main, merge --ff-only origin/main. Any failure
# prints one `codex-run: update: refused` line and exits 1 before the allowance read, claim or codex
# exec. When the update rewrote this script, it re-executes itself once. Every run appends its
# output to the daily log file.
#
# Exit codes: 0 idle, waiting, refused, a dry run, or a session that ended
# normally; 1 when the update is refused; non-zero when the allowance read, the
# claim command or `codex exec` fails, or the time bound ends the session (124).
#
# No token or key value is printed. No variable whose name ends in _API_KEY (the
# OpenAI and Codex API keys among them) reaches `codex exec`, and
# CLAUDE_CODE_OAUTH_TOKEN stays outside the sandbox: only the claim (its Claude
# allowance probe) sees it. GH_TOKEN is the session's token.
set -uo pipefail

DEFAULT_REPO="LauraMardones/headless-pr-workflow"
DEFAULT_TIMEOUT=14400

say() { printf 'codex-run: %s\n' "$*"; }

dry_run=0
case "${1:-}" in
    "") ;;
    --dry-run) dry_run=1 ;;
    *)
        echo "usage: scripts/codex-run.sh [--dry-run]" >&2
        exit 2
        ;;
esac

# Resolve the link ~/.hpw/codex-run.sh to the repository checkout.
SCRIPT_PATH=$(readlink -f -- "${BASH_SOURCE[0]}")
SCRIPT_DIR=$(dirname -- "$SCRIPT_PATH")
REPO_ROOT=$(dirname -- "$SCRIPT_DIR")
REPO="${HPW_REPO:-$DEFAULT_REPO}"
CODEX_BIN="${CODEX_BIN:-codex}"
TIMEOUT="${CODEX_RUN_TIMEOUT_SECONDS:-$DEFAULT_TIMEOUT}"

# Append everything this run prints to one log file per day. The re-executed copy (guard variable set)
# inherits the redirection. A log that cannot be opened does not stop the run.
if [ -z "${HPW_CODEX_RUN_REEXEC:-}" ]; then
    LOG_DIR="${HPW_LOG_DIR:-$HOME/.hpw/logs}"
    if mkdir -p -- "$LOG_DIR" 2>/dev/null && : >> "$LOG_DIR/codex-run-$(date +%Y%m%d).log" 2>/dev/null; then
        exec > >(tee -a "$LOG_DIR/codex-run-$(date +%Y%m%d).log") 2>&1
    fi
fi

case "$TIMEOUT" in
    ''|*[!0-9]*|0)
        say "CODEX_RUN_TIMEOUT_SECONDS must be a whole number of 1 or more; codex exec not started"
        exit 2
        ;;
esac

# Tools installed under ~/.local and the repository's venv, whatever the login profile sets.
PATH="${HPW_VENV:-$HOME/dev/hpw-venv}/bin:$HOME/.local/bin:$PATH"
export PATH
cd -- "$REPO_ROOT" || { say "cannot enter $REPO_ROOT; codex exec not started"; exit 1; }

# 0. Bring the clone to the current origin/main, so the claim, the command files and the worker are
#    current. Fail closed: a stale or half-updated checkout is the defect. Never stash, reset or clean.
update_refused() {
    say "update: refused ($1); codex exec not started"
    exit 1
}
script_sum_before=$(cksum < "$SCRIPT_PATH")
step_err=$(git fetch --quiet origin main 2>&1) || update_refused "fetch: ${step_err:-git fetch failed}"
dirty=$(git status --porcelain --untracked-files=no 2>&1) || update_refused "status: $dirty"
[ -z "$dirty" ] || update_refused "dirty tree: uncommitted changes; commit or discard them in $REPO_ROOT"
step_err=$(git checkout --quiet main 2>&1) || update_refused "checkout: ${step_err:-git checkout main failed}"
step_err=$(git merge --quiet --ff-only origin/main 2>&1) || update_refused "fast-forward: ${step_err:-main cannot fast-forward to origin/main}"
say "update: ok (main at $(git rev-parse --short HEAD))"
if [ "$script_sum_before" != "$(cksum < "$SCRIPT_PATH")" ] && [ -z "${HPW_CODEX_RUN_REEXEC:-}" ]; then
    say "update: codex-run.sh changed; restarting once"
    HPW_CODEX_RUN_REEXEC=1 exec bash "$SCRIPT_PATH" "$@"
fi

# 1. The Codex allowance, outside the sandbox. A failure leaves the old file, which ages out,
#    so the claim's eligibility hook answers allowance-unreadable and nothing starts.
allowance_failed=0
if bash "$SCRIPT_DIR/codex-allowance.sh" read; then
    say "allowance read: ok"
else
    allowance_failed=$?
    say "allowance read: failed (exit $allowance_failed); the claim decides from the existing file"
fi

# 2. The claim, outside the sandbox. It runs the eligibility hook and writes the claim marker.
claim_args=(claim --repo "$REPO")
[ "$dry_run" -eq 1 ] && claim_args+=(--dry-run)
claim_out=$(bash "$SCRIPT_DIR/codex-worker.sh" "${claim_args[@]}")
claim_exit=$?
claim_line=$(printf '%s\n' "$claim_out" | tail -n 1)

if ! result=$(printf '%s' "$claim_line" | jq -er '.result' 2>/dev/null); then
    say "claim: no readable result (exit $claim_exit); codex exec not started"
    exit 1
fi
reason=$(printf '%s' "$claim_line" | jq -r '[.reason, .error, ((.skipped // [])[] | "#\(.issue) \(.reason)")]
    | map(select(. != null and . != "")) | join("; ")' 2>/dev/null)
issue=$(printf '%s' "$claim_line" | jq -r '.invocation.issue // .issue // empty' 2>/dev/null)

finish_without_session() {
    say "codex exec not started"
    if [ "$allowance_failed" -ne 0 ]; then exit 1; fi
    exit "$1"
}

case "$result" in
    claimed|continued)
        if [ "$claim_exit" -ne 0 ] || ! printf '%s' "$claim_line" | jq -e '.invocation | type == "object"' >/dev/null 2>&1; then
            say "claim: $result without an invocation (exit $claim_exit); codex exec not started"
            exit 1
        fi
        say "claim: $result #$issue"
        ;;
    dry-run)
        say "claim: dry-run #$issue (nothing written to GitHub)"
        finish_without_session 0
        ;;
    idle|waiting|refused|lost|ended|not-owner)
        say "claim: $result${reason:+ ($reason)}"
        finish_without_session 0
        ;;
    *)
        say "claim: $result${reason:+ ($reason)} (exit $claim_exit); codex exec not started"
        exit 1
        ;;
esac

# 3. One sandboxed `codex exec` with the invocation in the prompt.
invocation_json=$(printf '%s' "$claim_line" | jq -c '.invocation')
prompt="You are the scheduled HPW Codex worker session for ${REPO}. The launcher already ran \`scripts/codex-worker.sh claim\` outside the sandbox and claimed this item; do not run \`claim\` again.

Invocation (JSON): ${invocation_json}

Follow \`invocation.command_file\` for \`invocation.issue\`. When \`invocation.resume\` is set, continue on that branch and PR from that head; never open a new branch or PR. When \`invocation.fix_round\` is set, follow the fix-round rules of the command file on that PR. After each push run the \`invocation.progress\` command with the branch, the full head SHA and the PR. At the end run the \`invocation.finish\` command: \`--result done --head <full-sha>\` (the full 40-character SHA, as \`git rev-parse HEAD\` prints it) after the hand-off, or \`--result wait --reason <word>\` (for example \`usage-limit\` with \`--until <reset time>\`) when the session cannot finish."

# Subscription authentication only: every *_API_KEY variable and the Claude token stay out.
unset_args=(-u CLAUDE_CODE_OAUTH_TOKEN)
while IFS= read -r name; do
    case "$name" in *_API_KEY) unset_args+=(-u "$name") ;; esac
done < <(compgen -e)

# The sandbox keeps .git read-only, so `git fetch`, `commit`, `worktree add` and `push` would ask for an
# approval that no person can give (issue #828). Make the clone's common git directory writable, which
# also covers linked worktrees, and never ask: a denied command then fails at once. The sandbox, its
# network limit and the token boundary stay.
git_dir=$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
if [ -z "$git_dir" ] || [ ! -d "$git_dir" ]; then
    say "cannot find the git directory of $REPO_ROOT; codex exec not started"
    exit 1
fi

say "codex exec: started for #$issue (at most ${TIMEOUT}s, git directory $git_dir writable, approval never)"
env "${unset_args[@]}" timeout --kill-after=60 "$TIMEOUT" "$CODEX_BIN" exec \
    --add-dir "$git_dir" -c 'approval_policy="never"' "$prompt"
codex_exit=$?

if [ "$codex_exit" -eq 124 ] || [ "$codex_exit" -eq 137 ]; then
    say "codex exec: stopped at the ${TIMEOUT}s bound; the claim lease and the worker's recovery resume #$issue"
    exit 124
fi
if [ "$codex_exit" -ne 0 ]; then
    say "codex exec: failed (exit $codex_exit); the claim lease and the worker's recovery resume #$issue"
    exit "$codex_exit"
fi
say "codex exec: ended (exit 0)"
exit 0
