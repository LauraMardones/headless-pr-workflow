#!/usr/bin/env bash
# Shim that asks `hpw` what a review-loop story's conflicting PR needs.
#
# The shim of the one conflict-round rule (issue #449, issue #683):
# `hpw dispatcher conflict-round decide` (src/headless_pr_workflow/dispatcher/
# conflict_round.py, decide_conflict_round) decides what a review-loop story's
# linked PR needs. scripts/dispatcher-poll.sh and the resume pass of
# scripts/dispatcher-invoke.sh both call it here, so they cannot disagree. A
# stopped conflict round is never resumed: the rule reads only GitHub facts as
# they are now, and nothing records an open round.
#
# conflict_round_rule <dispatcher-login> <bookkeeping-login> <po-login>
# (<dispatcher-login> may be a comma-separated list: the logins whose
# dispatcher markers count, issue #666)
#   Reads three JSON values on stdin, in this order: the PR as GitHub returns
#   it from repos/<repo>/pulls/<n>, the story's comments (one array, all
#   authors) and the PR's conversation comments (one array, all authors).
#   Prints the rule's word: not-open, fix-round-due, unknown, clean,
#   ownerless, ownerless-reported, tried, blocked or owed (their meaning is in
#   conflict_round.py). When the facts cannot be read or the rule cannot
#   decide, it prints no word and fails, which both callers read as
#   unreadable.
conflict_round_rule() {
    local out
    out=$(jq -cs '{pr: .[0], story_comments: .[1], pr_comments: .[2]}' \
        | "${HPW_BIN:-$(dirname "${BASH_SOURCE[0]}")/../hpw}" dispatcher conflict-round decide \
            --dispatcher "$1" --bookkeeping "$2" --po-login "$3") || return 1
    jq -er '.word | strings' <<< "$out" 2>/dev/null
}
