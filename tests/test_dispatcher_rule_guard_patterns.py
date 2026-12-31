"""The duplicate-rule guard finds copies by what the code does (issue #1123): AC 1 to AC 5."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import rule_guard
from headless_pr_workflow.dispatcher.rules import RULES, CopyException, Rule

ROOT = Path(__file__).resolve().parents[1]
BY_NAME = {rule.name: rule for rule in RULES}
PATTERN_RULES = ("linked_pr_lookup", "po_unblock", "open_blocker", "decision_documents")

# AC 1: the copies as they read on `main` at 6a8e788, each inside the function it stood in.
COPIES_AT_6A8E788 = [
    ("linked_pr_lookup", "scripts/dispatcher-cleanup.sh",  # line 49
     'step_one() {\n'
     '    PR=$(gh api "repos/$REPO/pulls?state=closed" | jq -r --argjson n "$ISSUE" \'\n'
     '            map(select(.merged_at != null and\n'
     '                ((.body // "") | ascii_downcase | test("(closes|fixes|resolves)[[:space:]]+#\\($n)\\\\b"))))\n'
     '            | first | .number // empty\')\n'
     '}\n'),
    ("linked_pr_lookup", "src/headless_pr_workflow/dispatcher/merge_step.py",  # line 256
     'def _merged_by_po(pr, issue, po_login):\n'
     '    body = str(pr.get("body") or "").lower()\n'
     '    if pr.get("merged_at") is None or re.search(rf"(closes|fixes|resolves)\\s+#{issue}\\b", body) is None:\n'
     '        return False, ""\n'),
    ("po_unblock", "scripts/dispatcher-notify-retry.sh",  # line 258
     'scan_job_blockers() {\n'
     '    declaration=$(jq -c \'\n'
     '              elif any(.[]; .user.login == $po and .created_at > $d.created_at\n'
     '                            and (lines | any(test("^\\\\s*/unblock\\\\s*$")))) then empty\n'
     '    \' <<< "$comments")\n'
     '}\n'),
    ("po_unblock", "scripts/dispatcher-notify-retry.sh",  # line 351
     'resolved() {\n'
     '    [[ "$(jq -r --arg login "$DECISION_BLOCKER_PO_LOGIN" --arg since "$since" \\\n'
     '        \'[.[] | select((.user.login // "") == $login and .created_at > $since\n'
     '              and ((.body // "") | split("\\n") | any(test("^\\\\s*/unblock\\\\s*$"))))] | length > 0\' \\\n'
     '        <<< "$comments" 2>/dev/null)" == true ]]\n'
     '}\n'),
    ("open_blocker", "scripts/dispatcher-notify-retry.sh",  # lines 253 and 261
     'scan_job_blockers() {\n'
     '    declaration=$(jq -c \'\n'
     '                and (lines | any(. == "## Blocked Declaration"))\n'
     '                    type: (if ($d | lines | any(. == "Type: resource")) then "resource" else "external" end),\n'
     '    \' <<< "$comments")\n'
     '}\n'),
    ("po_unblock", "src/headless_pr_workflow/dispatcher/notify.py",  # removed by #1119
     '_UNBLOCK_LINE = re.compile(r"^\\s*/unblock\\s*$")\n'),
    ("po_unblock", "src/headless_pr_workflow/dispatcher/notify.py",
     'def _po_unblock_after(comments, po_login, since):\n'
     '    times = [str(c.get("created_at") or "") for c in comments\n'
     '             if str((c.get("user") or {}).get("login") or "") == po_login and str(c.get("created_at") or "") > since\n'
     '             and any(_UNBLOCK_LINE.match(line) for line in _body(c).split("\\n"))]  # fmt: skip\n'
     '    return max(times, default="")\n'),
    ("open_blocker", "src/headless_pr_workflow/dispatcher/notify.py",  # removed by #1122
     'def _is_decision_declaration(comment):\n'
     '    body = _body(comment)\n'
     '    return "## Blocked Declaration" in body and "Type: decision" in body\n'),
    ("po_unblock", "src/headless_pr_workflow/dispatcher/failure_stop.py",
     'def _first_unblock(comments, po_login, since):\n'
     '    for c in comments:\n'
     '        at = _time(c.get("created_at") or "")\n'
     '        if (_author(c) == po_login and at is not None and at > since\n'
     '                and any(_UNBLOCK_LINE.match(line) for line in str(c.get("body") or "").split("\\n"))):  # fmt: skip\n'
     '            times.append(at)\n'),
    ("po_unblock", "src/headless_pr_workflow/dispatcher/facts.py",
     'class _Facts:\n'
     '    def _unblock_times(self, comments, since):\n'
     '        return [\n'
     '            str(c.get("created_at") or "") for c in comments\n'
     '            if self.po_login and (c.get("user") or {}).get("login") == self.po_login\n'
     '            and any(_UNBLOCK_LINE.match(line) for line in str(c.get("body") or "").split("\\n"))\n'
     '        ]  # fmt: skip\n'),
    ("open_blocker", "src/headless_pr_workflow/dispatcher/facts.py",
     'class _Facts:\n'
     '    def _blocker(self, comments, *kinds):\n'
     '        for comment in reversed(comments):\n'
     '            body = str(comment.get("body") or "")\n'
     '            if self.trusted(comment) and "## Blocked Declaration" in body and any(f"Type: {kind}" in body for kind in kinds):\n'
     '                return comment\n'),
    ("open_blocker", "src/headless_pr_workflow/dispatcher/facts.py",
     '_UNBLOCKED_COMMENT = re.compile(r"^\\s*Unblocked\\b(?!\\s+when\\b)", re.M | re.I)\n'),
    ("po_unblock", "src/headless_pr_workflow/dispatcher/implement_answer.py",
     'def candidate_answer(facts, comments, story):\n'
     '    for comment in comments:\n'
     '        if reply is not None and any(_UNBLOCK_LINE.match(line) for line in _body(comment).split("\\n")):\n'
     '            return comment\n'),
    ("open_blocker", "src/headless_pr_workflow/dispatcher/implement_answer.py",
     'def implement_declaration(facts, comment, story):\n'
     '    from .session_blocker import _DECLARATION, _TYPE_LINE\n'
     '    body = _body(comment)\n'
     '    kind = _TYPE_LINE.search(body)\n'
     '    return bool(facts.trusted(comment) and _DECLARATION.search(body) and kind and kind.group(1).lower() == "decision")\n'),
    ("open_blocker", "src/headless_pr_workflow/codex_review_bookkeeping.py",
     'def open_decision_blocker(comments):\n'
     '    declared = [\n'
     '        c\n'
     '        for c in items\n'
     '        if "## Blocked Declaration" in (c.get("body") or "")\n'
     '        and "Type: decision" in (c.get("body") or "")\n'
     '        and _trusted_declarer(c)\n'
     '    ]\n'),
    ("po_unblock", "src/headless_pr_workflow/codex_review_bookkeeping.py",
     'def open_decision_blocker(comments):\n'
     '    for c in items:\n'
     '        if (\n'
     '            c.get("author") == po_login\n'
     '            and any(_UNBLOCK_LINE.match(line) for line in (c.get("body") or "").split("\\n"))\n'
     '        ):\n'
     '            return None\n'),
    ("open_blocker", "src/headless_pr_workflow/dispatcher/in_flight.py",
     '_TYPE_EXTERNAL = re.compile(r"^[ \\t]*Type:\\s*external\\b", re.M | re.I)\n'),
    ("decision_documents", "scripts/dispatcher-merge.sh",  # line 88, removed by #1125
     'decision_files=$(grep -E \'^(specs/[0-9]+-[^/]+/|docs/decisions/ADR-[^/]*\\.md$|docs/lessons/)\' <<< "$files" || true)\n'),
]

# AC 2: the same copies under another function name, and copies without a name in a jq filter.
RENAMED_AND_UNNAMED = [
    ("linked_pr_lookup", "src/headless_pr_workflow/anywhere.py",
     'def which_pr_finishes(pr, n):\n'
     '    return re.search(rf"(closes|fixes|resolves)\\s+#{n}\\b", str(pr.get("body") or "").lower())\n'),
    ("linked_pr_lookup", "scripts/anywhere.sh",
     'pick() {\n'
     '    gh api pulls | jq --argjson n "$1" \'map(select((.body // "") | test("(?i)\\\\b(?:close[sd]?|fix(?:e[sd])?)\\\\s+#\\($n)\\\\b"))) | first\'\n'
     '}\n'),
    ("linked_pr_lookup", "scripts/anywhere.sh",
     'gh api pulls | jq \'.[] | select(.body | test("closes[[:space:]]+#" + ($n | tostring)))\'\n'),
    ("po_unblock", "src/headless_pr_workflow/anywhere.py",
     'PO_ANSWER = re.compile(r"^\\s*/unblock\\s*$")\n'
     'def the_po_said_go(comments):\n'
     '    return any(PO_ANSWER.match(line) for c in comments for line in c["body"].split("\\n"))\n'),
    ("po_unblock", "src/headless_pr_workflow/anywhere.py",
     'def lifted(comments):\n'
     '    return any(line.strip() == "/unblock" for c in comments for line in c["body"].splitlines())\n'),
    ("po_unblock", "scripts/anywhere.sh",
     'gh api comments | jq \'[.[] | select(.body | split("\\n") | any(test("^[[:space:]]*/unblock[[:space:]]*$")))] | length\'\n'),
    ("open_blocker", "src/headless_pr_workflow/anywhere.py",
     'def still_waiting(c):\n'
     '    return c["body"].startswith("## Blocked Declaration") and "Type: dependency" in c["body"]\n'),
    ("open_blocker", "scripts/anywhere.sh",
     'gh api comments | jq \'map(select(.body | test("^## Blocked Declaration"; "m"))) | last\'\n'),
    ("open_blocker", "scripts/anywhere.sh",
     'gh api comments | jq \'.[] | select(.body | split("\\n") | any(. == "Type: external"))\'\n'),
    ("open_blocker", "src/headless_pr_workflow/anywhere.py",
     'KIND = re.compile(r"^[ \\t]*Type:\\s*(\\w+)", re.M)\n'),
]

# AC 5: text that only mentions `/unblock`, `Closes #5` or a declaration, or writes one.
MENTIONS = [
    ("scripts/mention.sh",
     '# A later standalone /unblock line from the PO lifts it; the rule is "## Blocked Declaration" in body.\n'
     'usage() {\n'
     '    echo "Reply /unblock on the issue, or write Closes #5 in the PR body."\n'
     '    printf \'## Blocked Declaration\\nType: decision\\n\'\n'
     '}\n'
     'fail "no merged PR that closes #$ISSUE was found on GitHub; nothing was changed."\n'
     'body="## Blocked Declaration"$\'\\n\'"Type: external"$\'\\n\'"Next step: /unblock"\n'),
    ("src/headless_pr_workflow/mention.py",
     '"""Reads nothing.\n'
     '\n'
     'A reply ``"## Blocked Declaration" in body`` is the old copy; ``re.compile(r"^\\s*/unblock\\s*$")`` too.\n'
     '"""\n'
     'HELP = "Write Closes #5 in the PR body, then reply /unblock."\n'
     'PO_MERGES = "A PR that changes specs/<n>-<slug>/, docs/decisions/ADR-*.md or docs/lessons/ waits for the PO."\n'
     'def declaration(kind: str) -> str:\n'
     '    # "## Blocked Declaration" in body is how a copy read it.\n'
     '    lines = ["## Blocked Declaration", f"Type: {kind}", "Next step: /unblock"]\n'
     '    print("Closes #5")\n'
     '    return "\\n".join(lines) + "\\n\\nCloses #5\\n"\n'
     'def fail(issue: int) -> None:\n'
     '    raise SystemExit(f"no merged PR closes #{issue}; reply /unblock")\n'),
]


