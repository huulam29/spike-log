# Developing spike-log

Setting up, testing, linting and what CI checks. The rules that never change are in
[PRINCIPLES.md](../PRINCIPLES.md); the general working rules (PR format, no comments, changelog, tests,
logging, performance) are skills in [.claude/skills](../../.claude/skills).

## Setup

macOS and [uv](https://docs.astral.sh/uv/) (`brew install uv`). From the checkout:

```bash
uv sync                      # dependencies from uv.lock (never edit uv.lock by hand)
./spike-log                  # the dashboard from this checkout
./spike-log daemon --headless # the collector without the menu bar
```

`./install.sh` installs it for daily use: [usage.md](usage.md#install-from-a-git-checkout). To try the
daemon by hand without touching your own settings and history, set `SPIKE_LOG_CONFIG_DIR`,
`SPIKE_LOG_DATA_DIR` and `SPIKE_LOG_LOG_DIR` to a scratch folder.

## Tests

```bash
uv run pytest -q             # the whole suite, ~40 s
```

- Tests never touch your real settings, history, logs or notifications (P6, D-040).
- Dashboard tests wait for the state they assert, focus included, with `_until` in `tests/test_tui.py`
  (D-041).
- A bug fix gets a test that fails without it.

## Lint

```bash
scripts/lint.sh              # ruff and the comment check; --fix applies ruff's safe fixes
```

- **Ruff**, configured in `pyproject.toml` (D-002). Fix what it reports; a deliberate exception gets a
  bare `# noqa: CODE` on its line and a line in D-002. The rule list changes only when the owner agrees.
  Formatting is not enforced.
- **No comments** (P5, D-001): `scripts/check_comments.py` fails on any comment and on multi-line
  docstrings. Allowed: tool pragmas, a shebang, and short references such as `# D-014` or
  `# see ARCHITECTURE.md §3a`, at most 60 characters. Scripts print their usage on `-h`/`--help`.

## CI

`.github/workflows/ci.yml` runs on every pull request: tests on Intel macOS, lint (ruff and the comment
check), shellcheck and a dependency audit. A pull request fails on any test failure or lint finding.

- The **Homebrew install check** runs when packaging files change, before every release, and weekly
  (D-038). If the installed app comes to depend on a new file, add it to the `changes` job's list.
- On `main` only: the version and release jobs ([releasing.md](releasing.md)). A plain merge never waits
  for the Homebrew check. Homebrew jobs stay on Apple Silicon (D-037).
- `apple-silicon.yml` runs the tests on Apple Silicon weekly.
- A red check that says "not acquired by Runner" or "higher priority waiting request" is a runner
  problem: re-run it.

## Writing docs

ARCHITECTURE.md, README.md, CHANGELOG.md and the guides give the overview; the details go where
[AGENTS.md](../../AGENTS.md#docs-people-read) says. Two examples:

ARCHITECTURE.md, before:

> **Threads.** `Monitor.run()` does all sampling, alert evaluation and database work on one worker
> thread; the AppKit main thread only redraws the title and fills the dropdown from `Monitor.latest`.
> Before, everything ran on the main thread, so a slow `ps`, a busy database (a WAL checkpoint waits up
> to 5 s for a dashboard that is mid-query) or a stuck volume froze the menu bar.

After:

> **Threads.** A worker thread samples, evaluates alerts and writes history; the main thread only draws
> the menu bar (D-015).

CHANGELOG.md, before: "A history database deleted or moved while spike-log runs is replaced by
a new one at once; before, history went into the deleted file until the next restart." After: "A
history database deleted or moved while spike-log runs is replaced at once."

## Where things are written down

See [AGENTS.md](../../AGENTS.md#documents): it maps each kind of detail to its document.
