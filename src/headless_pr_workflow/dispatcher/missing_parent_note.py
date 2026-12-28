"""The comment on a story, task or bug that has no ``Parent epic:`` or ``Feature group:`` line (issue #699, Feature #856, F4)."""

# ``hpw dispatcher missing-parent-note`` reads one issue's current state, labels and body from
# GitHub (never the event payload) and, when the issue is open, is a Story, Task or Bug (the one rule of
# ``admission.issue_type``, from the labels and, with no ``type:`` label, the native type) and the
# facts reader's parsing (``facts.missing_placement_lines``) finds a placement line missing,
# posts one comment through the verified write of Block 1. The comment ends with the marker
# ``action=missing-parent-note``. An issue gets at most one comment of the two notes: nothing is
# written when a comment of the dispatcher's own account carries this marker or the marker of the
# ``no-feature`` note, and that note is not written when this marker is held. Comments that
# cannot be read write nothing (unreadable, never absent). It edits no body, label or board
# status, writes no Slack event and starts no session.

from __future__ import annotations

from typing import Any

from . import admission, no_feature_note
from .facts import STORY_TYPES, missing_placement_lines
from .gateway import Gateway, GatewayError
from .marker import DEFAULT_AUTHOR, list_markers
from .write import Result, Settings, write_comment

BLOCK = "missing-parent-note"
ACTION = no_feature_note.PARENT_NOTE_ACTION
MARKER = no_feature_note.PARENT_MARKER
HELD_MARKERS = (MARKER, no_feature_note.MARKER)

_FIXES = {
    "Parent epic:": "add `Parent epic: #<n>` naming the issue's open Epic",
    "Feature group:": "add `Feature group: #<n>` naming a Feature of that Epic",
}

HEADING = "## Not scheduled: missing placement"


def note_text(missing: list[str]) -> str:
    names = " and ".join(f"`{line}`" for line in missing)
    noun = "line" if len(missing) == 1 else "lines"
    fixes = "; ".join(_FIXES[line] for line in missing)
    body = (
        f"{HEADING}\n\n"
        f"This issue has no {names} {noun} in its body, so the scheduler skips it until {'it is' if len(missing) == 1 else 'they are'} there.\n\n"
        f"To fix it, {fixes}. For a finding outside every Epic's scope, file it with `hpw catch-all-issue create`, "
        "which writes both lines with `Found under:` and `Origin:`.\n\n"
        "This comment changed nothing on the issue and is written once per issue."
    )
    return f"{body}\n\n{MARKER}"


def note_one(gateway: Gateway, number: int, *, dry_run: bool, settings: Settings) -> dict[str, Any]:
    """``{"issue", "result", "missing"[, "reason", "error"]}``; ``result`` is written, already, skipped, dry-run, failed or unreadable."""

    try:
        state = gateway.issue_state(number)
        labels = gateway.issue_labels(number)
        body = gateway.issue_body(number)
        native = "" if any(label.startswith("type:") for label in labels) else gateway.issue_native_type(number)
    except GatewayError as exc:
        return {"issue": number, "result": "unreadable", "missing": [], "error": str(exc)}
    if state != "open":
        return {"issue": number, "result": "skipped", "missing": [], "reason": "closed"}
    if admission.issue_type(labels, native) not in STORY_TYPES:
        return {"issue": number, "result": "skipped", "missing": [], "reason": "not-a-story-type"}
    missing = missing_placement_lines(body)
    if not missing:
        return {"issue": number, "result": "skipped", "missing": [], "reason": "lines-present"}
    reads = [list_markers(gateway, number, marker=m, author=DEFAULT_AUTHOR) for m in HELD_MARKERS]
    unreadable = next((r for r in reads if r.result != "read"), None)
    if unreadable is not None:
        return {"issue": number, "result": "unreadable", "missing": missing, "error": unreadable.error or "comments unreadable"}
    if any(r.fields.get("comments") for r in reads):
        return {"issue": number, "result": "already", "missing": missing}
    outcome = write_comment(gateway, number, note_text(missing), dry_run=dry_run, settings=settings)
    if outcome.result in ("written", "already"):
        return {"issue": number, "result": "written" if outcome.result == "written" else "already", "missing": missing}
    if outcome.result == "dry-run":
        return {"issue": number, "result": "dry-run", "missing": missing}
    return {"issue": number, "result": "failed", "missing": missing, "error": outcome.error or "write failed"}


def run(gateway: Gateway, number: int, *, dry_run: bool = False, settings: Settings | None = None) -> Result:
    """Check one issue; the Result holds ``story``. Exit 0 nothing due or written, 1 the write failed, 3 unreadable."""

    settings = settings or Settings.from_env()
    story = note_one(gateway, number, dry_run=dry_run, settings=settings)
    word = story["result"]
    word = "written" if word in ("skipped", "already") else word
    return Result("write", word, fields={"story": story}, block=BLOCK)


def human_line(story: dict[str, Any]) -> str:
    result = story["result"]
    if result in ("failed", "unreadable"):
        return f"[MISSING-PARENT NOTE] #{story['issue']}: {result}: {story.get('error')}"
    return f"[MISSING-PARENT NOTE] #{story['issue']}: {result}"
