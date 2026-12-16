# Issue 543 Codex Proof Record

Verification record of the live proof for Epic #518 (Codex as an unattended executor), Story #543. It follows the `docs/issue-132-implement-verification.md` precedent. Every link below was read from GitHub on 2026-12-16; test claims cite a CI run for an exact SHA, not a local run. The spec is `specs/518-codex-unattended-executor/spec.md` (E1–E4, F3.4–F3.7).

## Proof period

For the PO's OpenAI API usage check (E4, left to `/verify-closure`): from the first worker claim on #627, 2026-12-09T22:05:30Z, to the merge of PR #889, 2026-12-16T07:51:22Z. The first worker claim on #840 is 2026-12-08T21:05:29Z, so the full period is **2026-12-08T21:05Z to 2026-12-16T07:52Z**. The earlier #782 attempts (2026-12-08, replaced as proof stories) are in the period too.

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

## Mapping to the criteria

| Criterion | Evidence | Result |
|---|---|---|
| E1, F3.4 (AC 1, 2): two real stories refined and implemented unattended | Both stories above: worker claims, `refine-check` pass, pushed commits, green `pytest` on the handed-off head, hand-off and Session Summary. No PO command between assignment and hand-off appears in the refine and implement attempts listed; the PO's `/unblock` and decision replies on #627 and #840 answered the spec blockers raised during refinement. | met, see deviations |
| E2, F3.5 (AC 3): Claude review on the current head, Codex fix round, merge through the gates | #889: real review with a blocker on `f960f4f`, Codex fix round, new head `c6d379b` approved. #883: approval on `a4920e6`. Both merged through the dispatcher's merge gate. | met |
| E4 (merge path of AC 3) | Worker-written merge owner markers on both PRs, merge gate comments with checks pass and formal approval. | met |
| E3, F3.6 (AC 4): a wait followed by a resume, same branch and PR | `codex-wait` records: #627 [`review-queue`](https://github.com/LauraMardones/headless-pr-workflow/issues/627#issuecomment-7580189653), #840 [`claude-reserve`](https://github.com/LauraMardones/headless-pr-workflow/issues/840#issuecomment-7533456165), followed by new attempts. Both waits came before a branch and PR existed. The one resume on the same branch and PR is #627 attempt 4, after the review blocker. | **partly met**, see deviations |
| E4, F3.7 (AC 5): the PO's API usage check | The period above is the input; the check is the PO's closure step. | for the PO |
| F3.7 (AC 6): `refine-check` on both stories | Session Summaries above report pass. CI on this record PR's head is read in its hand-off. | met |

## Deviations and bugs raised

- **AC 4 is partly met.** No `codex-wait` record is followed by a resume on an existing branch and PR. #627 resumed branch and PR after the review blocker (attempt 4), but between 2026-12-10T17:56Z and 2026-12-16T07:33Z the worker posted no wait record (see #955). The PO decides during `/verify-closure` whether to accept this, or to induce an interruption (stop the WSL worker during an attempt) on a further real story.
- #782 and #783 were first named as proof stories and replaced by #627 and #840 on 2026-12-08 (#828, #640).
- #840 attempt 1 and 2 and #627 attempt 1 stopped for PO decisions and spec amendments (`po-decision`, `spec-pending`, `feature-refinement`); the PO answered with `/unblock`. Refinement was therefore not free of PO replies.
- Bugs raised by the proof, all closed: #828 (git write in the sandbox, PR #829), #886 (no merge owner marker), #894 (no fix round for a reviewed Codex PR) and #955 (worker ignored the dispatcher's Claude review).
- The merge owner markers and the worker's records are posted under the PO's account (`LauraMardones`), the account the worker runs as.
