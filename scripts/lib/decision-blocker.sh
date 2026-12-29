#!/usr/bin/env bash
# Turns a decision Blocked Declaration comment into the decision_blocker Slack context.
#
# Parses a "## Blocked Declaration" comment body of Type: decision into the
# context JSON of the decision_blocker Slack event (issue #296).
#
# decision_blocker_context <body> <story_title> <issue_url>
#   Prints {story_title, issue_url, blocker_type, unblocked_when, question,
#   options, recommendation, next_steps, feature, epic, found_under,
#   effect_on_epic} (issue #1112; the last four are the fact lines of
#   docs/PROJECT-STATUS.md → Declaration format, empty when absent). A field runs from its label at the start of a
#   line to the next known declaration label, so Options keeps its lines and a
#   label name inside option text does not end the field. "Next step" also
#   matches the per-option "Next step <letter>:" lines of Type: decision
#   (docs/PROJECT-STATUS.md → Declaration format, issue #605), so Options
#   ends before the first next step. next_steps keeps those lines whole (label
#   included), one per line in option order, or the single "Next step:" line
#   (issue #608). A field the declaration lacks is an empty string. The body is only ever passed to jq as
#   data (--arg), never interpolated into a shell string or jq program.

decision_blocker_context() {
    local body="$1" title="$2" url="$3"
    jq -nc --arg body "$body" --arg st "$title" --arg iu "$url" '
        ["Type","Checked","Question","Options","Recommendation","Declared by",
         "Blocks","Unblocked when","Owner","State of in-progress work",
         "Resume instruction","Next step","Feature","Epic","Found under",
         "Effect on Epic"] as $labels
        | ($body | gsub("\r"; "") | split("\n")) as $lines
        | reduce $lines[] as $line ({cur: null, f: {}};
            ([$labels[] | . as $x | select($line | startswith($x + ":"))] | first) as $l0
            | (if $l0 == null and ($line | test("^Next step [a-z]:")) then "Next step" else $l0 end) as $l
            | if $l == "Next step" then
                .cur = $l | .f[$l] = (if (.f[$l] // "") == "" then $line else .f[$l] + "\n" + $line end)
              elif $l != null then
                .cur = $l | .f[$l] = ($line | sub("^[^:]*:[ \t]*"; ""))
              elif .cur != null then
                .f[.cur] += "\n" + $line
              else . end)
        | .f as $f
        | def field($k): ($f[$k] // "") | sub("^\\s+"; "") | sub("\\s+$"; "");
          {story_title: $st, issue_url: $iu, blocker_type: "decision",
           unblocked_when: (field("Unblocked when")
               | if . == "" then "condition to be determined by PO" else . end),
           question: field("Question"),
           options: field("Options"),
           recommendation: field("Recommendation"),
           next_steps: field("Next step"),
           feature: field("Feature"),
           epic: field("Epic"),
           found_under: field("Found under"),
           effect_on_epic: field("Effect on Epic")}'
}
