#!/usr/bin/env bash
# scripts/dispatcher-cleanup.sh — /cleanup as a deterministic script (issue #264).
#
# The dispatcher calls this instead of starting a model session for /cleanup.
# It ports .claude/commands/cleanup.md; docs/DISPATCHER-MERGE-CLEANUP-MAP.md maps
# each step to a branch below and to a test. cleanup.md stays the source of
# truth for manual runs: an edit to it needs the matching edit here.
#
# Usage: dispatcher-cleanup.sh --issue <N> --repo <owner/name> [--pr <N>]
#
# The merged PR is the one given by --pr, or the newest merged PR whose body
# closes the issue. The sync and branch decisions belong to `hpw post-merge-sync`
# and `hpw branch-cleanup`, which classify the local state and refuse every
# unsafe action. Anything they keep (dirty, unrelated, ambiguous, in use, with
# unique content) is reported with its safe command and is not a failure.
#
# Exit 0: cleanup ran; kept items are reported. Exit 1: the PR is not confirmed
# merged, or a step failed. Exit 2: invalid invocation. Nothing is forced.
#
# Overridable for tests: HPW_BIN, SESSION_SUMMARY_SCRIPT, COMMENT_RETRY_DELAY (read by
# `hpw dispatcher write`).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HPW_BIN="${HPW_BIN:-$SCRIPT_DIR/hpw}"
SESSION_SUMMARY_SCRIPT="${SESSION_SUMMARY_SCRIPT:-$SCRIPT_DIR/session-summary.sh}"

ISSUE="" PR="" REPO=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --issue) ISSUE="${2:-}"; shift 2 ;;
        --pr)    PR="${2:-}"; shift 2 ;;
        --repo)  REPO="${2:-}"; shift 2 ;;
        *) echo "Error: unknown argument: $1" >&2; exit 2 ;;
    esac
done
[[ "$ISSUE" =~ ^[0-9]+$ ]] || { echo "Error: --issue must be an issue number." >&2; exit 2; }
[[ -z "$PR" || "$PR" =~ ^[0-9]+$ ]] || { echo "Error: --pr must be a PR number." >&2; exit 2; }
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "Error: --repo must be owner/name." >&2; exit 2; }

fail() { echo "/cleanup stopped for #$ISSUE: $*" >&2; exit 1; }

# Step 1: GitHub says the PR is merged, before anything local is touched. Which closed PR closes the issue is the
# dispatcher's one rule, `hpw dispatcher in-flight linked` (#1118); a failed read or rule changes nothing.
if [[ -z "$PR" ]]; then
    closed=$(gh api "repos/$REPO/pulls?state=closed&sort=updated&direction=desc&per_page=100" 2>/dev/null) \
        && jq -e 'type == "array"' >/dev/null 2>&1 <<< "$closed" || fail "the closed PRs could not be read from GitHub; nothing was changed."
    links=$(jq -c --argjson n "$ISSUE" '{issues: [$n], open: [], closed: .}' <<< "$closed" | "$HPW_BIN" dispatcher in-flight linked --repo "$REPO" --input - 2>/dev/null) \
        && PR=$(jq -er --arg n "$ISSUE" 'select(.result == "read") | .merged[$n] // ""' <<< "$links") || fail "hpw could not decide which closed PR closes #$ISSUE; nothing was changed."
fi
[[ -n "$PR" ]] || fail "no merged PR that closes #$ISSUE was found on GitHub; nothing was changed."
merged=$(gh api "repos/$REPO/pulls/$PR" --jq '(.merged_at != null)|tostring' 2>/dev/null) || merged=""
[[ "$merged" == "true" ]] || fail "GitHub does not report PR #$PR as merged; nothing was changed."
echo "PR #$PR is merged on GitHub; cleaning up for #$ISSUE."

# One line, at most 300 characters: a failing step's error text goes into the
# report and the Session Summary blocker, which must stay on one line (#408).
one_line() { local t; t=$(printf '%s' "$*" | tr '\r\n\t' '   ' | tr -s ' '); printf '%s' "${t:0:300}"; }

failed=()
kept=()
manual=()
did=()

# Steps 2-6: the local base branch (stale copy of the PR, fast-forward, verify).
sync_err=$(mktemp)
branch_err=$(mktemp)
trap 'rm -f "$sync_err" "$branch_err"' EXIT
sync_json=$("$HPW_BIN" post-merge-sync "$PR" --repo "$REPO" --execute --json 2>"$sync_err")
if ! jq -e '(.classification // null) != null and (has("error") | not)' >/dev/null 2>&1 <<< "$sync_json"; then
    # No JSON, or an error report such as {"ok":false,"error":"gh-command-failed"}.
    # Quote the error code, the failing command and its error output (#408); with
    # no JSON at all, quote the helper's own stderr.
    sync_detail=$(jq -r '[.error // empty, (if .command then (.command | map(tostring) | join(" ")) else empty end), .stderr // .message // empty] | map(select(. != "")) | join(": ")' <<< "$sync_json" 2>/dev/null)
    [[ -n "$sync_detail" ]] || sync_detail=$(cat "$sync_err")
    failed+=("post-merge-sync produced no report: $(one_line "$sync_detail")")
