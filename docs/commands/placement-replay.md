# placement-replay

`scripts/placement-replay` counts the interruptions of the weekly placement delivery (Feature #1162, F18.8; issue #1174). It is read-only: it writes nothing to GitHub, the board or the repository and queues no event. The delivery rules come from `src/headless_pr_workflow/dispatcher/placement.py` (`iso_week`, `week_due_at`, `is_due`); the script imports them and copies none.

## Modes

Exactly one of the two is given.

- `--replay <fixture>`: reads the fixture, with no network access, and prints the 15 source links in order, the delivery timeline (each sort, list, immediate request and combined reminder in time order) and the interruption count. The target is at most seven. A routine case sorted before Monday 06:00 UTC of its ISO week joins that week's list; one sorted at or after it joins the next week's list; an urgent case is one immediate request and joins no list; a week with no waiting row sends nothing. Each list, immediate request and combined reminder counts once, however many rows it carries.
- `--since <YYYY-MM-DD>` (with `--repo <owner/repo>`, default `LauraMardones/headless-pr-workflow`): reads GitHub for the period from that UTC date to now and prints the interruptions by kind (`list`, `immediate`, `escalation`, `reminder`) with their total, and the findings sorted (issues under #538 with a `### Catch-all sort` entry or a sort decision blocker in the period). The reminder prints `not delivered` until #1163 defines its marker. Kinds that #1171–#1173 deliver show 0 until their comments exist.

`--json` prints the same facts as one JSON object: `mode`, `interruptions` (by kind and `total`), `timeline`, `findings_sorted` (report), `scope_without_spec_pr` and `result`.

## Fixture schema

`tests/fixtures/placement_replay/stops-2026-12-24.json` is an object with a `cases` list of exactly 15 objects. Each case has these fields, all required (a value may be `null` where noted):

- `issue`: the issue link.
- `blocker_at`: the blocker's timestamp (ISO, UTC).
- `spec_versions`: the commit SHAs of the specs in force at that time, by Epic number.
- `urgency`: `routine`, or one of `security`, `data-loss`, `outage`, `work-in-progress`; `urgency_reason` says why, from the facts at that time only.
- `answered_at`: when the PO answered, or `null`.
- `scope_change`: whether the answer's chosen option is a scope change (its `Next step` names `/spec`).
- `refinement_passed_at`, `spec_pr_merged_at`: when a refinement passed and when the spec PR merged, each `null` when it did not happen. An optional `pr_closed_at` is the time a PR closed the issue.

## Combined reminder stand-in

F19 (#1163) is not delivered, so the replay counts a reminder by a stand-in: a delivered row still unanswered more than 120 hours (5 days, spec E16) after the first list that named it is due for a reminder, and all rows due on the same UTC day give one combined reminder. The output names the stand-in. Replace it with F19's rule when #1163 delivers and re-run before E14 closes.

## Scope without a spec PR

An answer whose chosen option is a scope change counts when the issue is refined (or a PR closes it) before the PO merges the spec PR the answer waits for, or when no such spec PR exists. The replay reads the times from the fixture; the report reads the existing dispatcher facts (`refinement.waits_for_spec`). Zero cases prints `scope entered without a PO-merged spec PR: 0`.

## Exit codes

- `0`: targets met (a replay count of at most seven, and no scope case).
- `1`: a target missed; the output names which (for a replay over seven, the count).
- `2`: the fixture or GitHub cannot be read, the fixture lacks a required field or does not hold exactly 15 cases; the reason is printed and no count.
