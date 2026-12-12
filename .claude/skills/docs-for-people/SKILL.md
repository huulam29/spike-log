---
name: docs-for-people
description: Write and edit files that people read (architecture, changelog, README, guides) as an overview, with the detailed explanations cut or moved to the decision records. Use whenever you write or change ARCHITECTURE.md, CHANGELOG.md, README.md or a guide, and when one of them has grown hard to take in.
---

# Docs for people

A person reads these files to see the whole picture, not to check every detail. Each one should be
readable in one sitting, and its structure should show how the parts fit before any part is explained.

## Keep

- What each part is and does, in a sentence or two
- How the parts connect: a diagram or a table beats paragraphs
- What a user sees or does
- A link to the decision record (`D-014`) where the reason matters

## Cut

| Detail | Where it goes |
|---|---|
| Why, alternatives, trade-offs | DECISIONS.md, linked by number; nowhere if no code depends on it |
| History: "before, …", "originally", "was X", "asked and confirmed" | Nowhere; git and the changelog keep it |
| Measurements, sizes, timings | The pull request; one headline number at most |
| Defaults, limits, settings, keys | guides/usage.md |
| Build, CI, release internals | guides/development.md, guides/releasing.md |
| Function names, syscalls, edge cases, lists of what the tests cover | The code and its tests |

Signs of a detail to cut: "because", "so that", "instead of", "before,", a parenthetical, a number
with a unit, a function or API name, a sentence longer than two lines.

## Per file

- **ARCHITECTURE.md**: how spike-log is built and fits together. Each section opens with what the part
  does; a section that grows past about 10 lines is explaining, not describing. Reasons are D-numbers.
- **CHANGELOG.md**: one line per change, saying what is different for the user. No cause, no internals,
  no "before". With the `changelog-entries` skill.
- **README.md**: short phrases, as AGENTS.md says.
- **Guides**: steps and reference tables; no reasons.

## Examples

Architecture, before:

> **Threads.** `Monitor.run()` does all sampling, alert evaluation and database work on one worker
> thread; the AppKit main thread only redraws the title and fills the dropdown from `Monitor.latest`.
> Before, everything ran on the main thread, so a slow `ps`, a busy database (a WAL checkpoint waits up
> to 5 s for a dashboard that is mid-query) or a stuck volume froze the menu bar.

After:

> **Threads.** A worker thread samples, evaluates alerts and writes history; the main thread only draws
> the menu bar (D-015).

Changelog, before:

> A history database deleted or moved while spike-log runs is replaced by a new one at once; before,
> history went into the deleted file until the next restart.

After:

> A history database deleted or moved while spike-log runs is replaced at once.

## Before you finish

- Read only the headings and first lines: do they give the whole picture?
- Every cut reason that code depends on is in DECISIONS.md; nothing else was moved there just to keep it
- No section explains what another document already holds; it links instead
