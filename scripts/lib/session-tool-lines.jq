# One "[turn <n>/<max>] <tool>: <input>" line per tool_use block of a stream-json session (#717).
# Run as: jq -nrR --unbuffered --arg tok <token> --arg max <limit> -f session-tool-lines.jq
# <n> counts the distinct assistant message ids so far (the [SESSION] line's num_turns);
# the input is the Bash command or the input as JSON, token masked, line breaks flattened, cut to 200.
foreach (inputs | (fromjson? // empty) | select(type == "object")) as $e
  ({ids: {}, n: 0, e: null};
   if $e.type == "assistant"
   then (($e.message.id // "") as $id | if .ids[$id] then . else .ids[$id] = true | .n += 1 end) | .e = $e
   else .e = null end;
   select(.e != null) | .n as $n | .e.message.content[]?
   | select(type == "object" and .type == "tool_use")
   | (if (.input | type) == "object" and (.input.command | type) == "string"
      then .input.command else (.input | tojson) end) as $in
   | "[turn \($n)/\($max)] \(.name // "unknown"): \($in | split($tok) | join("[redacted]") | gsub("[\r\n]+"; " ") | .[0:200])")
