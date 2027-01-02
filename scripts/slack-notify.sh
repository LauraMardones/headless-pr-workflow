#!/usr/bin/env bash
# Posts a Block Kit message to the Slack webhook for each dispatcher notification event.
#
# Slack notification adapter — posts a Block Kit message to an incoming webhook
# for any of the dispatcher notification event types.
# Implements: issue #178, issue #204
#
# Usage:
#   SLACK_WEBHOOK_URL=<url> bash scripts/slack-notify.sh <EVENT_TYPE> <CONTEXT_JSON>
#
# Supported EVENT_TYPE values:
#   decision_blocker          fields: story_title, issue_url, blocker_type, unblocked_when,
#                                     question, options, recommendation, next_steps (the last four
#                                     optional; missing ones are named in the message; next_steps
#                                     is one "Next step <letter>:" line per option, issue #608;
#                                     feature, epic, found_under and effect_on_epic, issue #1112:
#                                     "unknown" when absent, effect_on_epic split, never cut)
#   po_blocker                fields: story_title, issue_url, blocker_type, unblocked_when,
#                                     state, cause, next_step (cause optional; a blocker only the PO
#                                     resolves, resumed by a standalone "/unblock" line, issue #359;
#                                     next_step is the declaration's "Next step:" text, issue #606;
#                                     "(unknown)" is shown when it is absent, e.g. a queued event;
#                                     feature, epic, found_under: "unknown" when absent, issue #1112)
#   evidence_unwritable       fields: story_title, story_number, issue_url, item, target_number,
#                                     target_url, minutes, has_pending_text (merge or cleanup evidence
#                                     missing and the story cannot be written, issue #372;
#                                     next_step is the rendered "Next step:" text and docs_url the
#                                     token documentation, issue #892; "(unknown)" is shown when
#                                     next_step is absent, e.g. a queued event)
#   feature_closure_confirmation  fields: feature_title, summary_url, next_step (issue #891;
#                                     "(unknown)" is shown when next_step is absent, e.g. a queued event)
#   epic_closure_approval     fields: epic_title, summary_url, next_step (as above)
#   catch_all_wait            fields: issue, issue_title, issue_url, kind, since, days, next_step (issue #1014:
#                                     a catch-all issue waited more than 5 days; "(unknown)" when next_step is absent)
#   placement_list            fields: week, count, url, rows (each issue, title), instructions, next_step (issue
#                                     #1171: the weekly placement list on the catch-all Feature; "(unknown)" when next_step is absent)
#   catch_all_overdue         fields: week, list_url, count, rows (each issue, title, url, days, since), next_step (issue
#                                     #1180: the rows of one weekly list unanswered for 5 days; "(unknown)" without next_step)
#   placement_list_missed     fields: week, count, rows (as above, days since sorting), next_step (issue #1180: weekly
#                                     questions not delivered within 7 days; "(unknown)" when next_step is absent)
#   merge_hold_reminder       fields: issue, issue_title, issue_url, since, hours, prs, next_step (issue #1226)
#   red_flow_health           fields: signal, wip_count, blocked_count, board_url
#   dispatcher_error          fields: error_description, last_action
#   usage_limit_reached       fields: sessions_today, limit, settings_url
#   failure_stop              fields: threshold, window_hours, sessions (each issue, title,
#                                     issue_url, step, run_url), settings_url, issue_url, restart (issue #503: the
#                                     dispatcher stopped after repeated failed sessions)
#   dispatch_trigger_stopped  fields: age, last_created_at, next_step, docs_url (issue #339;
#                                     age is "none" when no dispatched run exists; next_step is the
#                                     number-less terminal line of `hpw next-step render` without its
#                                     "Next step: " label, issue #890; check_command is the older
#                                     field and is shown only when next_step is absent)
#
# Exit codes:
#   0  — message sent successfully, or unrecognised event type (warning logged, no request made)
#   1  — SLACK_WEBHOOK_URL absent
#   non-zero — curl transport failure
#
# Requirements: bash, curl, jq

