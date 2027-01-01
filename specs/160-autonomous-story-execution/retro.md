# Retro: Epic #160 — Epic: Autonomous story-level execution dispatcher

Closed: 2026-12-29

## Epic #160

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/160#issuecomment-8189261153

### Post-mortem facts
| Child | Feature | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|---|
| #168 | #161 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #169 | - | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #170 | - | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #171 | #162 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #172 | #162 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #178 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #179 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #180 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #181 | - | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #182 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #195 | #288 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #198 | #162 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #202 | #164 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #203 | #164 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #204 | #164 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #216 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #218 | #163 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #220 | #163 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #245 | #268 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #248 | #161 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #252 | #162 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #254 | #162 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #256 | #269 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #257 | #270 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #259 | #277 | type:task | no merged PR | - | - | - | - | - |
| #261 | #271 | type:task | no merged PR | - | - | - | - | - |
| #262 | #267 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #263 | #268 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #264 | #268 | type:story | review blocker | 13 | 4 | 1 | 0 | 0 |
| #265 | #267 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #279 | #277 | type:story | no merged PR | - | - | - | - | - |
| #280 | #277 | type:story | no merged PR | - | - | - | - | - |
| #281 | #277 | type:story | no merged PR | - | - | - | - | - |
| #282 | #277 | type:story | no merged PR | - | - | - | - | - |
| #289 | #308 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #290 | #288 | type:task | review blocker | 3 | 3 | 0 | 0 | 0 |
| #291 | #288 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #292 | #288 | type:story | review blocker | 6 | 5 | 0 | 0 | 0 |
| #293 | #288 | type:story | review blocker | 9 | 7 | 0 | 0 | 0 |
| #295 | #270 | type:story | review blocker | 11 | 7 | 0 | 0 | 0 |
| #296 | #267 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #314 | #308 | type:story | review blocker | 2 | 2 | 1 | 0 | 0 |
| #315 | #308 | type:story | review blocker, CI loop, residual risk | 1 | 1 | 3 | 0 | 1 |
| #316 | #308 | type:story | review blocker | 2 | 1 | 0 | 0 | 0 |
| #317 | #308 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #318 | #308 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #320 | #308 | type:story | review blocker, CI loop | 7 | 4 | 3 | 0 | 0 |
| #322 | #288 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #324 | #288 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #329 | #288 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #330 | #288 | type:story | review blocker | 2 | 2 | 0 | 0 | 0 |
| #331 | #288 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #332 | #288 | type:bug | no merged PR | - | - | - | - | - |
| #337 | #308 | type:story | residual risk | 0 | 0 | 0 | 0 | 3 |
| #339 | #391 | type:story | residual risk | 0 | 0 | 0 | 0 | 3 |
| #345 | #162 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #348 | #288 | type:story | review blocker | 13 | 7 | 1 | 0 | 0 |
| #349 | #270 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #351 | #288 | type:story | review blocker | 12 | 6 | 0 | 0 | 0 |
| #352 | #270 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #357 | #288 | type:story | review blocker | 7 | 6 | 0 | 0 | 0 |
| #358 | #162 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #359 | #270 | type:story | residual risk | 0 | 0 | 1 | 0 | 1 |
| #360 | #288 | type:task | review blocker | 1 | 1 | 0 | 0 | 0 |
| #361 | #271 | type:task | review blocker | 3 | 3 | 0 | 0 | 0 |
| #362 | #288 | type:task | review blocker | 2 | 1 | 0 | 0 | 0 |
| #363 | #288 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #372 | #270 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #374 | #162 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #376 | #288 | type:bug | none | 0 | 0 | 1 | 0 | 0 |
| #381 | #288 | type:bug | residual risk | 0 | 0 | 0 | 0 | 1 |
| #382 | #288 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #392 | #391 | type:task | review blocker | 1 | 1 | 0 | 0 | 0 |
| #393 | #270 | type:story | review blocker | 1 | 1 | 0 | 0 | 0 |
| #396 | #308 | type:story | no merged PR | - | - | - | - | - |
| #398 | - | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #406 | #417 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #408 | #417 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #409 | #417 | type:story | review blocker, CI loop, residual risk | 7 | 7 | 2 | 0 | 1 |
| #412 | - | type:bug | none | 0 | 0 | 1 | 0 | 0 |
| #413 | #308 | type:story | no merged PR | - | - | - | - | - |
| #414 | #308 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #439 | #308 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #446 | #308 | type:bug | review blocker | 1 | 1 | 0 | 0 | 0 |
| #447 | #308 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #449 | #417 | type:story | review blocker, CI loop, residual risk | 7 | 7 | 2 | 0 | 1 |
| #502 | #270 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #503 | #560 | type:story | review blocker, CI loop | 1 | 1 | 2 | 0 | 0 |
| #505 | #560 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #507 | #560 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #511 | #560 | type:bug | residual risk | 0 | 0 | 1 | 0 | 1 |
| #533 | #560 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #540 | #560 | type:bug | residual risk | 0 | 0 | 1 | 0 | 1 |
| #546 | #560 | type:bug | none | 0 | 0 | 1 | 0 | 0 |
| #578 | #560 | type:bug | review blocker, CI loop | 2 | 1 | 5 | 0 | 0 |
| #596 | #270 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #614 | #560 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #615 | - | type:bug | CI loop | 0 | 0 | 2 | 0 | 0 |
| #808 | #810 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #811 | #792 | type:story | review blocker, CI loop, residual risk | 1 | 1 | 4 | 0 | 3 |
| #812 | #792 | type:story | rework | 0 | 0 | 0 | 0 | 0 |
| #813 | #792 | type:story | review blocker, CI loop | 1 | 1 | 2 | 0 | 0 |
| #814 | #792 | type:story | rework, residual risk | 0 | 0 | 0 | 0 | 2 |
| #815 | #810 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #816 | #810 | type:task | no merged PR | - | - | - | - | - |
| #838 | #792 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #839 | #792 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #1084 | #792 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 108 children, 98 with a merged PR, 39 with a deviation, 116 P1 findings, 81 fix rounds, 36 failed pytest heads, 0 reopened, 23 residual risks
Decision blockers declared: 8
Elapsed: 4908.4 hours from the first child PR's creation to the last child PR's merge

