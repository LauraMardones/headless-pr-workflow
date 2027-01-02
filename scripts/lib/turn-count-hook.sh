#!/usr/bin/env bash
# Claude Code PostToolUse / PostToolUseFailure hook that tells a running /implement session its turn count (issue #1059).
#
#   turn-count-hook.sh <limit> <handoff> <later-limit> <state-dir>
#
# Reads the hook JSON on stdin, adds 1 to the count kept in <state-dir>/turn-count and answers on stdout with
# hookSpecificOutput.additionalContext: before the hand-off point the turn, the limit and the hand-off point; from
# the hand-off point up to the later limit (issue #1237) the closing steps for a session whose code is done and
# pushed, and the push and hand-off for any other session; from the later limit on the push and hand-off now. The
# count is the number of hook calls, so it may run ahead of num_turns (several tool calls in one turn) and never
# runs behind it. Always exits 0 and never stops the session; a failure writes one "[TURN HOOK] <reason>" line to
# <state-dir>/turn-hook.log, which the dispatcher prints after the session ends, as does each "[TURN HOOK] message
# sent at turn <n>" and "[TURN HOOK] later-limit message sent at turn <n>" line. When turn-hook.log cannot be
# written, the line goes to stderr and, as "[TURN HOOK] log not writable: <line>", to <state-dir>/turn-hook.failed.
#
#   turn-count-hook.sh --log <state-dir>
#
# What claude_turn_hook_log (scripts/lib/claude-session.sh) prints after the session: turn-hook.log and
# turn-hook.failed and, for a session that reached the hand-off point, the path it took: "[TURN HOOK] path:
# closing-steps" when the last handoff it generated in <state-dir>/stream.jsonl says --next review, "hand-off" for
# --next implementation, "unknown" for neither or for an unreadable stream. Always exits 0.

print_log() {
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
}

if [[ "${1:-}" == --log ]]; then print_log "${2:-}" || true; exit 0; fi

limit="${1:-}" handoff="${2:-}" later="${3:-}" dir="${4:-}"

log() {
    [[ -n "$dir" ]] || return 0
    { printf '[TURN HOOK] %s\n' "$1" >> "$dir/turn-hook.log"; } 2>/dev/null && return 0
    printf '[TURN HOOK] log not writable: %s\n' "$1" | tee -a "$dir/turn-hook.failed" >&2 2>/dev/null
    return 0
}

main() {
    [[ "$limit" =~ ^[0-9]+$ && "$handoff" =~ ^[0-9]+$ && "$later" =~ ^[0-9]+$ && -d "$dir" ]] \
        || { log "bad arguments: limit='$limit' handoff='$handoff' later-limit='$later' state-dir='$dir'"; return 0; }
    local input event n=0 raw line
    input=$(cat) || { log "stdin unreadable"; return 0; }
    event=$(jq -er '.hook_event_name | strings' <<< "$input" 2>/dev/null) || { log "hook input is not JSON with a hook_event_name"; return 0; }
    case "$event" in PostToolUse|PostToolUseFailure) ;; *) log "unexpected hook event '$event'"; return 0 ;; esac
    if [[ -e "$dir/turn-count" ]]; then
        raw=$(cat "$dir/turn-count" 2>/dev/null) || { log "count file unreadable"; return 0; }
        [[ "$raw" =~ ^[0-9]+$ ]] || { log "count file damaged: '$raw'"; return 0; }
        n=$((10#$raw))
    fi
    n=$((n + 1))
    printf '%s\n' "$n" > "$dir/turn-count" 2>/dev/null || { log "count file not writable"; return 0; }
    if (( n >= later )); then
        line="Turn $n of $limit: later limit $later reached. Push your branch and hand off now with --next implementation as /implement step 14 describes."
    elif (( n >= handoff )); then
        line="Turn $n of $limit: hand-off point reached; start no new work. If your code is done and pushed (/implement step 14), do the closing steps before turn $later: self-review, conflict with main, CI and own-change test fixes, Ready for review, review request and Session Summary. Otherwise push your branch and hand off with --next implementation as /implement step 14 describes."
    else
        line="Turn $n of $limit; hand-off at turn $handoff."
    fi
    jq -cn --arg e "$event" --arg c "$line" '{hookSpecificOutput: {hookEventName: $e, additionalContext: $c}}' 2>/dev/null \
        || { log "hook output could not be built at turn $n"; return 0; }
    if (( n >= later )); then log "later-limit message sent at turn $n"; elif (( n >= handoff )); then log "message sent at turn $n"; fi
    return 0
}

main || true
exit 0