def without_exceptions(*names: str) -> list[Rule]:
    return [dataclasses.replace(BY_NAME[name], copy_exceptions=()) for name in names]


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def copies(root: Path, rule: str, rel: str) -> list[str]:
    return [p for p in rule_guard.find_pattern_copies(root, without_exceptions(rule))
            if p.startswith(f"{rule}: copy by pattern: {rel}:")]


@pytest.mark.parametrize(("rule", "rel", "text"), COPIES_AT_6A8E788,
                         ids=[f"{r}-{p.rsplit('/', 1)[-1]}-{i}" for i, (r, p, _) in enumerate(COPIES_AT_6A8E788)])
def test_ac1_the_guard_fails_on_each_copy_as_it_read_at_6a8e788(tmp_path: Path, rule: str, rel: str, text: str) -> None:
    write(tmp_path, rel, text)
    problems = copies(tmp_path, rule, rel)
    assert problems, f"{rule}: no copy found in {rel}"
    assert all(f"(owner {BY_NAME[rule].owner})" in p for p in problems)


def test_ac1_a_message_names_the_rule_the_file_the_line_the_function_and_the_owner(tmp_path: Path) -> None:
    write(tmp_path, "src/headless_pr_workflow/dispatcher/merge_step.py", COPIES_AT_6A8E788[1][2])
    (problem,) = copies(tmp_path, "linked_pr_lookup", "src/headless_pr_workflow/dispatcher/merge_step.py")
    assert problem.startswith("linked_pr_lookup: copy by pattern: src/headless_pr_workflow/dispatcher/merge_step.py:3 "
                              "in _merged_by_po matches the rule (owner src/headless_pr_workflow/dispatcher/facts.py)")