Note: The table also counts #398 and #412 (Epic #418) and #615 (Epic #530). They only mention #160, so the totals are slightly overstated.

### Lesson proposals
none

## Feature #161 — Feature: Runner ADR and GitHub Actions dispatcher skeleton

Summary: No Technical Closure Verification report.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #168 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #248 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 2 children, 2 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 1535.1 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #162 — Feature: Executor invocation and WIP enforcement

Summary: No Technical Closure Verification report.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #171 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #172 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #198 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #252 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #254 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #345 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #358 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #374 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 8 children, 8 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 3146.1 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #163 — Feature: Slack notification adapter (incoming webhook)

Summary: No Technical Closure Verification report.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #178 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #179 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #180 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #182 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #216 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #218 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #220 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 7 children, 7 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 31.3 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #164 — Feature: Token budget management and pause/resume

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/164#issuecomment-5229359147

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #202 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #203 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #204 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 1491.7 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #267 — Feature: Decision-blocker resume and pre-check protocol

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/267#issuecomment-6557091939

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #262 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #265 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #296 | type:story | none | 0 | 0 | 0 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 1530.1 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #268 — Feature: Per-phase executor routing hardening

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/268#issuecomment-6546819954

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #245 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #263 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #264 | type:story | review blocker | 13 | 4 | 1 | 0 | 0 |
Totals: 3 children, 3 with a merged PR, 1 with a deviation, 13 P1 findings, 4 fix rounds, 1 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 1586.9 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #269 — Feature: Board status model & defensive dispatcher handling

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/269#issuecomment-6098066215

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #256 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 1 children, 1 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 11.7 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #270 — Feature: Notification reliability

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/270#issuecomment-7436652959

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #257 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #295 | type:story | review blocker | 11 | 7 | 0 | 0 | 0 |
| #349 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #352 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #359 | type:story | residual risk | 0 | 0 | 1 | 0 | 1 |
| #372 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #393 | type:story | review blocker | 1 | 1 | 0 | 0 | 0 |
| #502 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #596 | type:story | none | 0 | 0 | 1 | 0 | 0 |
Totals: 9 children, 9 with a merged PR, 4 with a deviation, 12 P1 findings, 8 fix rounds, 2 failed pytest heads, 0 reopened, 2 residual risks
Decision blockers declared: 0
Elapsed: 1176.5 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #271 — Feature: Executor agent-loop cost efficiency

