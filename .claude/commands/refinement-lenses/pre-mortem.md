# Pre-mortem

## Perspective

Assume the Feature shipped and failed its criteria, and find, before the stories are created, how it failed and which story, criterion or test would have stopped it.

## Trigger Labels

- `type:feature`

## Lens Questions

1. **Lessons**: Run `python3 scripts/lessons match --tag lens-pre-mortem`, read each listed file and no other lesson file (`docs/lessons/README.md`), and say how the breakdown addresses each lesson. A failed run does not stop the refinement; record it as `unreadable: <reason>`.

2. **Likely causes of failure**: Assume the Feature shipped and failed its criteria. What are the most likely causes? Consider at least: a wrong dependency contract, a file shared with another story or Epic, a weakened gate or safety rule, a criterion no test can check, and a story too large for one session.

3. **Mitigations**: For each cause, which story, acceptance criterion, test or dependency in the breakdown mitigates it? When none does, how does the breakdown change? A mitigation that would change scope or a Feature or Epic criterion is raised as a `Type: decision` blocker declaration, not written into the breakdown.

4. **Accepted risks**: Which risks are accepted, and why?

## Record

Record the answers under the Feature's `## Decisions` as one entry headed `### Pre-mortem lens — YYYY-MM-DD`, with a line `Lessons read: <comma-separated paths | none matched | unreadable: <reason>>` and the risks with their mitigations.