set -euo pipefail

# ─── Arguments ────────────────────────────────────────────────────────────────

if [[ $# -lt 2 ]]; then
    echo "Usage: $0 <EVENT_TYPE> <CONTEXT_JSON>" >&2
    exit 1
fi

EVENT_TYPE="$1"
CONTEXT_JSON="$2"

# ─── Validate SLACK_WEBHOOK_URL ───────────────────────────────────────────────

if [[ -z "${SLACK_WEBHOOK_URL:-}" ]]; then
    echo "Error: SLACK_WEBHOOK_URL is not set. Set the environment variable before calling this script." >&2
    exit 1
fi

# ─── Build Block Kit payload per event type ──────────────────────────────────

build_payload() {
    local event="$1"
    local ctx="$2"

    case "$event" in

        decision_blocker)
            # Block Kit allows 3000 characters per section text and 50 blocks;
            # the payload has a fixed number of blocks and every text is capped
            # below 3000. Options are cut consequence-first (letter and name
            # stay); question and recommendation are cut last, with the
            # larger caps. The issue link and the next steps are never cut (issue #608);
            # long next steps are split across sections of at most 2900 characters.
            printf '%s' "$ctx" | jq -n 'input as $c |
                def cut($n): if length > $n then .[0:($n - 1)] + "…" else . end;
                def str: if type == "string" then . else "" end;
                def clean: str | sub("^\\s+"; "") | sub("\\s+$"; "");
                def cut_option($n):
                    if length <= $n then .
                    else (index(" — ")) as $i
                        | if $i == null or $i + 4 >= $n then cut($n)
                          else .[0:($i + 3)] + (.[($i + 3):] | cut($n - $i - 3)) end
                    end;
                def cut_options($total):
                    split("\n") | map(select(test("\\S"))) as $ls
                    | ($ls | length) as $k
                    | if $k == 0 then ""
                      else (($total - $k + 1) / $k | floor) as $per
                        | $ls | map(cut_option($per)) | join("\n") end;
                def pieces($n):
                    if length <= $n then [.] else [.[0:$n]] + (.[$n:] | pieces($n)) end;
                def pack($n):
                    reduce (split("\n")[] | pieces($n)[]) as $l ([];
                        if length > 0 and (.[-1] | length) + 1 + ($l | length) <= $n
                        then (.[-1] = .[-1] + "\n" + $l) else . + [$l] end);
                ($c.story_title | clean) as $title
                | ($c.issue_url | clean) as $url
                | ($c.blocker_type | clean) as $type
                | ($c.unblocked_when | clean) as $uw
                | ($c.question | clean) as $q
                | ($c.options | clean) as $o
                | ($c.recommendation | clean) as $r
                | ($c.next_steps | clean) as $ns
                | ($c.feature | clean) as $feature
                | ($c.epic | clean) as $epic
                | ($c.found_under | clean) as $found
                | ($c.effect_on_epic | clean) as $eff
                | ([if $q == "" then "Question" else empty end,
                    if $o == "" then "Options" else empty end,
                    if $r == "" then "Recommendation" else empty end,
                    if $ns == "" then "Next step" else empty end]) as $missing
                | {blocks: ([
                    {type: "section", text: {type: "mrkdwn", text: ":warning: *Decision Blocker*"}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Story:* " + (if $title == "" then "(unknown)" else $title | cut(500) end)
                        + "\n*Blocker type:* " + (if $type == "" then "(unknown)" else $type | cut(100) end))}}
                  ]
                  + [{type: "section", text: {type: "mrkdwn", text: (
                        "*Feature:* " + (if $feature == "" then "unknown" else $feature | cut(500) end)
                        + "\n*Epic:* " + (if $epic == "" then "unknown" else $epic | cut(500) end)
                        + "\n*Found under:* " + (if $found == "" then "unknown" else $found | cut(500) end))}}]
                  + (if $q != "" then [{type: "section", text: {type: "mrkdwn", text: ("*Question:* " + ($q | cut(1000)))}}] else [] end)
                  + (if $o != "" then [{type: "section", text: {type: "mrkdwn", text: ("*Options:*\n" + ($o | cut_options(2500)))}}] else [] end)
                  + (if $eff != "" then ([$eff | pack(2900)] | .[0] | to_entries | map({type: "section", text: {type: "mrkdwn", text: ((if .key == 0 then "*Effect on Epic:*\n" else "" end) + .value)}}))
                     else [{type: "section", text: {type: "mrkdwn", text: "*Effect on Epic:* unknown"}}] end)
                  + (if $ns != "" then ([$ns | pack(2900)] | .[0] | to_entries | map({type: "section", text: {type: "mrkdwn", text: ((if .key == 0 then "*Next steps:*\n" else "" end) + .value)}})) else [] end)
                  + (if $r != "" then [{type: "section", text: {type: "mrkdwn", text: ("*Recommendation:* " + ($r | cut(1000)))}}] else [] end)
                  + (if ($missing | length) > 0 then [{type: "section", text: {type: "mrkdwn", text: ("_Declaration is missing: " + ($missing | join(", ")) + "_")}}] else [] end)
                  + [
                    {type: "section", text: {type: "mrkdwn", text: ("*Unblocked when:* " + (if $uw == "" then "(unknown)" else $uw | cut(1000) end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Issue:* " + (if $url != "" then "<" + $url + "|View issue>" else "(no URL)" end))}}
                  ]
                  + (if $ns == "" then [{type: "section", text: {type: "mrkdwn", text: "To answer: reply on the issue with your decision and a line that is exactly `/unblock`."}}] else [] end))}'
            ;;

        po_blocker)
            # A blocker the dispatcher posted and only the PO can resolve
            # (issue #359). Every text is capped below Block Kit's 3000
            # characters; the issue link and the next step are never cut.
            printf '%s' "$ctx" | jq -n 'input as $c |
                def cut($n): if length > $n then .[0:($n - 1)] + "…" else . end;
                def str: if type == "string" then . else "" end;
                def clean: str | sub("^\\s+"; "") | sub("\\s+$"; "");
                def or_unknown($n): if . == "" then "(unknown)" else cut($n) end;
                ($c.story_title | clean) as $title
                | ($c.issue_url | clean) as $url
                | ($c.blocker_type | clean) as $type
                | ($c.unblocked_when | clean) as $uw
                | ($c.state | clean) as $state
                | ($c.cause | clean) as $cause
                | ($c.next_step | clean) as $next
                | ($c.feature | clean) as $feature
                | ($c.epic | clean) as $epic
                | ($c.found_under | clean) as $found
                | {blocks: ([
                    {type: "section", text: {type: "mrkdwn", text: ":octagonal_sign: *Story stopped — waiting for the PO*"}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Story:* " + ($title | or_unknown(500))
                        + "\n*Blocker type:* " + ($type | or_unknown(100)))}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Feature:* " + (if $feature == "" then "unknown" else $feature | cut(500) end)
                        + "\n*Epic:* " + (if $epic == "" then "unknown" else $epic | cut(500) end)
                        + "\n*Found under:* " + (if $found == "" then "unknown" else $found | cut(500) end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Unblocked when:* " + ($uw | or_unknown(1000)))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*State of in-progress work:* " + ($state | or_unknown(1000)))}}
                  ]
                  + (if $cause != "" then [{type: "section", text: {type: "mrkdwn", text: ("*Cause:* " + ($cause | cut(1000)))}}] else [] end)
                  + [
                    {type: "section", text: {type: "mrkdwn", text: ("*Issue:* " + (if $url != "" then "<" + $url + "|View issue>" else "(no URL)" end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Next step:* " + (if $next == "" then "(unknown)" else $next end))}}
                  ])}'
            ;;

        evidence_unwritable)
            # Required evidence has been missing for a while and the story's
            # comments cannot be written (issue #372). The link and the advice
            # are never cut.
            printf '%s' "$ctx" | jq -n 'input as $c |
                def cut($n): if length > $n then .[0:($n - 1)] + "…" else . end;
                def str: if type == "string" then . else "" end;
                def clean: str | sub("^\\s+"; "") | sub("\\s+$"; "");
                def or_unknown($n): if . == "" then "(unknown)" else cut($n) end;
                ($c.story_title | clean) as $title
                | ($c.story_number | tostring | clean) as $num
                | ($c.issue_url | clean) as $url
                | ($c.item | clean) as $item
                | ($c.target_number | tostring | clean) as $tn
                | ($c.target_url | clean) as $tu
                | (if ($c.minutes | type) == "number" then ($c.minutes | tostring) else "" end) as $min
                | ($c.next_step | clean) as $next
                | ($c.docs_url | clean) as $docs
                | {blocks: [
                    {type: "section", text: {type: "mrkdwn", text: ":warning: *Evidence missing — the dispatcher cannot write to the story*"}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Story:* #" + ($num | or_unknown(20)) + " " + ($title | or_unknown(500))
                        + "\n*Missing item:* " + ($item | or_unknown(100))
                        + "\n*Belongs on:* " + (if $tu != "" then "<" + $tu + "|#" + $tn + ">" else "#" + ($tn | or_unknown(20)) end)
                        + "\n*Missing for:* " + (if $min == "" then "(unknown)" else $min + " min" end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Issue:* " + (if $url != "" then "<" + $url + "|View story>" else "(no URL)" end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Next step:* " + (if $next == "" then "(unknown)" else $next end))}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Write fix:* "
                        + (if $docs != "" then "<" + $docs + "|GitHub token and its permissions>" else "see the GitHub Token section of docs/DISPATCHER-CONFIG.md" end)
                        + "\nThis alert stops once the evidence is posted.")}}
                  ]}'
            ;;

        feature_closure_confirmation)
            local feature_title summary_url next_step
            feature_title=$(echo "$ctx" | jq -r '.feature_title // "(unknown)"')
            summary_url=$(echo "$ctx" | jq -r '.summary_url // ""')
            next_step=$(echo "$ctx" | jq -r '(.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")')
            jq -n \
                --arg feature_title "$feature_title" \
                --arg summary_url "$summary_url" \
                --arg next_step "$next_step" \
                '{
                    blocks: [
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ":white_check_mark: *Feature Closure — Confirmation Requested*" }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Feature:* " + $feature_title) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Summary:* " + (if $summary_url != "" then "<" + $summary_url + "|View summary>" else "(no URL)" end)) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Next step:* " + (if $next_step == "" then "(unknown)" else $next_step end)) }
                        }
                    ]
                }'
            ;;

        epic_closure_approval)
            local epic_title summary_url next_step
            epic_title=$(echo "$ctx" | jq -r '.epic_title // "(unknown)"')
            summary_url=$(echo "$ctx" | jq -r '.summary_url // ""')
            next_step=$(echo "$ctx" | jq -r '(.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")')
            jq -n \
                --arg epic_title "$epic_title" \
                --arg summary_url "$summary_url" \
                --arg next_step "$next_step" \
                '{
                    blocks: [
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ":trophy: *Epic Closure — Approval Requested*" }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Epic:* " + $epic_title) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Summary:* " + (if $summary_url != "" then "<" + $summary_url + "|View summary>" else "(no URL)" end)) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Next step:* " + (if $next_step == "" then "(unknown)" else $next_step end)) }
                        }
                    ]
                }'
            ;;

        catch_all_wait)
            local issue_title issue_url issue_no kind since days next_step
            issue_no=$(echo "$ctx" | jq -r '.issue // "?"')
            issue_title=$(echo "$ctx" | jq -r '.issue_title // "(unknown)"')
            issue_url=$(echo "$ctx" | jq -r '.issue_url // ""')
            kind=$(echo "$ctx" | jq -r '.kind // "(unknown)"')
            since=$(echo "$ctx" | jq -r '.since // "(unknown)"')
            days=$(echo "$ctx" | jq -r '.days // "?"')
            next_step=$(echo "$ctx" | jq -r '(.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")')
            jq -n \
                --arg issue "$issue_no" --arg title "$issue_title" --arg url "$issue_url" --arg kind "$kind" \
                --arg since "$since" --arg days "$days" --arg next_step "$next_step" \
                '{
                    blocks: [
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ":hourglass_flowing_sand: *Catch-all issue waits too long*" }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Issue:* " + (if $url != "" then "<" + $url + "|#" + $issue + " " + $title + ">" else "#" + $issue + " " + $title end)) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Waiting:* " + $kind + ", " + $days + " days since " + $since) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Next step:* " + (if $next_step == "" then "(unknown)" else $next_step end)) }
                        }
                    ]
                }'
            ;;

        placement_list)
            echo "$ctx" | jq -c '
                ((.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")) as $step
                | (.url // "") as $url | ((.rows // []) | if type == "array" then . else [] end) as $rows
                | {blocks: [
                    {type: "section", text: {type: "mrkdwn", text: (":card_index_dividers: *Placement questions, week "
                        + (.week // "(unknown)" | tostring) + "*: " + (.count // ($rows | length) | tostring) + " waiting")}},
                    {type: "section", text: {type: "mrkdwn", text: ("*List:* " + (if $url != "" then "<" + $url + "|View the list on GitHub>" else "(no URL)" end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Rows:*\n" + (if $rows == [] then "(none)" else
                        ($rows | map("#" + (.issue // "?" | tostring) + " " + (.title // "(unknown)" | tostring)) | join("\n")) end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Reply:* " + (.instructions // "(unknown)" | tostring))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Next step:* " + (if $step == "" then "(unknown)" else $step end))}}
                ]}'
            ;;

        catch_all_overdue|placement_list_missed)
            echo "$ctx" | jq -c --arg event "$event" '
                ((.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")) as $step
                | ((.rows // []) | if type == "array" then . else [] end) as $rows | (.list_url // "") as $url
                | (.week // "(unknown)" | tostring) as $week | (.count // ($rows | length) | tostring) as $count
                | {blocks: ([
                    {type: "section", text: {type: "mrkdwn", text: (if $event == "catch_all_overdue"
                        then ":alarm_clock: *Placement questions unanswered for 5 days*: " + $count + " of the list of week " + $week
                        else ":warning: *Placement list missed, week " + $week + "*: " + $count + " not delivered within 7 days" end)}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Rows:*\n" + (if $rows == [] then "(none)" else ($rows | map(
                        ((.url // "") | tostring) as $u | ("#" + (.issue // "?" | tostring) + " " + (.title // "(unknown)" | tostring)) as $n
                        | (if $u != "" then "<" + $u + "|" + $n + ">" else $n end) + ", " + (.days // "?" | tostring) + " days") | join("\n")) end))}}
                ] + (if $event == "catch_all_overdue" then [{type: "section", text: {type: "mrkdwn",
                        text: ("*List:* " + (if $url != "" then "<" + $url + "|View the list on GitHub>" else "(no URL)" end))}}] else [] end)
                  + [{type: "section", text: {type: "mrkdwn", text: ("*Next step:* " + (if $step == "" then "(unknown)" else $step end))}}])}'
            ;;

        red_flow_health)
            local signal wip_count blocked_count board_url
            signal=$(echo "$ctx" | jq -r '.signal // "(unknown)"')
            wip_count=$(echo "$ctx" | jq -r '.wip_count // "?"')
            blocked_count=$(echo "$ctx" | jq -r '.blocked_count // "?"')
            board_url=$(echo "$ctx" | jq -r '.board_url // ""')
            jq -n \
                --arg signal "$signal" \
                --arg wip_count "$wip_count" \
                --arg blocked_count "$blocked_count" \
                --arg board_url "$board_url" \
                '{
                    blocks: [
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ":red_circle: *Red Flow Health Signal*" }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Signal:* " + $signal + "\n*WIP count:* " + $wip_count + "\n*Blocked count:* " + $blocked_count) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Board:* " + (if $board_url != "" then "<" + $board_url + "|View board>" else "(no URL)" end)) }
                        }
                    ]
                }'
            ;;

        dispatcher_error)
            local error_description last_action
            error_description=$(echo "$ctx" | jq -r '.error_description // "(unknown)"')
            last_action=$(echo "$ctx" | jq -r '.last_action // "(unknown)"')
            jq -n \
                --arg error_description "$error_description" \
                --arg last_action "$last_action" \
                '{
                    blocks: [
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ":x: *Dispatcher Error*" }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Error:* " + $error_description) }
                        },
                        {
                            type: "section",
                            text: { type: "mrkdwn", text: ("*Last action:* " + $last_action) }
                        }
                    ]
                }'
            ;;

        failure_stop)
            # One message when the stop is recorded (issue #503); the layout of
            # usage_limit_reached. Each counted session is one line, the list is
            # capped below Block Kit's 3000 characters, the restart line never.
            printf '%s' "$ctx" | jq -n 'input as $c |
                def cut($n): if length > $n then .[0:($n - 1)] + "…" else . end;
                def str: if type == "string" then . elif type == "number" then tostring else "" end;
                ($c.threshold | str) as $threshold
                | ($c.window_hours | str) as $window
                | ($c.settings_url | str) as $settings_url
                | ($c.issue_url | str) as $issue_url
                | ($c.restart | str) as $restart
                | ([($c.sessions // [])[] | ("• " + (if (.issue_url | str) != "" then "<" + (.issue_url | str) + "|#" + (.issue | str) + " " + (.title | str | cut(120)) + ">" else "#" + (.issue | str) + " " + (.title | str | cut(120)) end)
                      + " — /" + (.step | str) + " — <" + (.run_url | str) + "|run>")] | join("\n")) as $lines
                | { blocks: [
                    { type: "section", text: { type: "mrkdwn", text: ":rotating_light: *Repeated failed sessions -- Dispatcher Stopped*" } },
                    { type: "section", text: { type: "mrkdwn", text: ("The dispatcher starts no new session: " + (if $threshold == "" then "(unknown)" else $threshold end) + " sessions failed within " + (if $window == "" then "(unknown)" else $window end) + " hours.\n*Failed sessions:*\n" + (if $lines == "" then "(none listed)" else $lines | cut(2500) end)) } },
                    { type: "section", text: { type: "mrkdwn", text: ("*Restart:* " + (if $restart == "" then "Fix the cause, then post a standalone /unblock line on the issue named in the failure-stop comment." else $restart end)) } },
                    { type: "section", text: { type: "mrkdwn", text: (if $settings_url != "" then "<" + $settings_url + "|Change FAILED_SESSIONS_STOP_THRESHOLD or toggle DISPATCHER_ENABLED in GitHub Settings>" else "Change FAILED_SESSIONS_STOP_THRESHOLD or toggle DISPATCHER_ENABLED in GitHub Settings" end) } }
                  ] }'
            ;;

        usage_limit_reached)
            local sessions_today limit settings_url
            sessions_today=$(echo "$ctx" | jq -r '.sessions_today // "(unknown)"')
            limit=$(echo "$ctx" | jq -r '.limit // "(unknown)"')
            settings_url=$(echo "$ctx" | jq -r '.settings_url // ""')
            jq -n --arg sessions_today "$sessions_today" --arg limit "$limit" --arg settings_url "$settings_url" '{ blocks: [ { type: "section", text: { type: "mrkdwn", text: ":no_entry: *Daily session limit reached -- Dispatcher Paused*" } }, { type: "section", text: { type: "mrkdwn", text: ("The dispatcher has reached your daily session limit and starts no new work until 00:00 UTC.\n*Sessions today:* " + $sessions_today + " of " + $limit) } }, { type: "section", text: { type: "mrkdwn", text: (if $settings_url != "" then "<" + $settings_url + "|Change the limit or toggle DISPATCHER_ENABLED in GitHub Settings>" else "Change the limit or toggle DISPATCHER_ENABLED in GitHub Settings" end) } } ] }'
            ;;

        dispatch_trigger_stopped)
            printf '%s' "$ctx" | jq -n 'input as $c |
                def cut($n): if length > $n then .[0:($n - 1)] + "…" else . end;
                def str: if type == "string" then . else "" end;
                def clean: str | sub("^\\s+"; "") | sub("\\s+$"; "");
                def or_unknown: if . == "" then "(unknown)" else cut(500) end;
                ($c.age | clean) as $age
                | ($c.last_created_at | clean) as $at
                | ($c.check_command | clean) as $cmd
                | ($c.next_step | clean) as $next
                | ($c.docs_url | clean) as $url
                | {blocks: [
                    {type: "section", text: {type: "mrkdwn", text: ":rotating_light: *Dispatcher trigger stopped*"}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        "*Age of the newest dispatched run:* " + ($age | or_unknown)
                        + "\n*Created:* " + ($at | or_unknown))}},
                    {type: "section", text: {type: "mrkdwn", text: (
                        if $next != "" then "*Next step:* " + $next
                        else "*Manual check:* `" + ($cmd | or_unknown) + "`" end)}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Fix:* " + (if $url != "" then "<" + $url + "|Setup and token rotation>" else "see the trigger section of docs/DISPATCHER-CONFIG.md" end))}}
                  ]}'
            ;;

        merge_hold_reminder)
            echo "$ctx" | jq -c '
                ((.next_step // "") | if type == "string" then . else "" end | gsub("^\\s+|\\s+$"; "")) as $step
                | (.issue // "?" | tostring) as $no | (.issue_title // "(unknown)" | tostring) as $title | (.issue_url // "" | tostring) as $url
                | ((.prs // []) | if type == "array" then . else [] end) as $prs | {blocks: [
                    {type: "section", text: {type: "mrkdwn", text: ":octagonal_sign: *Merge hold still on*: ready PRs wait behind it"}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Issue:* " + (if $url != "" then "<" + $url + "|#" + $no + " " + $title + ">" else "#" + $no + " " + $title end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Hold set:* " + (.since // "(unknown)" | tostring) + " (" + (.hours // "?" | tostring) + " hours ago)")}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Held PRs:* " + (if $prs == [] then "(none)" else ($prs | map("#" + tostring) | join(", ")) end))}},
                    {type: "section", text: {type: "mrkdwn", text: ("*Next step:* " + (if $step == "" then "(unknown)" else $step end))}}
                  ]}'
            ;;

        *)
            echo "__UNKNOWN_EVENT__"
            ;;
    esac
}

# ─── Validate event type before building payload ──────────────────────────────

KNOWN_EVENTS="decision_blocker po_blocker evidence_unwritable feature_closure_confirmation epic_closure_approval catch_all_wait placement_list catch_all_overdue placement_list_missed merge_hold_reminder red_flow_health dispatcher_error usage_limit_reached failure_stop dispatch_trigger_stopped"
if ! echo "$KNOWN_EVENTS" | grep -qw "$EVENT_TYPE"; then
    echo "Warning: Unrecognised event type '${EVENT_TYPE}'. No message sent." >&2
    exit 0
fi

# ─── Send ─────────────────────────────────────────────────────────────────────

PAYLOAD=$(build_payload "$EVENT_TYPE" "$CONTEXT_JSON")

curl -sf \
    -H "Content-Type: application/json" \
    -X POST \
    --data "$PAYLOAD" \
    "$SLACK_WEBHOOK_URL"