Summary: No Technical Closure Verification report. Closed as not planned.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #261 | type:task | no merged PR | - | - | - | - | - |
| #361 | type:task | review blocker | 3 | 3 | 0 | 0 | 0 |
Totals: 2 children, 1 with a merged PR, 1 with a deviation, 3 P1 findings, 3 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: 3.7 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #277 — Feature: ADR-005 executor invocation, failover, and runner redesign

Summary: No Technical Closure Verification report. Closed as not planned.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #259 | type:task | no merged PR | - | - | - | - | - |
| #279 | type:story | no merged PR | - | - | - | - | - |
| #280 | type:story | no merged PR | - | - | - | - | - |
| #281 | type:story | no merged PR | - | - | - | - | - |
| #282 | type:story | no merged PR | - | - | - | - | - |
Totals: 5 children, 0 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: unknown

### Lesson proposals
none

## Feature #288 — Feature: Codex review loop and approval gate as independent review (ADR-006, ADR-007)

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/288#issuecomment-6547779558

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #195 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #290 | type:task | review blocker | 3 | 3 | 0 | 0 | 0 |
| #291 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #292 | type:story | review blocker | 6 | 5 | 0 | 0 | 0 |
| #293 | type:story | review blocker | 9 | 7 | 0 | 0 | 0 |
| #322 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #324 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #329 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #330 | type:story | review blocker | 2 | 2 | 0 | 0 | 0 |
| #331 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #332 | type:bug | no merged PR | - | - | - | - | - |
| #348 | type:story | review blocker | 13 | 7 | 1 | 0 | 0 |
| #351 | type:story | review blocker | 12 | 6 | 0 | 0 | 0 |
| #357 | type:story | review blocker | 7 | 6 | 0 | 0 | 0 |
| #360 | type:task | review blocker | 1 | 1 | 0 | 0 | 0 |
| #362 | type:task | review blocker | 2 | 1 | 0 | 0 | 0 |
| #363 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #376 | type:bug | none | 0 | 0 | 1 | 0 | 0 |
| #381 | type:bug | residual risk | 0 | 0 | 0 | 0 | 1 |
| #382 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 20 children, 19 with a merged PR, 12 with a deviation, 55 P1 findings, 38 fix rounds, 2 failed pytest heads, 0 reopened, 3 residual risks
Decision blockers declared: 0
Elapsed: 3508.5 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #308 — Feature: Autonomous sessions run on the PO's subscriptions within a usage limit and reserve

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/308#issuecomment-6708114164

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #289 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #314 | type:story | review blocker | 2 | 2 | 1 | 0 | 0 |
| #315 | type:story | review blocker, CI loop, residual risk | 1 | 1 | 3 | 0 | 1 |
| #316 | type:story | review blocker | 2 | 1 | 0 | 0 | 0 |
| #317 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #318 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #320 | type:story | review blocker, CI loop | 7 | 4 | 3 | 0 | 0 |
| #337 | type:story | residual risk | 0 | 0 | 0 | 0 | 3 |
| #396 | type:story | no merged PR | - | - | - | - | - |
| #413 | type:story | no merged PR | - | - | - | - | - |
| #414 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #439 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #446 | type:bug | review blocker | 1 | 1 | 0 | 0 | 0 |
| #447 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 14 children, 12 with a merged PR, 6 with a deviation, 13 P1 findings, 9 fix rounds, 7 failed pytest heads, 0 reopened, 4 residual risks
Decision blockers declared: 1
Elapsed: 713.2 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #391 — Feature: Dispatcher runs every five minutes

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/391#issuecomment-6569810477

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #339 | type:story | residual risk | 0 | 0 | 0 | 0 | 3 |
| #392 | type:task | review blocker | 1 | 1 | 0 | 0 | 0 |
Totals: 2 children, 2 with a merged PR, 2 with a deviation, 1 P1 findings, 1 fix rounds, 0 failed pytest heads, 0 reopened, 3 residual risks
Decision blockers declared: 0
Elapsed: 385.5 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #400 — Feature: WSJF ordering with expected allowance cost as job size

