#!/usr/bin/env bash
# Claude Code PostToolUse / PostToolUseFailure hook that tells a running /implement session its turn count (issue #1059).
#
#   turn-count-hook.sh <limit> <handoff> <state-dir>
#
# Reads the hook JSON on stdin, adds 1 to the count kept in <state-dir>/turn-count and answers on stdout with
# hookSpecificOutput.additionalContext: the turn, the limit and the hand-off point, or from the hand-off point on
# the instruction to stop new work, push and hand off. The count is the number of hook calls, so it may run ahead
# of num_turns (several tool calls in one turn) and never runs behind it. Always exits 0 and never stops the
# session; a failure writes one "[TURN HOOK] <reason>" line to <state-dir>/turn-hook.log, which the dispatcher
# prints after the session ends, as does each "[TURN HOOK] message sent at turn <n>" line.

limit="${1:-}" handoff="${2:-}" dir="${3:-}"

log() { [[ -n "$dir" ]] && printf '[TURN HOOK] %s\n' "$1" >> "$dir/turn-hook.log" 2>/dev/null; return 0; }

main() {
    [[ "$limit" =~ ^[0-9]+$ && "$handoff" =~ ^[0-9]+$ && -d "$dir" ]] || { log "bad arguments: limit='$limit' handoff='$handoff' state-dir='$dir'"; return 0; }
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
    if (( n >= handoff )); then
        line="Turn $n of $limit: hand-off point reached. Start no new work; push your branch and hand off with --next implementation as /implement step 14 describes."
    else
        line="Turn $n of $limit; hand-off at turn $handoff."
    fi
    jq -cn --arg e "$event" --arg c "$line" '{hookSpecificOutput: {hookEventName: $e, additionalContext: $c}}' 2>/dev/null \
        || { log "hook output could not be built at turn $n"; return 0; }
    (( n < handoff )) || log "message sent at turn $n"
    return 0
}

main || true
exit 0