else
    classification=$(jq -r '.classification' <<< "$sync_json")
    failed_step=$(jq -r '.execution.failed_step // empty' <<< "$sync_json")
    echo "Local base branch: $classification"
    if [[ -n "$failed_step" ]]; then
        failed+=("post-merge-sync failed at: $failed_step")
    elif jq -e '.ok' >/dev/null <<< "$sync_json"; then
        did+=("local base branch: $classification")
    else
        kept+=("local base branch kept ($classification): $(jq -r '.blocking_reasons | join("; ")' <<< "$sync_json")")
    fi
    while IFS= read -r line; do [[ -n "$line" ]] && manual+=("$line"); done < <(jq -r '.manual_commands[]?' <<< "$sync_json")
fi

# Steps 7-15: local branches, worktrees and the remote topic branch.
branch_json=$("$HPW_BIN" branch-cleanup "$PR" --repo "$REPO" --execute --json 2>"$branch_err")
if ! jq -e . >/dev/null 2>&1 <<< "$branch_json"; then
    failed+=("branch-cleanup produced no report: $(one_line "$(cat "$branch_err")")")
else
    # A valid report with ok=false is a failed step (for example a verified
    # deletion that was refused); its kept entries and manual commands stay.
    if ! jq -e '.ok == true' >/dev/null 2>&1 <<< "$branch_json"; then
        branch_detail=$(jq -r '[.error // empty, .message // empty, (.blocking_reasons[]? // empty), (.kept[]? | select(.reason | test("failed")) | "\(.branch): \(.reason)")] | join("; ")' <<< "$branch_json")
        failed+=("branch-cleanup reported failure: $(one_line "${branch_detail:-no reason in the report}")")
    fi
    while IFS= read -r line; do [[ -n "$line" ]] && did+=("deleted: $line"); done < <(jq -r '.deleted[]?' <<< "$branch_json")
    while IFS= read -r line; do [[ -n "$line" ]] && kept+=("$line"); done < <(jq -r '.kept[]? | "\(.branch) kept: \(.reason)"' <<< "$branch_json")
    while IFS= read -r line; do [[ -n "$line" ]] && manual+=("$line"); done < <(jq -r '.manual_commands[]?' <<< "$branch_json")
fi

# Step 16: the end-of-run report.
echo "── /cleanup report for #$ISSUE (PR #$PR) ──"
echo "Done:";   [[ ${#did[@]} -gt 0 ]]    && printf '  - %s\n' "${did[@]}"    || echo "  - nothing"
echo "Kept:";   [[ ${#kept[@]} -gt 0 ]]   && printf '  - %s\n' "${kept[@]}"   || echo "  - nothing"
echo "Manual follow-up:"; [[ ${#manual[@]} -gt 0 ]] && printf '  %s\n' "${manual[@]}" || echo "  none"
[[ ${#failed[@]} -gt 0 ]] && { echo "Failed:"; printf '  - %s\n' "${failed[@]}"; }

# Closing comment on the issue.
if [[ ${#failed[@]} -gt 0 ]]; then blockers="${failed[*]}"; else blockers="none"; fi
checks="hpw post-merge-sync --execute, hpw branch-cleanup --execute"; [[ ${#kept[@]} -gt 0 ]] && checks+="; kept: ${#kept[@]} item(s), reported in the dispatcher log"
# Post-mortem facts (#870): a failed read is a line in the comment, never a failure.
pm=$("$HPW_BIN" post-mortem story --issue "$ISSUE" --pr "$PR" --repo "$REPO" --when-required 2>"$branch_err") || pm="Post-mortem: unreadable — $(one_line "$(head -n1 "$branch_err")")"; pm=${pm:+$'\n\n'$pm}
# Durable evidence: retried; a failed post fails the phase (a warning; the story is Done), text logged.
if summary=$(bash "$SESSION_SUMMARY_SCRIPT" --command cleanup --issue "$ISSUE" --pr "$PR" \
        --checks "$checks" --blockers "$blockers" --next done); then
    # The verified write (ADR-014 → Block 1, issue #432): up to 3 attempts, read
    # back, and on failure the exact text is left on the issue as an
    # evidence-pending comment (issue #348), so a later run posts it once.
    write_rc=0
    if body_file=$(mktemp); then
        printf '%s' "$summary$pm" > "$body_file"
        "$HPW_BIN" dispatcher write comment --repo "$REPO" --number "$ISSUE" --body-file "$body_file" \
            --evidence-item cleanup-summary --evidence-head - >/dev/null || write_rc=$?
        rm -f "$body_file"
    else
        write_rc=1
    fi
    if [[ $write_rc -ne 0 ]]; then
        echo "The closing comment on #$ISSUE could not be posted after 3 attempts. A later dispatcher run posts it; or post it manually:" >&2
        echo "$summary$pm" >&2
        failed+=("closing comment not posted")
    fi
else
    echo "The cleanup Session Summary could not be generated; no closing comment posted." >&2
    failed+=("closing comment not generated")
fi

[[ ${#failed[@]} -eq 0 ]] || { "$HPW_BIN" dispatcher rate-limit report --step cleanup <<< "${failed[*]}" >&2 || true; exit 1; }
exit 0