Summary: No Technical Closure Verification report. Closed as not planned.

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
Totals: 0 children, 0 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 0 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 0
Elapsed: unknown

### Lesson proposals
none

## Feature #417 — Feature: Dispatcher merges and cleans up without the PO after real runs

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/417#issuecomment-6678934465

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #406 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #408 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #409 | type:story | review blocker, CI loop, residual risk | 7 | 7 | 2 | 0 | 1 |
| #449 | type:story | review blocker, CI loop, residual risk | 7 | 7 | 2 | 0 | 1 |
Totals: 4 children, 4 with a merged PR, 2 with a deviation, 14 P1 findings, 14 fix rounds, 4 failed pytest heads, 0 reopened, 2 residual risks
Decision blockers declared: 0
Elapsed: 56.9 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #560 — Feature: The dispatcher judges each session and merge outcome from the right facts

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/560#issuecomment-7436848577

I added these facts by hand in the retro PR using data read after closure.

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #503 | type:story | review blocker, CI loop | 1 | 1 | 2 | 0 | 0 |
| #505 | type:story | none | 0 | 0 | 0 | 0 | 0 |
| #507 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #511 | type:bug | residual risk | 0 | 0 | 1 | 0 | 1 |
| #533 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
| #540 | type:bug | residual risk | 0 | 0 | 1 | 0 | 1 |
| #546 | type:bug | none | 0 | 0 | 1 | 0 | 0 |
| #578 | type:bug | review blocker, CI loop | 2 | 1 | 5 | 0 | 0 |
| #614 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 9 children, 9 with a merged PR, 4 with a deviation, 3 P1 findings, 2 fix rounds, 10 failed pytest heads, 0 reopened, 2 residual risks
Decision blockers declared: 5
Elapsed: 383.4 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #792 — Feature: Normal delivery and safe stops have reproducible closure evidence

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/792#issuecomment-8145542681

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #811 | type:story | review blocker, CI loop, residual risk | 1 | 1 | 4 | 0 | 3 |
| #812 | type:story | rework | 0 | 0 | 0 | 0 | 0 |
| #813 | type:story | review blocker, CI loop | 1 | 1 | 3 | 0 | 0 |
| #814 | type:story | rework, residual risk | 0 | 0 | 0 | 0 | 2 |
| #838 | type:story | CI loop, residual risk | 0 | 0 | 2 | 0 | 1 |
| #839 | type:story | residual risk | 0 | 0 | 0 | 0 | 1 |
| #1084 | type:bug | none | 0 | 0 | 0 | 0 | 0 |
Totals: 7 children, 7 with a merged PR, 6 with a deviation, 2 P1 findings, 2 fix rounds, 9 failed pytest heads, 0 reopened, 7 residual risks
Decision blockers declared: 0
Elapsed: 472.0 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none

## Feature #810 — Feature: The PO sets the session turn limit without a code change

Summary: https://github.com/LauraMardones/headless-pr-workflow/issues/810#issuecomment-8137877993

### Post-mortem facts
| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |
|---|---|---|---|---|---|---|---|
| #808 | type:story | none | 0 | 0 | 1 | 0 | 0 |
| #815 | type:task | none | 0 | 0 | 0 | 0 | 0 |
| #816 | type:task | no merged PR | - | - | - | - | - |
Totals: 3 children, 2 with a merged PR, 0 with a deviation, 0 P1 findings, 0 fix rounds, 1 failed pytest heads, 0 reopened, 0 residual risks
Decision blockers declared: 1
Elapsed: 43.7 hours from the first child PR's creation to the last child PR's merge

### Lesson proposals
none
