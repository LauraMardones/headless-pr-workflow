# Issue 543 Codex Proof Record

Verification record of the live proof for Epic #518 (Codex as an unattended executor), Story #543. It follows the `docs/issue-132-implement-verification.md` precedent. Every link below was read from GitHub on 2026-12-16 (the #920 section on 2026-12-21); test claims cite a CI run for an exact SHA, not a local run. The spec is `specs/518-codex-unattended-executor/spec.md` (E1–E4, F3.4–F3.7).

## Proof period

For the PO's OpenAI API usage check (E4, left to `/verify-closure`): from the first worker claim on #627, 2026-12-09T22:05:30Z, to the merge of PR #889, 2026-12-16T07:51:22Z. The first worker claim on #840 is 2026-12-08T21:05:29Z, so the full period is **2026-12-08T21:05Z to 2026-12-16T07:52Z**. The AC 4 story #920 adds claims from 2026-12-20T21:03Z to its merge at 2026-12-21T05:06Z, so the period for the OpenAI usage check extends to **2026-12-21T05:07Z**. The earlier #782 attempts (2026-12-08, replaced as proof stories) are in the period too.

## Proof stories

| Story | PR | Merged | Merge commit |
|---|---|---|---|
| [#627](https://github.com/LauraMardones/headless-pr-workflow/issues/627) | [#889](https://github.com/LauraMardones/headless-pr-workflow/pull/889) | 2026-12-16T07:51:22Z | `56894e4` |
| [#840](https://github.com/LauraMardones/headless-pr-workflow/issues/840) | [#883](https://github.com/LauraMardones/headless-pr-workflow/pull/883) | 2026-12-13T11:29:49Z | `5d5d9d3` |

## Evidence

### #840 (PR #883)

- Refine claim, attempt 1: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7531233193) (2026-12-08). Waits and re-claims: [claude-reserve wait](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7533456165), [claim attempt 2](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7537204829), [claim attempt 3](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7578813398).
- Refinement hand-off, `refine-check` pass: [Session Summary](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7578882513), [`codex-end` `ac8274e`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7578890197).
- Implement claim, attempt 4: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7579529109). Pushes: [`f789fc7`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7579566871), [`a4920e6`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7579635546). Hand-off: [`codex-end` at `a4920e6`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7579845064) and the [implement Session Summary](https://github.com/LauraMardones/headless-pr-workflow/pull/883#issuecomment-7579837443).
- Required `pytest` on `a4920e6ab2a4ac16ae83e52a59b723ba2f98be42`: success, [run](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/48502502001/job/149004162875).
- Claude review on that head: [APPROVED](https://github.com/LauraMardones/headless-pr-workflow/pull/883#pullrequestreview-6276729000) by `hpw-automation`; [review-attempt marker](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7580829947).
- Merge owner marker the worker wrote, for the merged head: [comment](https://github.com/LauraMardones/headless-pr-workflow/pull/883#issuecomment-7671356938). Merge through the unchanged gate: [merge gate comment](https://github.com/LauraMardones/headless-pr-workflow/pull/883#issuecomment-7671380997) (policy pass, checks pass, formal approval, no threads, head `a4920e6`); [cleanup](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7671384071).

### #627 (PR #889)

- Refine claim, attempt 1: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7567328488); it stopped with [`feature-refinement`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7567367814). Wait [`review-queue`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580189653), then [claim attempt 2](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580859882).
- Refinement hand-off, `refine-check` pass: [Session Summary](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580945721), [`codex-end` `189e055`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580951179).
- Implement claim, attempt 3: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7594740217). Pushes: [`715963d`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7594785495), [`f960f4f`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7594820954). Hand-off: [`codex-end` at `f960f4f`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7595117903) and the [implement Session Summary](https://github.com/LauraMardones/headless-pr-workflow/pull/889#issuecomment-7595111821).
- Required `pytest` on `f960f4fca96c4c644165f8c1075fd18007e10b81`: success, [run](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/48606292117/job/149373489452).
- Claude review with a blocker on `f960f4f`: [CHANGES_REQUESTED](https://github.com/LauraMardones/headless-pr-workflow/pull/889#pullrequestreview-6285303203).
- Codex fix round 1 of 3: [claim, attempt 4](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7762876287) resuming branch `codex/issue-627-catch-all-task` on PR #889; [push `c6d379b`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7762918213); [Session Summary](https://github.com/LauraMardones/headless-pr-workflow/pull/889#issuecomment-7763074073); [`codex-end` at `c6d379b`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7763076613). Commit `c6d379b` merges main and makes the invalid-kind test assertions portable.
- Required `pytest` on `c6d379bcd56ac17157ccdbc71a08e491cc2df7d5`: success, [run](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/49745077334/job/153246041211).
- Renewed Claude review of the new head: [APPROVED](https://github.com/LauraMardones/headless-pr-workflow/pull/889#pullrequestreview-6366828639); [review-attempt marker](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7763260470).
- Merge owner marker the worker wrote for the merged head: [comment](https://github.com/LauraMardones/headless-pr-workflow/pull/889#issuecomment-7763080909). Merge gate: [comment](https://github.com/LauraMardones/headless-pr-workflow/pull/889#issuecomment-7763269077) (policy pass, checks pass, formal approval, no threads, head `c6d379b`).

### #920 (PR #1004): further real Codex story for AC 4

Added under Decision A of 2026-12-21 ([PO reply](https://github.com/LauraMardones/headless-pr-workflow/issues/543#issuecomment-7902178652)). It is evidence for AC 4 only, not for AC 1–3. The PO moved #920 to `executor:codex` on 2026-12-20 for this purpose ([comment](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7890095326)).

- Wait before attempt 1, `claude-reserve`: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7891307190) (2026-12-20T17:33Z).
- Claim, attempt 1: [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7894503546); push of branch `codex/issue-920-file-size-ratchet` at `2664a5a`: [`codex-progress`](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7894535499) (PR #1004 exists from here).
- Interruption: the attempt recorded no progress for 240 minutes, and the next run closed it as [`codex-end result=wait reason=interrupted`](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7898711562) (2026-12-21T01:32Z).
- Resume: [claim, attempt 2](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7898715127) on the same branch at `2664a5a` and the same PR #1004; [push `15d7df6`](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7898741789); [`codex-end` at `15d7df6`](https://github.com/LauraMardones/headless-pr-workflow/issues/920#issuecomment-7898874855). The pushed commit `2664a5a` is an ancestor of the handed-off head, so no commit was lost. One claim per attempt, no duplicate claim, and no Claude session implemented the story.
- Required `pytest` on `15d7df66e82f2a32aed5fa49f30c94c84cd6c3cf`: success, [run](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/50708380219/job/156475430290). Claude review on that head: [APPROVED](https://github.com/LauraMardones/headless-pr-workflow/pull/1004#pullrequestreview-6433905175). Merge owner marker: [comment](https://github.com/LauraMardones/headless-pr-workflow/pull/1004#issuecomment-7898878390). Merged as `89ae3c7` ([comment](https://github.com/LauraMardones/headless-pr-workflow/pull/1004#issuecomment-7902208969)) at 2026-12-21T05:06Z.

## Mapping to the criteria

| Criterion | Evidence | Result |
|---|---|---|
| E1, F3.4 (AC 1, 2): two real stories refined and implemented unattended | Both stories above: worker claims, `refine-check` pass, pushed commits, green `pytest` on the handed-off head, hand-off and Session Summary. No PO command between assignment and hand-off appears in the refine and implement attempts listed; the PO's `/unblock` and decision replies on #627 and #840 answered the spec blockers raised during refinement. | met, see deviations |
| E2, F3.5 (AC 3): Claude review on the current head, Codex fix round, merge through the gates | #889: real review with a blocker on `f960f4f`, Codex fix round, new head `c6d379b` approved. #883: approval on `a4920e6`. Both merged through the dispatcher's merge gate. | met |
| E4 (merge path of AC 3) | Worker-written merge owner markers on both PRs, merge gate comments with checks pass and formal approval. | met |
| E3, F3.6 (AC 4): a wait followed by a resume, same branch and PR | #920 (above): `claude-reserve` wait, attempt 1 pushed the branch and PR #1004, an `interrupted` `codex-end result=wait`, then attempt 2 resumed the same branch and PR and handed off `15d7df6`, with no duplicate claim, no lost commit and no Claude session. Earlier `codex-wait` records on #627 [`review-queue`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580189653) and #840 [`claude-reserve`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7533456165) came before a branch and PR existed; #627 attempt 4 also resumed its branch and PR after the review blocker. | met, see deviations |
| E4, F3.7 (AC 5): the PO's API usage check | The period above is the input; the check is the PO's closure step. | for the PO |
| F3.7 (AC 6): `refine-check` on both stories | Session Summaries above report pass. CI on this record PR's head is read in its hand-off. | met |

## Deviations and bugs raised

- **AC 4 is met by a further story.** On #627 and #840 no `codex-wait` was followed by a resume on an existing branch and PR (between 2026-12-10T17:56Z and 2026-12-16T07:33Z the worker posted no wait record, see #955). The PO chose on 2026-12-21 (Decision A under #543) to add a further real Codex story, #920, whose interrupted attempt 1 was resumed by attempt 2 on the same branch and PR #1004. The interruption is the worker's own 240-minute no-progress `interrupted` record; this record does not claim the PO stopped the WSL worker by hand.
- #782 and #783 were first named as proof stories and replaced by #627 and #840 on 2026-12-08 (#828, #640).
- #840 attempt 1 and 2 and #627 attempt 1 stopped for PO decisions and spec amendments (`po-decision`, `spec-pending`, `feature-refinement`); the PO answered with `/unblock`. Refinement was therefore not free of PO replies.
- Bugs raised by the proof, all closed: #828 (git write in the sandbox, PR #829), #886 (no merge owner marker), #894 (no fix round for a reviewed Codex PR) and #955 (worker ignored the dispatcher's Claude review).
- The merge owner markers and the worker's records are posted under the PO's account (`LauraMardones`), the account the worker runs as.
