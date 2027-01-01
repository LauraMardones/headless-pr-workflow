# Retro: Epic #617 — Epic: Learning loop: pre-mortem, post-mortem and lessons

Closed: 2027-01-01

## Epic #617

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/617#issuecomment-8282310040

### Post-mortem facts
| Child | Feature | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|---|
| #862 | #623 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #863 | #623 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #866 | #624 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #867 | #624 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #869 | #625 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #870 | #625 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #871 | #625 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #923 | #623 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #1048 | #1078 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #1080 | #1079 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #1081 | #1079 | type:task | none | 0 | 0 | 1 | 0 | 0 |
| #1101 | #1116 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #1117 | #1079 | type:task | none | 0 | 0 | 1 | 0 | 0 |
| #1143 | #1116 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 14 children, 14 with a merged PR, 1 with a deviation, 0 P1 findings, 0 fix rounds, 5 failed pytest heads, 0 reopened, 1 residual risks
Decision blockers declared: 3
Elapsed: 529.8 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
Features read: lessons section of #623, #624, #1079, #1116; bugs and P1 findings again of #625, #1078

#### Read the parts behind a combined check before naming a cause

Tags: product, implement
Seen in: #617
Source: type:bug of #1048 (#1078)

##### Lesson
A check that sums up other checks says only that something did not succeed. Code that reports why must read the parts behind it.

##### Why
The `pytest` check fails when its test parts fail, and also when they were only cancelled. `hpw post-mortem` read only that check, so three ordinary pushes to PR #906 were reported as failed tests and a false `CI loop`. The first tests in PR #896 had no test parts, so they could not show the mistake.

##### How to apply
Before code turns a check result into a fact, look up in the workflow file what makes that check fail. Read the parts when more than one cause is possible. Add a test for each cause, including a cancelled part under a failed summary.

## Feature #623 — Feature: Lessons folder with tag-matched reading and promotion

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/623#issuecomment-7724672680

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #862 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #863 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #923 | type:task | none | 0 | 0 | 0 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 1 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 136.0 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #624 — Feature: Pre-mortems in /spec and Feature refinement

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/624#issuecomment-7724796546

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #866 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #867 | type:story | CI loop | 0 | 0 | 2 | 0 | 0 |
Totals: 2 children, 2 with a merged PR, 1 with a deviation, 0 P1 findings, 0 fix rounds, 3 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 9.2 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #625 — Feature: Post-mortem facts at closure, on Bugs and after deviations

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/625#issuecomment-7725082704

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #869 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #870 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #871 | type:story | residual risk | 0 | 0 | 1 | 0 | 1 |
Totals: 3 children, 3 with a merged PR, 1 with a deviation, 0 P1 findings, 0 fix rounds, 1 failed pytest heads, 0 reopened, 1 residual risks
Decision blockers declared: 0
Elapsed: 83.1 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #1078 — Feature: Post-mortem facts count only real CI failures

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/1078#issuecomment-8252283418

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #1048 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 1 children, 1 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 1
Elapsed: 0.3 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #1079 — Feature: Lesson proposals from an Epic that never closes reach the PO in a lessons PR

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/1079#issuecomment-8252406172

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #1080 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #1081 | type:task | none | 0 | 0 | 1 | 0 | 0 |
| #1117 | type:task | none | 0 | 0 | 1 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 3 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 35.3 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #1116 — Feature: Closure lessons are read from defects and P1 findings

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/1116#issuecomment-8260745556

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #1101 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #1143 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 2 children, 2 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 1
Elapsed: 0.7 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none
