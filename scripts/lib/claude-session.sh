#!/usr/bin/env bash
# Shared helper that starts every Claude Code process on the PO's subscription token.
#
# Shared helper for every Claude Code process the dispatcher starts on the
# PO's subscription token (ADR-012, issue #314): the allowance probe in
# scripts/dispatcher-allowance.sh and the sessions started by
# invoke_executor_command() in scripts/dispatcher-invoke.sh.
#
# Source it; it defines functions only and changes no shell options.
#
#   claude_clean_token <value>
#       Prints <value> with every whitespace character removed. A secret saved
#       with a trailing space or line break otherwise fails with an
#       unexplained 401 (ADR-012 trial).
#
#   claude_scrubbed_exec <clean-token> <command> [args...]
#       Runs <command> with CLAUDE_CODE_OAUTH_TOKEN set to <clean-token> and
#       with every environment variable whose name starts with ANTHROPIC_
#       removed, so Claude Code can only sign in with the subscription token:
#       no metered key, no other auth token and no redirected base URL. Also
#       removes the App's private key (APP_PRIVATE_KEY) and the board-only
#       PROJECT_TOKEN variable (HPW_BOARD_TOKEN) and DISPATCH_HPW_PIN_DIR (#723),
#       which no session may hold (issue #666, ADR-017); the GitHub token is the App's.
#       Returns the command's exit code.
#
# The scrub works on the name prefix, so no key name is written in scripts/
# (the F308.2 test in tests/test_dispatcher_metered_path_removed.py checks that).

# Never in a session's environment (issue #666): the App's private key and the
# board-only PROJECT_TOKEN variable; the run's pinned hpw directory (#723), checkout root and state folders (#1038).
CLAUDE_SESSION_DENIED_VARS=(APP_PRIVATE_KEY HPW_BOARD_TOKEN DISPATCH_HPW_PIN_DIR DISPATCH_CHECKOUT_ROOT DISPATCHER_STATE_DIR USAGE_LIMIT_STATE_DIR ALLOWANCE_STATE_DIR)

claude_clean_token() {
    printf '%s' "${1:-}" | tr -d '[:space:]'
}

claude_scrubbed_exec() {
    local token="$1"; shift
    local -a unset_args=()
    local name
    while IFS= read -r name; do
        [[ -n "$name" ]] && unset_args+=(-u "$name")
    done < <(compgen -e -X '!ANTHROPIC_*' || true)
    for name in "${CLAUDE_SESSION_DENIED_VARS[@]}"; do
        unset_args+=(-u "$name")
    done
    env "${unset_args[@]}" CLAUDE_CODE_OAUTH_TOKEN="$token" "$@"
}

#   claude_turn_hook_args <work-dir> <slash-command> <limit> <handoff>
#       For an /implement session (issue #1059) writes <work-dir>/turn-settings.json, which runs
#       scripts/lib/turn-count-hook.sh after every tool call (PostToolUse and PostToolUseFailure), and prints
#       "--settings <file>"; prints nothing for any other session. The hook also gets the later limit (issue #1237),
#       seven eighths of <limit> rounded down, so the story branch cannot move it.
#   claude_turn_hook_log <work-dir>
#       Prints the hook's [TURN HOOK] lines and, for a session that reached the hand-off point, the path it took:
#       "[TURN HOOK] path: closing-steps" when the last handoff it generated in <work-dir>/stream.jsonl says
#       --next review, "hand-off" for --next implementation, "unknown" for neither. Always returns 0.
claude_turn_hook_args() {
    [[ "$2" == implement ]] || return 0
    local hook cmd later=""
    hook="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/turn-count-hook.sh"
    [[ "$3" =~ ^[0-9]+$ ]] && later=$(( 10#$3 * 7 / 8 ))
    printf -v cmd '%q %q %q %q %q' "$hook" "$3" "$4" "$later" "$1"
    jq -n --arg c "$cmd" '{hooks: {PostToolUse: [{hooks: [{type: "command", command: $c}]}], PostToolUseFailure: [{hooks: [{type: "command", command: $c}]}]}}' > "$1/turn-settings.json" || return 0
    printf '%s\n' "--settings $1/turn-settings.json"
}

claude_turn_hook_log() {
    local lines="" next
    if [[ -f "$1/turn-hook.log" ]]; then
        lines=$(cat "$1/turn-hook.log" 2>/dev/null) || lines="[TURN HOOK] turn-hook.log unreadable"
    fi
    [[ -f "$1/turn-hook.failed" ]] && lines+=$'\n'"$(cat "$1/turn-hook.failed" 2>/dev/null)"
    lines="${lines#$'\n'}"
    [[ -n "$lines" ]] && printf '%s\n' "$lines"
    [[ "$lines" == *"message sent at turn "* ]] || return 0
    if [[ ! -r "$1/stream.jsonl" ]]; then
        printf '%s\n' "[TURN HOOK] stream.jsonl unreadable; path unknown" "[TURN HOOK] path: unknown"
        return 0
    fi
    next=$(jq -rR 'fromjson? | objects | select(.type == "assistant") | .message.content[]?
                   | select(.type? == "tool_use") | .input.command? | strings' "$1/stream.jsonl" 2>/dev/null \
        | grep -oE 'session-summary\.sh[^|;&]*--next[ =]+(review|implementation)' | tail -n 1)
    case "$next" in
        *review) printf '%s\n' "[TURN HOOK] path: closing-steps" ;;
        *implementation) printf '%s\n' "[TURN HOOK] path: hand-off" ;;
        *) printf '%s\n' "[TURN HOOK] path: unknown" ;;
    esac
    return 0
}

#   claude_limit_stop <events.jsonl>
#       Decides whether a finished session was stopped by a provider usage
#       limit (issue #316). <events.jsonl> holds one stream-json object per
#       line. Returns 0 for a limit stop and prints the reset time as Unix
#       seconds on stdout, or nothing when the stream has none; returns 1 for
#       everything else, printing nothing. A limit stop is a final `result`
#       that is not a success and carries `rate_limit` or `rate_limit_error`
#       in `error`, `subtype`, `error_type` or `error_category` (or
#       `api_error_status` 429), or a `rate_limit_event` whose
#       `rate_limit_info.status` is "rejected" when the stream has no
#       successful result. The reset time is `rate_limit_info.resetsAt` of the
#       last rejected event, else the latest `unifiedWindows.*.resetsAt` of a
#       window at or above utilization 1. Used by the dispatcher's sessions;
#       refinement sessions (#319) reuse it.

claude_limit_stop() {
    local out
    out=$("${HPW_BIN:-$(dirname "${BASH_SOURCE[0]}")/../hpw}" dispatcher usage-gate limit-stop --events "$1" 2>/dev/null) || return 1
    case "$out" in
        "limit:"*) printf '%s\n' "${out#limit:}"; return 0 ;;
        *) return 1 ;;
    esac
}
