# spike-log architecture

spike-log is a macOS menu bar monitor for CPU, memory and disk, with alerts and a terminal dashboard.
What sets it apart is a 7-day history of **which apps** caused each spike.

This document shows how it is built and how the parts fit. The reasons are numbered decisions in
[DECISIONS.md](DECISIONS.md) (`D-014`), the rules that never change are in [PRINCIPLES.md](PRINCIPLES.md),
and every command, setting, default and file is in [guides/usage.md](guides/usage.md).

## 1. Overview

```
Stat Collector (spike-log daemon; optionally started at login by launchd)
  Monitor thread, every sample
    Collector (psutil, ps, sysctl) ──► Snapshot
      ├─► alert Engine ──► alert card or notification
      ├─► every history interval: history row ──► Store (SQLite)
      ├─► hourly prune, daily cleanup
      └─► Guard: slow down, or stop and restart
  Main thread ──► menu bar title and dropdown
  Watchdog thread ──► stops a stalled process

Dashboard (Textual, only while open)
  Live tab ──► its own Collector
  History, Alerts, Stat Collector tabs ──► Store, read-only
  Settings tab ──► config.toml ──► reloaded by the Stat Collector
```

| Process | Role | Started by |
|---|---|---|
| **Stat Collector** (`spike-log daemon`) | Samples, alerts, records history, shows the menu bar item | launchd at login, `spike-log start`, or the dashboard's Stat Collector tab |
| **Dashboard** (`spike-log`) | Viewer and settings editor | The user, in a terminal |

Each works without the other.

### 1.1 How it works, in brief

- One background process samples the Mac every few seconds, checks the alert rules, updates the menu
  bar and writes a history row: system figures plus the busiest apps.
- An app's helper processes count as the app (D-009). System processes count too, and CPU no process
  accounts for is shown as **(kernel & short-lived)** (D-005).
- Memory per app is its footprint, as Activity Monitor shows (D-003); disk free is what Finder shows
  (D-006).
- An alert fires when a value stays past its threshold, then waits a cooldown. It shows as a card that
  stays until dismissed, or for a set time (D-023, D-050).
- Each sustained breach is stored as a **spike** with the apps on top at its peak.
- spike-log watches its own use and steps back, or restarts, if it gets heavy (D-047).

## 2. Technology

| Part | Choice |
|---|---|
| Language | Python, with a small bash launcher |
| Dashboard | Textual, textual-plotext for charts |
| Menu bar and alert cards | rumps and PyObjC (AppKit) |
| Metrics | psutil, `/bin/ps`, `sysctl` |
| Storage | SQLite in WAL mode |
| Config | TOML |
| Environment | uv |
| Platform | macOS only |

No server, Docker or root.

## 3. Source layout

```
src/spike_log/
  cli.py              subcommands
  daemon.py           the Stat Collector: Monitor (everything but UI), menu bar item, headless loop
  guard.py            limits on spike-log itself: slow down, stop, watchdog
  collector.py        Snapshot of CPU, memory, disks and per-app usage
  apps.py             process → app name
  mempressure.py      memory pressure
  thermal.py          macOS thermal state
  alerts.py           alert rules and spikes (pure logic)
  leak.py             finds apps whose memory keeps growing (pure logic)
  forecast.py         disk-full forecast and its wording
  cards.py            alert cards
  notify.py           notifications
  store.py            SQLite history
  config.py           settings, their limits, reload
  control.py          start, stop, status, start at login
  doctor.py           `spike-log doctor`: read-only health checks
  selfusage.py        spike-log's own CPU and memory
  proccontrol.py      Quit / Force Quit on request
  paths.py            file locations
  tui/                dashboard: one module per tab, app history screen, quit dialog
tests/                pytest suite
scripts/              version, changelog, lint, release bot setup
Formula/spike-log.rb  Homebrew formula
docs/                 principles, this file, decisions, guides
.claude/skills/       general working rules
```

## 3a. Distribution

| Method | For |
|---|---|
| **Homebrew** | Normal use |
| **git checkout + `install.sh`** | Development |

- The repository is its own Homebrew tap; the formula installs the last released version (D-036, D-044).
- Homebrew's wrapper gives launchd a path that survives upgrades (D-035).
- Start at login is spike-log's own, not `brew services`.
- CI gives every merge a version and releases only when asked (D-039):
  [guides/releasing.md](guides/releasing.md).
- CI checks every pull request; the Homebrew install check runs when packaging changes and before a
  release (D-037, D-038): [guides/development.md](guides/development.md).
- Code carries no comments (D-001) and passes ruff (D-002).

## 4. The background process

### 4.1 One process, three threads

The collector, alert engine, history writer and menu bar item are one process, so one sampling pass
feeds them all.

| Thread | Does |
|---|---|
| Monitor | Samples, evaluates alerts, writes history |
| Main | Only draws the menu bar and alert cards (D-015) |
| Watchdog | Stops the process if either of the others stops responding (D-047) |

`spike-log daemon --headless` runs the same Monitor without the menu bar. A lock file keeps it to one
copy (D-019).

### 4.2 Running it

Start at login is optional: the dashboard's Stat Collector tab or `spike-log install-agent`. The LaunchAgent
restarts spike-log after a crash, not after Quit (D-022). Stop closes open spikes and exits (D-018, D-021).

### 4.3 Sampling

A live sample feeds the menu bar and the alerts. A history row sums up the live samples in its window
(D-027). Old rows are deleted hourly, and the file is compacted daily (D-026).

### 4.4 Per-app attribution