@pytest.mark.parametrize(("rule", "rel", "text"), RENAMED_AND_UNNAMED,
                         ids=[f"{r}-{i}" for i, (r, _, _) in enumerate(RENAMED_AND_UNNAMED)])
def test_ac2_the_guard_fails_on_a_renamed_copy_and_an_unnamed_jq_copy(tmp_path: Path, rule: str, rel: str, text: str) -> None:
    write(tmp_path, rel, text)
    assert copies(tmp_path, rule, rel), f"{rule}: no copy found in {rel}"


def test_ac2_a_copy_in_a_jq_filter_outside_any_function_names_the_top_level(tmp_path: Path) -> None:
    write(tmp_path, "scripts/anywhere.sh", RENAMED_AND_UNNAMED[5][2])
    (problem,) = copies(tmp_path, "po_unblock", "scripts/anywhere.sh")
    assert "scripts/anywhere.sh:1 in <top>" in problem


def test_ac2_the_owner_may_contain_its_own_pattern(tmp_path: Path) -> None:
    write(tmp_path, BY_NAME["po_unblock"].owner, '_UNBLOCK_LINE = re.compile(r"^\\s*/unblock\\s*$")\n')
    assert rule_guard.find_pattern_copies(tmp_path, without_exceptions("po_unblock")) == []


