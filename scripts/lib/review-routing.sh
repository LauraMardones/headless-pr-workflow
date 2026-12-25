#!/usr/bin/env bash
# Shim that picks the review path of a story through `hpw dispatcher admission`.
#
# The review path of a story (issues #263, #293, #315, #709; ADR-006, ADR-012),
# shared by scripts/dispatcher-invoke.sh and scripts/dispatcher-poll.sh. A thin
# shim: the rule and its tables (REVIEW_EXECUTOR_ROUTING for a dispatcher
# /review session, CODEX_REVIEW_LOOP_ROUTING for the Codex review loop) live in
# admission.py review_path, reached through `hpw dispatcher admission executor`.
#
# Source this file; it only declares one helper.
# Requires: bash 4+, jq, HPW_BIN

# review_path_of <executor-suffix>... — prints session, loop or none (the
# answer of the one rule); none when the rule cannot be read.
review_path_of() {
    local out path=""
    out=$("$HPW_BIN" dispatcher admission executor --labels "$(printf 'executor:%s ' "$@")" 2>/dev/null) || true
    path=$(jq -r '.review_path // empty' <<< "$out" 2>/dev/null) || path=""
    echo "${path:-none}"
}
