---
name: pr-description
description: Write, rewrite or review a pull request description in the short four-section format (Why, What changes, Result, Testing metrics). Use whenever you open a pull request, edit its description, review one, or draft one for someone.
---

# Pull request descriptions

A reviewer should take the description in at a glance. It is a high-level summary of the change, not
its documentation: the details are in the decision records, the architecture document, the guides and
the changelog, which the pull request also changes. Never repeat them here.

Use exactly these sections, in this order:

- **Why**: two sentences on why the pull request exists.
- **What changes**: 2-4 bullets, each one sentence-sized phrase naming a change at the level a user
  or reviewer thinks of it. Not a file-by-file list.
- **Result**: what is different once it is merged, at most 5 bullets.
- **Testing metrics**: measurable numbers (tests passed, time, CPU or memory before and after, run
  times) and which tests and checks were run, at most 10 bullets.

Each bullet is a short phrase with no explanation: "Add a comment check to lint and CI", "Tests: 120
passed". No explanatory parentheticals, no "so that ...", no reasoning; a count "(1 new)" or a
before value "(was 40 s)" is fine.

## What stays out

The docs carry these, so the description leaves them out:

- Limits, thresholds and settings: "Retry failed uploads", not "Retry uploads 3 times, 2 s apart,
  after a 503"
- File, function, setting and decision record names
- Edge cases, special modes and how each part works
- Lists of every user-visible detail: one bullet covers a feature

Numbers belong in Testing metrics, and in Result only as a short before/after.

## Before you post it

- What changes has 2-4 bullets and none of the things above
- Every bullet is true of the diff, and no major change is missing
- Every number in Testing metrics was measured in this work, not estimated; two different numbers are
  never called "same"
- A check that could not run has its own bullet ("Load test: not run"), not silence

## Reviewing a description

Aligned means each bullet is true of the diff and no major change is missing, not that every detail
is listed. A review that finds detail missing from the description checks the docs instead; if the
docs have it, the description is fine. A suggested rewrite is never longer or more detailed than the
original: it removes detail, it doesn't add it.

## Example

```markdown
## Why
Search filters could only be removed one at a time. Users with many filters asked for a single reset.

## What changes
- Add a "Clear all" button to the filter bar
- Show it only while a filter is set

## Result
- One click removes every filter
- Removing a single filter unchanged

## Testing metrics
- Tests: 123 passed (1 new)
- Lint: clean
- Real page rendered and checked
```

Keep any attribution line the environment requires at the end.