def test_ac3_the_guard_passes_on_the_repository() -> None:
    assert rule_guard.find_pattern_copies(ROOT) == []


def test_ac3_the_three_rules_list_patterns_and_every_exception_has_a_reason_and_decides_no_525_rule() -> None:
    owners = {rule.owner for rule in RULES}
    for name in PATTERN_RULES:
        assert BY_NAME[name].copy_patterns, name
    for rule in RULES:
        for exception in rule.copy_exceptions:
            assert exception.path and exception.function, exception
            assert len(exception.reason) > 40, exception
            assert exception.path not in owners, f"{exception.path} owns a rule; its match is no exception"
            assert "decides no dispatcher step" in exception.reason or "hpw dispatcher" in exception.reason, exception


def test_ac4_an_exception_that_matches_nothing_fails_the_guard(tmp_path: Path) -> None:
    write(tmp_path, "scripts/pr-context", "def linked_issue(body):\n    return None\n")
    (tmp_path / "src").mkdir()
    rule = dataclasses.replace(BY_NAME["linked_pr_lookup"], copy_exceptions=(
        CopyException("scripts/pr-context", "linked_issue", "the review context of /review; it decides no step"),))
    assert rule_guard.find_pattern_copies(tmp_path, [rule]) == [
        "linked_pr_lookup: stale exception: scripts/pr-context linked_issue no longer matches a copy pattern"]


