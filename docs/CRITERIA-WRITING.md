# Writing acceptance criteria

This guide says when an outcome gets its own criterion and its own verdict. A verdict is the pass or fail recorded for one criterion.

## The split rule

Each rule below holds for new and changed criteria at all five levels, including scope changes.

- In every new or changed Epic, Feature, Story, Task or Bug criterion, including a scope change, split outcomes that can pass or fail on their own into separate criteria, each with its own verdict.
- In every new or changed Epic, Feature, Story, Task or Bug criterion, including a scope change, keep a rule's preconditions and genuine exceptions in the rule's criterion.
- In every new or changed Epic, Feature, Story, Task or Bug criterion, including a scope change, let several inputs that test one rule share one criterion.

Two outcomes may share one test run but get separate verdicts.

When you split a criterion, keep the existing criterion ID for one of the outcomes. Give each new outcome an unused ID. Every child criterion names a parent ID that exists in the same version.

## Example 1: a joined criterion and its split

The joined criterion is E4 of Epic #306, as the spec had it at [`d6c65ad`](https://github.com/LauraMardones/headless-pr-workflow/blob/d6c65adc2719928f4cad4050dc3255c10b9e2493/specs/306-spec-merge-to-ready-stories/spec.md#acceptance-criteria). It holds three outcomes: which stories may become ready (admission), how full the ready buffer stays (refill), and when a Feature is broken into stories (breakdown). The replay record below is one made-up run. It refills the buffer correctly and admits an unrefined story. The joined criterion can only say "fail". The split criteria say which outcome failed.

The admission criterion keeps the ID `E4`. The other two outcomes get IDs that version of the spec did not use. The count of a waiting story and the dependency exception stay in the refill criterion, because they belong to the buffer rule.

```criteria-example
{
  "name": "306-e4",
  "before": [
    {
      "id": "E4",
      "outcomes": ["admission", "refill", "breakdown"],
      "text": "A story becomes ready to implement only when it is refined and every hard dependency is closed. The ready buffer holds 3–5 stories while unrefined work remains. A refined story that waits for a hard dependency counts toward the buffer, and an unrefined hard dependency of such a story is refined even when the buffer is full; only those dependencies take the buffer above five. A Feature is broken into stories only when the buffer needs refilling and no story from an earlier breakdown is left to refine."
    }
  ],
  "after": [
    {
      "id": "E4",
      "outcomes": ["admission"],
      "text": "A story becomes ready to implement only when it is refined and every hard dependency is closed."
    },
    {
      "id": "E9",
      "outcomes": ["refill"],
      "text": "The ready buffer holds 3–5 stories while unrefined work remains. A refined story that waits for a hard dependency counts toward the buffer, and an unrefined hard dependency of such a story is refined even when the buffer is full; only those dependencies take the buffer above five."
    },
    {
      "id": "E10",
      "outcomes": ["breakdown"],
      "text": "A Feature is broken into stories only when the buffer needs refilling and no story from an earlier breakdown is left to refine."
    }
  ],
  "replay": {
    "ready_before": 2,
    "ready_after": 3,
    "unrefined_stories_left": 4,
    "features_broken_down": 0,
    "admitted": [
      {"story": "S1", "refined": false, "hard_dependencies_closed": true}
    ],
    "verdicts": {
      "joined": {"E4": "fail"},
      "split": {"E4": "fail", "E9": "pass", "E10": "pass"}
    }
  }
}
```

## Example 2: one rule, several inputs, one criterion

The buffer rule is tested with different queue sizes and with its exception for hard dependencies. All cases test one rule, so they share one criterion. Splitting them would give several verdicts for one behaviour.

```criteria-example
{
  "name": "one-buffer-rule",
  "criteria": [
    {
      "id": "E9",
      "text": "The ready buffer holds 3–5 stories while unrefined work remains. Only an unrefined hard dependency of a waiting story may take the buffer above five."
    }
  ],
  "cases": [
    {"input": "2 ready stories and unrefined work left", "expected": "refill", "criterion": "E9"},
    {"input": "3 ready stories and unrefined work left", "expected": "stop", "criterion": "E9"},
    {"input": "5 ready stories and an unrelated unrefined story", "expected": "stop", "criterion": "E9"},
    {"input": "5 ready stories and an unrefined hard dependency of a waiting story", "expected": "refine the dependency", "criterion": "E9"}
  ]
}
```

## Example 3: Epic, Feature and implementation before and after a split

A split keeps the traceability from each child to the outcome it serves. Here the Epic criterion splits into two outcomes, and the Feature and Story criteria follow.

```criteria-example
{
  "name": "epic-feature-story-split",
  "before": [
    {"id": "E4", "level": "Epic", "parent": null, "outcomes": ["admission", "refill"]},
    {"id": "F1.1", "level": "Feature", "parent": "E4", "outcomes": ["admission", "refill"]},
    {"id": "AC 1", "level": "Story", "parent": "F1.1", "outcomes": ["admission", "refill"]}
  ],
  "after": [
    {"id": "E4", "level": "Epic", "parent": null, "outcomes": ["admission"]},
    {"id": "E9", "level": "Epic", "parent": null, "outcomes": ["refill"]},
    {"id": "F1.1", "level": "Feature", "parent": "E4", "outcomes": ["admission"]},
    {"id": "F1.2", "level": "Feature", "parent": "E9", "outcomes": ["refill"]},
    {"id": "AC 1", "level": "Story", "parent": "F1.1", "outcomes": ["admission"]},
    {"id": "AC 2", "level": "Story", "parent": "F1.2", "outcomes": ["refill"]}
  ]
}
```

## Evidence plan for each criterion

To be written by #1147.
