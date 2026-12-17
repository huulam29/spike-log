# Using spike-log

Everything the [README](../../README.md) leaves out: every command, key and file.

## Commands

| Command | What it does |
|---|---|
| `spike-log` | Open the dashboard |
| `spike-log start` / `stop` | Start or stop the Stat Collector |
| `spike-log status` | Version, whether the Stat Collector runs, start at login, the last self-stop, file locations |
| `spike-log daemon` | Run the collector + menu bar in the foreground (`--headless` for no menu bar) |
| `spike-log install-agent` / `uninstall-agent` | Turn start at login on / off |
| `spike-log config` | Print the config file path |
| `spike-log cleanup` | Delete expired history and compact the database now; it also runs daily |
| `spike-log doctor` | Check the login item, `/bin/ps`, the history and the Command Line Tools; exits 1 if a check fails |

## Dashboard

| Tab | Shows |
|---|---|
| **Live** | Gauges, disks, every app by CPU or memory, one row per app and user |
| **History** | CPU and memory over 1h, 24h or 7d; the top apps at any moment; spikes; app rankings, whole or per hour or day |
| **Alerts** | Alerts and quits of the last 7 days |
| **Settings** | Every rule and setting, checked before saving |
| **Stat Collector** | Whether the Stat Collector runs, Start / Stop, start at login, spike-log's own use |

