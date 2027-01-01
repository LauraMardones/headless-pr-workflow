"""The gateway's board read and the start-of-run board check (issue #779).

``hpw dispatcher board check`` replaced ``fetch_board_data`` in ``scripts/dispatcher-invoke.sh``. These
tests hold the guarantees of the two Bash tests it removed (every page is read, a board larger than the
argument-size limit is read) and the start check's outcomes: a board, no board, an unreadable board.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import board, cli
from headless_pr_workflow.dispatcher.gateway import BOARD_ITEMS_MAX_PAGES, GatewayError, GhGateway


def page(nodes, *, next_cursor=None, body_size=0):
    for node in nodes:
        node["content"]["body"] = "x" * body_size
    return {"data": {"repository": {"projectsV2": {"nodes": [{
        "id": "P", "fields": {"nodes": [{"id": "F", "name": "Status", "options": [{"id": "o1", "name": "Done"}]}]},
        "items": {"pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}, "nodes": nodes}}]}}}}  # fmt: skip


def item(number):
    return {"id": f"i{number}", "content": {"__typename": "Issue", "number": number, "state": "OPEN",
                                            "repository": {"nameWithOwner": "o/r"}, "labels": {"nodes": []}},
            "fieldValueByName": {"name": "Done"}}  # fmt: skip


class Recorded(GhGateway):
    def __init__(self, payloads):
        super().__init__("o/r")
        self.payloads, self.sent = list(payloads), []

    def _json(self, step, arguments, *, board=False):
        self.sent.append(arguments)
        payload = self.payloads.pop(0)
        if isinstance(payload, GatewayError):
            raise payload
        return payload


def test_every_page_is_read_and_the_second_request_carries_the_first_cursor():
    gateway = Recorded([page([item(100)], next_cursor="cursor1"), page([item(240)])])
    cards = gateway.list_board_items().cards
    assert [c.number for c in cards] == [100, 240]
    assert len(gateway.sent) == 2  # pagination stops once hasNextPage is false
    assert not any(a.startswith("cursor=") for a in gateway.sent[0]) and "cursor=cursor1" in gateway.sent[1]


def test_the_check_reads_every_page_and_counts_the_items():
    result = board.check(Recorded([page([item(1)], next_cursor="c"), page([item(2)])]), "o/r")
    assert (result.result, result.exit_code, result.fields["items"]) == ("read", 0, 2)


def test_a_board_past_the_page_cap_passes_the_check_with_a_warning(capsys):
    pages = [page([item(n)], next_cursor=f"c{n}") for n in range(BOARD_ITEMS_MAX_PAGES + 1)]
    gateway = Recorded(pages)
    result = board.check(gateway, "o/r")
    assert (result.result, result.exit_code, result.fields["capped"]) == ("read", 0, True)
    assert len(gateway.sent) == BOARD_ITEMS_MAX_PAGES
    assert f"more than {BOARD_ITEMS_MAX_PAGES} pages" in capsys.readouterr().err


def test_a_repository_without_a_board_is_missing_and_exits_1():
    empty = {"data": {"repository": {"projectsV2": {"nodes": []}}}}
    result = board.check(Recorded([empty]), "o/r")
    assert (result.result, result.exit_code) == ("missing", 1)
    assert "No GitHub Projects (v2) board found on o/r" in result.error


@pytest.mark.parametrize("payload", [
    {"errors": [{"message": "no scope"}]},
    GatewayError("read board items", "gh exited with code 1"),
    {"data": {"repository": {"projectsV2": {"nodes": [{"id": "P", "fields": {"nodes": []}, "items": {}}]}}}},
])
def test_an_unreadable_board_exits_3(payload):
    result = board.check(Recorded([payload]), "o/r")
    assert (result.result, result.exit_code) == ("unreadable", 3)


def test_the_cli_exit_code_is_the_check_result(capsys):
    empty = {"data": {"repository": {"projectsV2": {"nodes": []}}}}
    assert cli._main(["board", "check", "--repo", "o/r"], gateway_factory=lambda repo: Recorded([empty])) == 1
    assert json.loads(capsys.readouterr().out)["result"] == "missing"
    assert cli._main(["board", "check", "--repo", "o/r"], gateway_factory=lambda repo: Recorded([page([item(1)])])) == 0
    assert json.loads(capsys.readouterr().out)["result"] == "read"


def test_a_board_larger_than_the_argument_size_limit_is_read(tmp_path: Path):
    """The pages come from `gh` on stdout, never through an argument list: two 3 MB pages are read."""
    pages = [page([item(1)], next_cursor="cursor1", body_size=3_000_000), page([item(2)], body_size=3_000_000)]
    for n, payload in enumerate(pages):
        (tmp_path / f"p{n}.json").write_text(json.dumps(payload), encoding="utf-8")
    fake = tmp_path / "fake_gh.py"
    fake.write_text(
        "import sys, pathlib\n"
        "args = ' '.join(sys.argv[1:])\n"
        f"print(pathlib.Path({str(tmp_path)!r}, 'p1.json' if 'cursor=cursor1' in args else 'p0.json').read_text())\n",
        encoding="utf-8")
    gateway = GhGateway("o/r", gh_command=(sys.executable, str(fake)))
    assert [c.number for c in gateway.list_board_items().cards] == [1, 2]
    assert board.check(gateway, "o/r").exit_code == 0
