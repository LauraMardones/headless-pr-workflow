"""The conditional-read store of ``GhGateway`` (issue #801): ETags kept between commands."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway

REPO_ROOT = Path(__file__).resolve().parents[1]

# The fake serves repos/o/r/issues/7/comments pages from FAKE_GH_STATE (json: {"pages": {"1": [...]}, "etag": "v1"}).
FAKE_GH = r'''
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
state = json.load(open(os.environ["FAKE_GH_STATE"]))
url = next((a for a in args if a.startswith("repos/")), "")
if state.get("fail"):
    sys.stderr.write("gh: API rate limit exceeded\n")
    sys.exit(1)
if "-i" not in args:
    print(json.dumps(state["plain"].get(url, [])))
    sys.exit(0)
page = url.rsplit("page=", 1)[1]
etag = state["etag"] + "-" + page + "-" + str(len(state["pages"].get(page, [])))
sent = next((args[i + 1] for i, a in enumerate(args) if a == "-H"), "")
body = state["pages"].get(page, [])
if sent == "If-None-Match: " + etag:
    sys.stdout.write("HTTP/2.0 304 Not Modified\r\nEtag: " + etag + "\r\n\r\n")
    if state.get("zero304"):
        sys.exit(0)
    sys.stderr.write("gh: HTTP 304\n")
    sys.exit(1)
link = 'Link: <x?page=2>; rel="next"\r\n' if state.get("link") and page == "1" else ""
sys.stdout.write("HTTP/2.0 200 OK\r\nEtag: " + etag + "\r\n" + link + "\r\n" + json.dumps(body))
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "gh.py"
    script.write_text(FAKE_GH, encoding="utf-8")
    log = tmp_path / "log"
    log.write_text("")
    state = tmp_path / "state.json"
    store = tmp_path / "store"
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.setenv("FAKE_GH_STATE", str(state))
    monkeypatch.setenv("HPW_API_CALL_LOG", str(tmp_path / "calls"))
    monkeypatch.delenv("HPW_READ_STORE_DIR", raising=False)

    class Fake:
        def __init__(self):
            self.store = store
            self.state = {"etag": "v1", "pages": {"1": [{"id": 1, "body": "a"}]}, "plain": {}}
            self.save()

        def save(self):
            state.write_text(json.dumps(self.state))

        def gateway(self):
            return GhGateway("o/r", gh_command=(sys.executable, str(script)))

        def calls(self):
            return [json.loads(line) for line in log.read_text().splitlines()]

        def sent(self):
            return [next((a for a in c if a.startswith("If-None-Match")), None) for c in self.calls()]

        def call_lines(self):
            return (tmp_path / "calls").read_text().split()

    return Fake()


def test_store_off_runs_the_same_paginated_command_and_writes_no_file(fake, tmp_path, monkeypatch):
    fake.state["plain"] = {"repos/o/r/issues/7/comments?per_page=100": [{"id": 5}]}
    fake.save()
    assert fake.gateway().list_comments(7) == [{"id": 5}]
    assert fake.calls() == [["api", "--paginate", "repos/o/r/issues/7/comments?per_page=100"]]
    assert not fake.store.exists()


def test_second_instance_sends_the_etag_and_a_304_returns_the_same_list(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    first = fake.gateway().list_comments(7)
    second = fake.gateway().list_comments(7)
    assert first == second == [{"id": 1, "body": "a"}]
    assert fake.sent() == [None, "If-None-Match: v1-1-1"]
    assert fake.call_lines() == ["rest", "rest"]


@pytest.mark.parametrize("method", ["list_open_issues", "list_open_prs"])
def test_the_other_covered_reads_use_the_store(fake, monkeypatch, method):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    getattr(fake.gateway(), method)()
    assert getattr(fake.gateway(), method)() == [{"id": 1, "body": "a"}]
    assert fake.sent() == [None, "If-None-Match: v1-1-1"]


def test_a_200_with_a_new_etag_replaces_the_entry(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    fake.state.update(etag="v2", pages={"1": [{"id": 2, "body": "b"}]})
    fake.save()
    assert fake.gateway().list_comments(7) == [{"id": 2, "body": "b"}]
    assert fake.gateway().list_comments(7) == [{"id": 2, "body": "b"}]
    assert fake.sent() == [None, "If-None-Match: v1-1-1", "If-None-Match: v2-1-1"]


def test_a_full_unchanged_page_still_reads_the_next_page(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    full = [{"id": n} for n in range(100)]
    fake.state["pages"] = {"1": full, "2": []}
    fake.save()
    assert len(fake.gateway().list_comments(7)) == 100
    fake.state["pages"]["2"] = [{"id": 100, "body": "new"}]
    fake.save()
    result = fake.gateway().list_comments(7)
    assert len(result) == 101 and result[-1]["id"] == 100
    pages = [c[-1].rsplit("page=", 1)[1] for c in fake.calls()]
    assert pages == ["1", "2", "1", "2"]
    assert fake.sent()[2] == "If-None-Match: v1-1-100"


def _entry_files(fake):
    return sorted(fake.store.glob("*.json"))


@pytest.mark.parametrize("damage", ["garbage", "other-url", "empty-etag", "unreadable"])
def test_a_bad_entry_is_not_used_and_is_replaced(fake, monkeypatch, damage):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    (path,) = _entry_files(fake)
    entry = json.loads(path.read_text())
    if damage == "garbage":
        path.write_text("{not json")
    elif damage == "other-url":
        path.write_text(json.dumps({**entry, "url": "repos/o/r/other"}))
    elif damage == "empty-etag":
        path.write_text(json.dumps({**entry, "etag": ""}))
    else:
        path.unlink()
        path.mkdir()  # a directory cannot be read as a file
    if damage == "unreadable":
        assert fake.gateway().list_comments(7) == [{"id": 1, "body": "a"}]
        assert fake.sent()[-1] is None
        return
    assert fake.gateway().list_comments(7) == [{"id": 1, "body": "a"}]
    assert fake.sent()[-1] is None
    assert json.loads(path.read_text())["url"] == entry["url"]


def test_a_store_that_cannot_be_written_does_not_fail_the_read(fake, tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(blocker / "store"))
    assert fake.gateway().list_comments(7) == [{"id": 1, "body": "a"}]


def test_a_failed_read_raises_the_same_error_and_changes_no_entry(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    (path,) = _entry_files(fake)
    before = path.read_text()
    fake.state["fail"] = True
    fake.save()
    with pytest.raises(GatewayError) as stored:
        fake.gateway().list_comments(7)
    monkeypatch.delenv("HPW_READ_STORE_DIR")
    with pytest.raises(GatewayError) as plain:
        fake.gateway().list_comments(7)
    assert (stored.value.step, str(stored.value)) == (plain.value.step, str(plain.value))
    assert path.read_text() == before


def test_a_304_that_only_exits_zero_is_not_a_cached_answer(fake, monkeypatch):
    # gh exits 1 on a 304; an exit 0 answer without a 200 status is an unreadable list, never the stored body.
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    fake.state["zero304"] = True
    fake.save()
    with pytest.raises(GatewayError):
        fake.gateway().list_comments(7)


def test_entries_unused_for_seven_days_are_removed_on_write(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    fake.gateway().list_comments(8)
    old, used = _entry_files(fake)
    stamp = time.time() - 8 * 24 * 3600
    os.utime(old, (stamp, stamp))
    os.utime(used, (stamp, stamp))
    fake.state["etag"] = "v2"  # comments of #9 are a new entry; #7 is read again (200, replaced, kept)
    fake.save()
    fake.gateway().list_comments(9)
    kept = {p.name for p in _entry_files(fake)}
    assert len(kept) == 1  # both stale entries removed, only the one just written stays
    assert old.name not in kept and used.name not in kept


def test_an_entry_used_by_a_304_survives_the_removal(fake, monkeypatch):
    monkeypatch.setenv("HPW_READ_STORE_DIR", str(fake.store))
    fake.gateway().list_comments(7)
    (path,) = _entry_files(fake)
    stamp = time.time() - 8 * 24 * 3600
    os.utime(path, (stamp, stamp))
    fake.gateway().list_comments(7)  # a 304 refreshes the time
    fake.gateway().list_comments(8)  # a write prunes
    assert path.exists()


def _job_block(text, job):
    match = re.search(rf"^  {re.escape(job)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)", text, re.S | re.M)
    assert match, job
    return match.group(1)


def test_the_dispatch_job_sets_the_store_and_the_board_status_job_does_not():
    text = (REPO_ROOT / ".github/workflows/dispatcher.yml").read_text(encoding="utf-8")
    assert re.search(r"^      HPW_READ_STORE_DIR: .*/\.dispatcher-state/", _job_block(text, "dispatch"), re.M)
    assert "HPW_READ_STORE_DIR" not in _job_block(text, "board-status")


def test_facts_read_prints_the_same_with_the_store_off_empty_and_filled(fake, monkeypatch, capsys):
    fake.state["plain"] = {}
    fake.save()
    outputs = []
    for store in (None, fake.store, fake.store):
        if store:
            monkeypatch.setenv("HPW_READ_STORE_DIR", str(store))
        gateway = fake.gateway()
        code = cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gateway)
        outputs.append((code, capsys.readouterr().out))
    assert outputs[0] == outputs[1] == outputs[2]


# ── one writer at a time (issue #1220) ──────────────────────────────────────

posix_only = pytest.mark.skipif(os.name == "nt", reason="fcntl.flock is POSIX only; the dispatcher runs on Linux runners")
URL = "repos/o/r/issues/7/comments?per_page=100&page=1"
WRITE_ENTRY = r"""
import sys
from headless_pr_workflow.dispatcher import state
print(state.write_store_entry(sys.argv[1], sys.argv[2], sys.argv[3], False, [{"id": int(sys.argv[4])}]))
"""


@posix_only
def test_two_writers_of_one_entry_at_once_leave_a_valid_entry_and_no_temp_file(tmp_path):
    from headless_pr_workflow.dispatcher import state

    store = tmp_path / "store"
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    # The test holds the store lock, so both writers wait and then write one after the other.
    with state.file_lock(store / ".lock", 0) as taken:
        assert taken
        writers = [subprocess.Popen([sys.executable, "-c", WRITE_ENTRY, str(store), URL, f"v{i}", str(i)], env=env,
                                    stdout=subprocess.PIPE, text=True) for i in (1, 2)]  # fmt: skip
    assert [writer.communicate(timeout=60)[0] for writer in writers] == ["True\n", "True\n"]
    entry = state.read_store_entry(store, URL)
    assert entry is not None and (entry["etag"], entry["body"]) in (("v1", [{"id": 1}]), ("v2", [{"id": 2}]))
    assert not list(store.glob("*.tmp")) and sorted(p.name for p in store.iterdir() if p.suffix != ".json") == [".lock"]


def test_each_entry_write_uses_its_own_temp_name(tmp_path, monkeypatch):
    from headless_pr_workflow.dispatcher import state

    temps = []
    real_replace = os.replace
    monkeypatch.setattr(state.os, "replace", lambda src, dst: (temps.append(Path(src).name), real_replace(src, dst)))
    assert state.write_store_entry(tmp_path, URL, "v1", False, [])
    assert state.write_store_entry(tmp_path, URL, "v2", False, [])
    assert len(set(temps)) == 2 and all(f".{os.getpid()}." in name and name.endswith(".tmp") for name in temps)
    assert not list(tmp_path.glob("*.tmp"))


@posix_only
def test_a_writer_that_cannot_take_the_store_lock_in_5_seconds_writes_nothing(tmp_path):
    from headless_pr_workflow.dispatcher import state

    assert state.READ_STORE_LOCK_WAIT_SECONDS == 5
    with state.file_lock(tmp_path / ".lock", 0) as taken:
        assert taken
        started = time.monotonic()
        assert state.write_store_entry(tmp_path, URL, "v1", False, []) is False
        assert time.monotonic() - started >= 4.9
    assert state.read_store_entry(tmp_path, URL) is None and not list(tmp_path.glob("*.tmp"))


def test_the_prune_ignores_the_lock_file(tmp_path):
    from headless_pr_workflow.dispatcher import state

    lock = tmp_path / ".lock"
    lock.write_text("")
    os.utime(lock, (0, 0))
    state.prune_read_store(tmp_path)
    assert lock.exists()
