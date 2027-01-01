# Retro: Epic #733 — Epic: Code size limits for HPW and the apps it builds

Closed: 2027-01-01

## Epic #733

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/733#issuecomment-8290487305

### Post-mortem facts
| Child | Feature | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|---|
| #730 | #741 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #731 | #741 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #919 | #739 | type:story | review blocker | 1 | 1 | 0 | 0 | 0 |
| #920 | #739 | type:story | residual risk | 0 | 0 | 1 | 0 | 1 |
| #929 | #739 | type:bug | review blocker | 1 | 1 | 1 | 0 | 0 |
| #932 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #933 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #934 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #935 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #936 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #937 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #938 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #939 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #940 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #941 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #942 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #943 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #944 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #945 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #946 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #947 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #948 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #949 | #740 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #950 | #740 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #972 | #741 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #1031 | #741 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 26 children, 26 with a merged PR, 4 with a deviation, 2 P1 findings, 2 fix rounds, 3 failed pytest heads, 0 reopened, 2 residual risks
Decision blockers declared: 2
Elapsed: 253.2 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
Features read: lessons section of #739, #740, #741; bugs and P1 findings again of none

none — read #739, #741: no cause is shared by two Features. The review findings of #739 are covered by its own proposal ("A guard whose settings a PR can edit needs a trusted base"), which the Epic's retro carries; the residual risks of #920 and #730 are two different, accepted risks in information-only output.

## Feature #739 — Feature: File size ratchet in the required pytest check, reusable by other repositories

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/739#issuecomment-8131521742

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #919 | type:story | review blocker | 1 | 1 | 1 | 0 | 0 |
| #920 | type:story | residual risk | 0 | 0 | 1 | 0 | 1 |
| #929 | type:bug | review blocker | 1 | 1 | 1 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 3 with a deviation, 2 P1 findings, 2 fix rounds, 3 failed pytest heads, 0 reopened, 1 residual risks
Decision blockers declared: 1
Elapsed: 217.2 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
#### A guard whose settings a PR can edit needs a trusted base

Tags: workflow, refine, lens-pre-mortem
Seen in: #733
Source: P1 findings of #919

##### Lesson
A check that reads its limits or exceptions from a file in the same pull request can be loosened by that pull request.

##### Why
The first ratchet compared each file only with the record in the same tree, so raising both passed. Closing the gap took a spec change and a second issue (#929).

##### How to apply
When refining a blocking check, ask whether one pull request can change both the checked thing and the check's settings. If so, compare the settings with the base version, or record the gap as accepted.

## Feature #740 — Feature: Split HPW's files over 1,000 lines, each new file described at its top

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/740#issuecomment-8130118107

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #932 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #933 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #934 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #935 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #936 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #937 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #938 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #939 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #940 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #941 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #942 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #943 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #944 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #945 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #946 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #947 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #948 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #949 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #950 | type:story | none | 0 | 0 | 1 | 0 | 0 |
Totals: 19 children, 19 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 2 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 136.1 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #741 — Feature: Refinement and /implement keep stories under the stop limit, and planned handoffs are counted

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/741#issuecomment-8286068410

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #730 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #731 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #972 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #1031 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 4 children, 4 with a merged PR, 1 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 1 residual risks
Decision blockers declared: 0
Elapsed: 235.3 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none — read #730: its one residual risk is that the PR's files can change between the read and the blocker post; the record is only a measurement, no merge gate depends on it, and the story accepted the risk.