def test_ac4_an_exception_allows_its_function_only(tmp_path: Path) -> None:
    text = ('#!/usr/bin/env python3\ndef linked_issue(body):\n    return re.search(r"(?i)\\b(?:closes|fixes)\\s+#(\\d+)", body)\n'
            'def other(body):\n    return re.search(r"(?i)\\bcloses\\s+#(\\d+)", body)\n')
    write(tmp_path, "scripts/pr-context", text)
    rule = dataclasses.replace(BY_NAME["linked_pr_lookup"], copy_exceptions=(
        CopyException("scripts/pr-context", "linked_issue", "the review context of /review; it decides no step"),))
    (problem,) = rule_guard.find_pattern_copies(tmp_path, [rule])
    assert "scripts/pr-context:5 in other" in problem


@pytest.mark.parametrize(("rel", "text"), MENTIONS, ids=[rel for rel, _ in MENTIONS])
def test_ac5_a_comment_a_help_text_or_a_message_does_not_fail_the_guard(tmp_path: Path, rel: str, text: str) -> None:
    write(tmp_path, rel, text)
    assert rule_guard.find_pattern_copies(tmp_path, without_exceptions(*PATTERN_RULES)) == []


# Issue #1124 AC 4: the three copies as they read before #1124, under their old names and under others.
SHARED_READ_RULES = ("pytest_check_green", "conflict_round_owed", "trusted_marker_logins")
SHARED_READ_COPIES = [
    ("pytest_check_green", "src/headless_pr_workflow/dispatcher/in_flight.py",
     'def green_completed_at(check_runs):\n'
     '    pytest_runs = [r for r in runs or [] if isinstance(r, Mapping) and r.get("name") == "pytest"]\n'
     '    newest = max(pytest_runs, key=lambda r: str(r.get("started_at") or ""))\n'),
    ("pytest_check_green", "src/headless_pr_workflow/dispatcher/session_blocker.py",
     'def _pytest_pending(check_runs):\n'
     '    return max(pytest_runs, key=lambda r: str(r.get("started_at") or "")).get("status") in PENDING_STATUSES\n'),
    ("pytest_check_green", "src/headless_pr_workflow/dispatcher/notify.py",
     'def latest_check(runs):\n'
     '    return sorted(runs, key=lambda run: run["started_at"])[-1]\n'),
    ("pytest_check_green", "scripts/dispatcher-merge.sh",
     'newest_check() {\n'
     '    jq -c \'.check_runs | map(select(.name == "pytest")) | max_by(.started_at)\' <<< "$1"\n'
     '}\n'),
    ("conflict_round_owed", "scripts/dispatcher-invoke.sh",
     'pr_conflicts_with_main() {\n'
     '    detail=$(gh api "repos/$REPO/pulls/$pr_number" 2>/dev/null) || return 1\n'
     '    jq -e \'(.mergeable == false) or (.mergeable_state == "dirty")\' <<< "$detail" >/dev/null 2>&1\n'
     '}\n'),
    ("conflict_round_owed", "scripts/dispatcher-invoke.sh",
     'pr_mergeability() {\n'
     '    jq -er \'if (.mergeable == false) or (.mergeable_state == "dirty") then "conflicting"\n'
     '            elif .mergeable == null then "unknown"\n'
     '            else "clean" end\' <<< "$detail" 2>/dev/null\n'
     '}\n'),
    ("conflict_round_owed", "src/headless_pr_workflow/dispatcher/merge_step.py",
     'def pr_is_stuck(pr):\n'
     '    return pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty"\n'),
    ("trusted_marker_logins", "scripts/dispatcher-invoke.sh",
     'resolve_dispatcher_login() {\n'
     '    [[ -n "${DISPATCHER_MARKER_LOGINS:-}" ]] || DISPATCHER_MARKER_LOGINS=$(jq -rn --arg d "$DISPATCHER_LOGIN" '
     '--arg b "${CODEX_BOOKKEEPING_LOGIN:-}" \'[$d, "hpw-automation[bot]", $b] | map(select(. != "")) | '
     'unique_by(.) | join(",")\' 2>/dev/null) || return 1\n'
     '}\n'),
    ("trusted_marker_logins", "src/headless_pr_workflow/dispatcher/notify.py",
     'def own_accounts(login, env):\n'
     '    return [login, "hpw-automation[bot]", env.get("CODEX_BOOKKEEPING_LOGIN", "")]\n'),
    ("trusted_marker_logins", "src/headless_pr_workflow/dispatcher/facts.py",
     'from .write import APP_LOGIN\n'
     'def accounts(login):\n'
     '    return {login, APP_LOGIN}\n'),
]


