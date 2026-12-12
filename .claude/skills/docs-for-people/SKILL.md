---
name: docs-for-people
description: Write and edit documents that people read (architecture overviews, changelogs, READMEs, guides) as an overview, with detailed explanations cut or moved to where they belong. Use whenever you write or change such a document, and when one has grown hard to take in.
---

# Docs for people

A person reads these documents to see the whole picture, not to check every detail. Each one should
be readable in one sitting, and its structure should show how the parts fit before any part is
explained.

The project's own instructions say which documents this covers and where each kind of detail goes;
follow them over the defaults below.

## Keep

- What each part is and does, in a sentence or two
- How the parts connect: a diagram or a table beats paragraphs
- What a user sees or does
- A link to the decision record where the reason matters

## Cut

| Detail | Default destination |
|---|---|
| Why, alternatives, trade-offs | The decision records, linked; nowhere if no code depends on it |
| History: "before, …", "originally", "was X", "we decided" | Nowhere; version control keeps it |
| Measurements, sizes, timings | The pull request; one headline number at most |
| Defaults, limits, settings, keys | A usage or reference guide |
| Build, CI, release internals | A development or release guide |
| Function names, API calls, edge cases, lists of what the tests cover | The code and its tests |

Signs of a detail to cut: "because", "so that", "instead of", "before,", a parenthetical, a number
with a unit, a function or API name, a sentence longer than two lines.

## By kind of document

- **Architecture overview**: how the system is built and fits together. Each section opens with what
  the part does; a section that grows past about 10 lines is explaining, not describing.
- **Changelog**: one line per change, saying what is different for the user. No cause, no internals, no
  "before".
- **README**: short phrases; links to the rest.
- **Guides**: steps and reference tables; no reasons.

## Examples

Architecture, before:

> **Caching.** `CacheManager.get()` checks an LRU map of 10,000 entries before querying Postgres.
> Before, every request went to the database, so a burst of 500 requests a second (measured in the
> load test) saturated the connection pool.

After:

> **Caching.** Reads go through an in-memory cache in front of the database (ADR-7).

Changelog, before:

> Exports no longer fail on files over 2 GB; before, the writer stored offsets in 32 bits.

After:

> Exports work for files over 2 GB.

## Before you finish

- Read only the headings and first lines: do they give the whole picture?
- Every cut reason that code depends on is in the decision records; nothing else was moved there just
  to keep it
- No section explains what another document already holds; it links instead