- Processes are grouped by app bundle (D-009); spike-log's own show as "spike-log".
- CPU per app is from CPU-time deltas and can pass 100% (D-004); system CPU is 0–100% (D-008).
- Other users' processes are read through `/bin/ps` (D-003), and can be turned off.
- CPU no process accounts for is **(kernel & short-lived)** (D-005).

### 4.5 Alerts

- A rule fires when a value stays past its threshold for its duration, then waits a cooldown (D-012).
- The alert is shown first and stored second (D-014).
- The rules are pure logic, tested without I/O (D-013).
- Muted alerts (paused from the menu, or snoozed) are not shown or stored, but spikes are still recorded;
  the mutes are pure logic in `mutes.py` and saved to `mutes.json` (D-058).
- A burst of alerts is shown as one "More alerts" (D-047).
- The thermal rule alerts while macOS is throttling, naming the state and the top apps (D-059).
- An app whose memory keeps growing for hours is found from the history database every 10 minutes, not
  every sample, and goes through the same path (D-060).
- The disk forecast rule alerts when a volume would be full in a few hours at the rate of the last hour; the
  Stat Collector works it out from the history table every 5 minutes, and Disk free stays a separate rule
  (D-061).

### 4.6 Spikes

A spike opens when a rule's duration is met, records the apps on top at its peak, and closes once the
value stays back below (D-010). Sleep ends it (D-011).

A rule switched off in Settings (`enabled = false`) is left out of the checks, so it raises no alerts and
opens no spikes; its open spike closes the way a spike of a vanished app does. Pause and Show alerts off
only suppress the notification; their spikes are still recorded. The memory-pressure option is part of the
Memory rule and does nothing while Memory is off.

### 4.7 Menu bar

Title `C 23% M 61%`. The dropdown shows memory, disks, top apps, recent alerts and spike-log's own use,
with Pause alerts, Open dashboard, Edit config and Quit.

### 4.8 Config reload

The daemon reloads `config.toml` when it changes, within one sample. A bad value is ignored with a log
line, and the default kept (D-028).

## 5. Data model (SQLite)

One file in WAL mode. The daemon writes; the dashboard reads, and writes only its Quit records (D-024).

| Table | One row per |
|---|---|
| `samples` | history row: CPU, memory, swap, pressure |
| `disk_samples` | history row × volume |
| `app_samples` | history row × top app |
| `app_usage` | history row × active app (D-027) |
| `spikes` | spike, with the apps at its peak |
| `alerts` | alert shown |
| `self_samples` | history row: spike-log's own use (D-017) |
| `process_actions` | Quit / Force Quit from the dashboard |
| `meta` | setting, such as the last cleanup |

- The schema version is in `PRAGMA user_version`; a dashboard reads older files (D-024).
- Only the daemon closes leftover spikes and repairs the file (D-025).
- If the file fails while running (full, deleted, damaged, can't open), alerts keep working and history
  continues in a new file (D-048).

## 6. The dashboard

| Tab | Shows |
|---|---|
| **Live** | Gauges, disks, every app by CPU or memory (D-042), filtered by name (D-057) |
| **History** | Yesterday's spike count and main app (D-062), CPU and memory chart over 1h, 24h or 7d, spikes, app rankings (whole or per hour or day, D-056), both filtered by name (D-057), spike-log itself (D-032) |
| **Alerts** | Alerts and quits of the last 7 days |
| **Settings** | Every rule and setting, and the apps ignored by alerts (D-058), checked before saving (D-028) |
| **Stat Collector** | Status, Start / Stop, start at login, spike-log's own use |

Enter on an app opens its own history screen. **?** lists the keys that work where you are, read from the
bindings (D-063). Tabs refresh only while visible (D-029), and tables keep
the reader's place (D-030). Names from other programs and disks show exactly as written (D-055).

### 6.1 Quitting apps

**Kill-it** (`k`) quits an app only when you ask, after a confirmation (P2).

- Never automatic.
- Confirm first, with Cancel focused (D-033, D-034).
- Asks the app to quit as ⌘Q does; Force Quit is offered only after that, and confirmed again.
- Acts on the whole app, and only on your own processes.
- Never touches system UI processes, spike-log itself, the "(kernel & short-lived)" row, or the
  terminal the dashboard runs in.
- Checks each process is still the same one before each signal.
- Every quit is recorded and shown in the Alerts tab.

## 7. spike-log's own footprint

spike-log must not cause the spikes it reports (P1): about half a percent of one core and 45 MB
([README](../README.md#evidence)).

- One call per process per sample (D-003, D-007).
- The menu bar draws only what changed (D-015); dashboard tabs work only while visible (D-029).
- It runs as low-priority work (D-016).
- It records its own use, shown in History › spike-log itself and the Stat Collector tab (D-017).
- It guards itself while running: slows down when its CPU is high, and stops and restarts after too
  much CPU, too much memory or a stall; a third stop within an hour stays stopped (D-047).

## 8. Logging and files

Only start and stop, alerts, spikes, config reloads, cleanups, warnings and errors are logged;
per-sample detail needs `SPIKE_LOG_DEBUG=1`. Where the log, history and settings live:
[guides/usage.md](guides/usage.md#files).

## 9. Testing

A pytest suite of unit tests and Textual pilot tests. It never touches the real Mac (P6, D-040) and
waits for the state it checks (D-041). Running it: [guides/development.md](guides/development.md).

## 10. Known limitations

- Banners, used headless or with cards off, show as coming from "Script Editor"; cards ignore Focus.
- `kernel_task`, and processes that start and end between two samples, count only under
  **(kernel & short-lived)**.
- System processes read through `ps` show resident memory, not footprint.
- Apps below the recording limits read as idle; idle and not running look the same. The memory growth
  alert cannot see them either (D-060).
- Seeing system processes depends on `/bin/ps` staying setuid root.