@pytest.mark.parametrize(("rule", "rel", "text"), SHARED_READ_COPIES,
                         ids=[f"{r}-{p.rsplit('/', 1)[-1]}-{i}" for i, (r, p, _) in enumerate(SHARED_READ_COPIES)])
def test_1124_ac4_the_guard_fails_when_a_shared_read_is_copied_back(tmp_path: Path, rule: str, rel: str,
                                                                    text: str) -> None:  # fmt: skip
    write(tmp_path, rel, text)
    problems = copies(tmp_path, rule, rel)
    assert problems, f"{rule}: no copy found in {rel}"
    assert all(f"(owner {BY_NAME[rule].owner})" in p for p in problems)


def test_1124_ac4_the_three_rules_list_patterns_and_their_owners_may_contain_them(tmp_path: Path) -> None:
    for name in SHARED_READ_RULES:
        assert BY_NAME[name].copy_patterns, name
    write(tmp_path, BY_NAME["conflict_round_owed"].owner,
          'def _conflicting(pr):\n    return pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty"\n'
          'def _newest(runs):\n    return sorted(runs, key=lambda r: str(r.get("started_at") or ""))\n')
    write(tmp_path, BY_NAME["trusted_marker_logins"].owner, 'APP_LOGIN = "hpw-automation[bot]"\n')
    assert rule_guard.find_pattern_copies(tmp_path, without_exceptions(*SHARED_READ_RULES)) == []


@pytest.mark.parametrize(("rel", "text"), MENTIONS, ids=[rel for rel, _ in MENTIONS])
def test_1124_ac4_a_comment_a_help_text_or_a_message_does_not_fail_the_shared_read_rules(
        tmp_path: Path, rel: str, text: str) -> None:
    write(tmp_path, rel, text + '# The newest run by max(started_at); `.mergeable == false` or "hpw-automation[bot]".\n')
    assert rule_guard.find_pattern_copies(tmp_path, without_exceptions(*SHARED_READ_RULES)) == []


@pytest.mark.parametrize("line", [
    COPIES_AT_6A8E788[-1][2],
    "documents=$(grep -E '^docs/lessons/' <<< \"$files\")\n",
    "documents=$(grep -E 'docs/decisions/ADR-.*' <<< \"$files\")\n",
    "jq -r '.[] | select(test(\"^specs/[0-9]+-[^/]+/\"))'\n",
])
def test_1125_ac5_the_guard_fails_when_the_merge_script_gets_a_decision_document_pattern_again(tmp_path: Path,
                                                                                              line: str) -> None:
    script = (ROOT / "scripts" / "dispatcher-merge.sh").read_text(encoding="utf-8")
    write(tmp_path, "scripts/dispatcher-merge.sh", script)
    assert copies(tmp_path, "decision_documents", "scripts/dispatcher-merge.sh") == []  # the script today
    write(tmp_path, "scripts/dispatcher-merge.sh", script.replace("if [[ -n \"$decision_files\" ]]; then\n",
                                                                  line + "if [[ -n \"$decision_files\" ]]; then\n"))
    (problem,) = copies(tmp_path, "decision_documents", "scripts/dispatcher-merge.sh")
    assert f"(owner {BY_NAME['decision_documents'].owner})" in problem


def test_1125_refine_check_is_the_one_listed_exception_and_leaves_out_lessons() -> None:
    (exception,) = BY_NAME["decision_documents"].copy_exceptions
    assert (exception.path, exception.function) == ("scripts/refine-check", "DECISION_DOCUMENT")
    assert "docs/lessons/" not in (ROOT / exception.path).read_text(encoding="utf-8").split("DECISION_DOCUMENT = ")[1][:80]