| Key | Where | Does |
|---|---|---|
| **1**-**5** | Anywhere | Switch tab |
| **q** | Anywhere | Quit the dashboard |
| **s** | Live | Sort by CPU or memory |
| **r** | Live | Hide or show the apps that run as root |
| **a** | History | Aggregate the app rankings: off, per hour, per day (also the Aggregate picker) |
| **Enter** | An app in Live, a History ranking, a per-app spike | Open that app's history: 1h to 7d, averages, peaks, its spikes |
| **Esc** | An app's history | Go back |
| **←** / **→**, with shift ×10 | History chart | Move the time cursor; Details shows the top apps then |
| **k** | Live, an app's history | Kill-it: quit the app, after you confirm |
| **/** | Live, History | Filter apps: type part of a name, any case; Enter goes back to the table |
| **Esc** | Live, History, with a filter set | Clear the filter |

The filter narrows Live's app table, and History's spikes and app rankings (Aggregate on or off), to apps
whose name contains the text. Each tab keeps its own filter; History's charts always show the whole Mac.

Opening the dashboard never starts the Stat Collector.

## Quit an app

1. Press **k** on the app, in the Live table or on its history screen.
2. Check the processes listed and confirm; Cancel is the default.
3. The app is asked to quit, as with ⌘Q, and may ask to save.
4. Still running after 5 s: choose **Force Quit** to end it at once. Unsaved work is lost.

Refused: desktop and system processes, spike-log itself, the terminal running the dashboard, and other
users' processes. Every quit is listed in the Alerts tab. spike-log never quits anything on its own.

## Menu bar

The title shows `C 23% M 61%`. The menu has disk space, top apps, recent alerts, Pause alerts, Open
dashboard, Edit config, spike-log's own use and Quit.

## Files

| Path | Contents |
|---|---|
| `~/.config/spike-log/config.toml` | Settings (reloaded automatically by the agent) |
| `~/Library/Application Support/spike-log/history.db` (+ `-wal`, `-shm`) | SQLite history, pruned to 7 days |
| `~/Library/Application Support/spike-log/daemon.lock` | Keeps the Stat Collector to one copy; holds its PID |
| `~/Library/Application Support/spike-log/guard.json` | When and why spike-log last stopped itself |
| `~/Library/Logs/spike-log/` | `spike-log.log` (errors, alerts, state changes; `SPIKE_LOG_DEBUG=1` for more), launchd's `stdout.log` / `stderr.log`, `stall-threads.txt` after a stall |
| `~/Library/LaunchAgents/com.spike-log.agent.plist` | Only while start at login is on |
| `~/.local/bin/spike-log` | Link to the launcher, git checkout installs only |

## Defaults

Every value below can be changed in the dashboard's Settings tab or in `config.toml`.

| Sampling | Default |
|---|---|
| Live sample: menu bar and alerts | every 5 s |
| History row | every 30 s |
| History kept | 7 days |
| Top apps per history row | 5 by CPU, 5 by memory |
| Per-app history records an app from | 0.5% CPU or 50 MB of memory |

| Alert rule | Default |
|---|---|
| CPU total | > 85% for 30 s |
| Memory used | > 90% for 30 s, or memory pressure critical |
| Disk free, per volume | < 10%, at once, 1 h cooldown |
| One app's CPU | > 80% for 2 min |
| One app's memory | > 4 GB for 30 s |

Cooldown, unless listed: 10 min.

| Alert cards | Default |
|---|---|
| Card stays on screen | Until dismissed; or 15 s, 30 s, 1 min, 5 min (`alerts.card_seconds`, 0 = until dismissed); the time waits while the pointer is over the card and starts again when it leaves |

## When spike-log uses too much itself

| spike-log itself | It |
|---|---|
| Uses more than 5% CPU for a minute | Samples up to 8× less often until it is light again; the menu says so |
| Still over 5% at 8× less often, over 200 MB of memory, or not responding for 5 minutes | Stops, notifies you and starts again |
| Stops for the third time within an hour | Stays stopped: run `spike-log start` |
| Has more than 5 alerts in a minute | Shows the rest as one "More alerts"; all stay in Recent alerts and the Alerts tab |

`spike-log status` and the Stat Collector tab show the last stop for a week. After a stall,
`stall-threads.txt` in the log folder shows where it hung.

If the history database can't be written, alerts keep working. A deleted file is replaced, and a damaged
one is moved aside as `history.db.damaged-<time>`. Until the Stat Collector has done that, the dashboard
shows empty history with a notice, and `status` and `cleanup` say the file is damaged.

## Doctor

`spike-log doctor` prints one line per check, a fix under each `warn` or `fail`, and a summary. Exit code
0 means nothing failed (warnings are fine); 1 means at least one check failed. It only reads: it changes
nothing, starts nothing and uses no network, so it can't tell whether a newer Command Line Tools exists.

| Check | `ok` | `warn` / `fail` |
|---|---|---|
| Agent | The login item starts the current launcher and launchd has it loaded (no login item is `info`) | `fail`: its program is gone or not executable, as after a Homebrew upgrade; `warn`: another launcher, or not loaded |
| System processes | `/bin/ps` is owned by root with the setuid bit | `warn`: system processes can't be read (`info` if `sampling.system_processes` is off) |
| History | Quick check passes; size and write-ahead log size shown | `fail`: damaged; `warn`: busy, from a newer version, or no new sample while the Stat Collector runs (`info`: no history yet) |
| Command Line Tools | `xcode-select -p` names a folder with git | `fail`: run `xcode-select --install` |

## Versions

`spike-log --version`, `spike-log status`, the dashboard's header and the bottom of the menu bar menu
show the version. `spike-log status` and the Stat Collector tab say when the running Stat Collector is older than
the installed one: restart it with `spike-log stop && spike-log start`.

## Install with Homebrew

```bash
brew tap huulam29/spike-log https://github.com/huulam29/spike-log
brew install huulam29/spike-log/spike-log
```

- Needs current Command Line Tools: Software Update, or `xcode-select --install`.

- Upgrade: `brew update && brew upgrade huulam29/spike-log/spike-log`, then `spike-log stop && spike-log start`.
- Homebrew does not start the Stat Collector: run `spike-log start`, and `spike-log install-agent` to
  start it at login.

## Install from a git checkout

```bash
./install.sh            # venv via uv, `spike-log` in ~/.local/bin, menu bar agent at login
./install.sh --no-agent # skip the agent
```

Needs [uv](https://docs.astral.sh/uv/) (`brew install uv`). Use Homebrew or a git checkout, not both.

## Uninstall

Homebrew: `spike-log stop && spike-log uninstall-agent`, then `brew uninstall spike-log`. Settings and
history stay in `~/.config/spike-log` and `~/Library/Application Support/spike-log` until you delete them.

Git checkout:

```bash
./uninstall.sh          # keeps config and history
./uninstall.sh --purge  # deletes them too
```

How spike-log measures, alerts and stays light: [ARCHITECTURE.md](../ARCHITECTURE.md) §1 and §7.
