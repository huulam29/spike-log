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
| **History** | A line for yesterday (spikes and the app most often named, D-062); CPU and memory over 1h, 24h or 7d; the top apps at any moment; spikes; app rankings, whole or per hour or day |
| **Alerts** | Alerts and quits of the last 7 days |
| **Settings** | Every rule and setting, and the ignored apps, checked before saving |
| **Stat Collector** | Whether the Stat Collector runs, Start / Stop, start at login, spike-log's own use |

| Key | Where | Does |
|---|---|---|
| **1**-**5** | Anywhere | Switch tab |
| **q** | Anywhere | Quit the dashboard |
| **?** | Live, History, Alerts, Settings, Stat Collector, an app's history | List the keys that work here; **?** or Esc closes the list |
| **s** | Live | Sort by CPU or memory |
| **r** | Live | Hide or show the apps that run as root |
| **r** | History | Reload |
| **a** | History | Aggregate the app rankings: off, per hour, per day (also the Aggregate picker) |
| **Enter** | An app in Live, a History ranking, a per-app spike | Open that app's history: 1h to 7d, averages, peaks, its spikes |
| **Esc** / **q** | An app's history | Go back |
| **←** / **→**, with shift ×10 | History chart | Move the time cursor; Details shows the top apps then |
| **k** | Live, an app's history | Kill-it: quit the app, after you confirm |
| **/** | Live, History | Filter apps: type part of a name, any case; Enter goes back to the table |
| **Esc** | Live, History, with a filter set | Clear the filter |

The filter narrows Live's app table, and History's spikes and app rankings (Aggregate on or off), to apps
whose name contains the text. Each tab keeps its own filter; History's charts and yesterday's line always show the whole Mac.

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

**Pause alerts** offers For 15 minutes, For 1 hour, Until tomorrow (the next midnight), Until resumed and
Resume. While paused the title ends with ⏸ and the item reads "Paused until 14:05". Nothing is shown or
listed in the Alerts tab, but History still records spikes. When the pause ends, a rule still over its
limit alerts on the next sample. A pause survives a restart, and `spike-log status` shows it.
## Files

| Path | Contents |
|---|---|
| `~/.config/spike-log/config.toml` | Settings (reloaded automatically by the agent) |
| `~/Library/Application Support/spike-log/history.db` (+ `-wal`, `-shm`) | SQLite history, pruned to 7 days |
| `~/Library/Application Support/spike-log/daemon.lock` | Keeps the Stat Collector to one copy; holds its PID |
| `~/Library/Application Support/spike-log/guard.json` | When and why spike-log last stopped itself |
| `~/Library/Application Support/spike-log/mutes.json` | Alert pause and other mutes that have not ended |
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
| Disk full forecast, per volume | full in under 6 h at the rate of the last hour, 1 h cooldown |
| One app's CPU | > 80% for 2 min |
| One app's memory | > 4 GB for 30 s |
| Thermal | macOS state at or above 2 (serious) for 30 s, 15 min cooldown |
| One app's memory keeps growing | > 300 MB over 3 h, 6 h cooldown |

Cooldown, unless listed: 10 min.

| Silencing from a card | How |
|---|---|
| One rule and scope | **Snooze** on any card, then "Snooze for 15 minutes" or "Snooze for 1 hour"; other rules, volumes and apps keep alerting, and a restart keeps it |
| One app, 1 hour | **Snooze**, then "Don't alert for <App> for 1 hour"; kept through a restart |
| One app, for good | **Snooze**, then "Never alert for <App>": adds it to `alerts.ignore_apps`; the Settings tab's Ignored apps lists them, Remove undoes it |

- Only per-app alerts go quiet. Spikes and history are still recorded, and CPU, memory and disk alerts
  still fire when the app is the top one. System cards offer only the two snoozes, and the "More alerts" card has no Snooze. Alerts shown as banners (**Keep alerts on screen** off) have no buttons, so no Snooze.
- `alerts.ignore_apps = ["Google Chrome"]` in `config.toml`: exact names, case and spaces included. Up to
  200 names of up to 200 characters; blanks and repeats are dropped, and a list that isn't one is ignored
  with a log line. Changes apply on the next sample. Reset to defaults empties it.

Each rule has an **Enabled** switch in the Settings tab (`enabled` in `config.toml`; every rule is on by
default, and Reset to defaults turns all back on). **Off** is not Pause: a rule that is off raises no
alerts and opens no spikes, so the History tab records nothing for it. Pause alerts and Show alerts off
only silence the notifications; spikes are still recorded. A spike still open when its rule is turned off
closes about 10 s later. "Also alert on critical memory pressure" belongs to the Memory rule and is greyed
out while Memory is off.

The thermal rule's threshold is the lowest state that alerts: 1 fair, 2 serious, 3 critical (`alerts.thermal.threshold`, 1 to 3). It is on after an upgrade; turn it off in Settings.

The memory growth rule (`alerts.leak`) reads the history database every 10 minutes. Its `duration` is the
hours to look at (2 h to 24 h, in seconds) and its `threshold` the growth in MB (1 to 100,000). It alerts
when memory rose slice by slice over the window and is still at its peak: a jump that stays flat, a
browser's rise and fall, and an app that restarted do not. It cannot see apps below the history recording
limits above, and a sleep longer than the window delays it until the window refills. It only alerts;
spike-log never quits anything on its own.

The disk forecast fits a line to the volume's free space over the last hour (`For (s)`, at least 30 min;
threshold 0 to 720 hours) and checks it every 5 minutes. It stays quiet when free space fell less than
1 GB, rose or jumped back (macOS freeing purgeable space), fell once and stopped, or the Mac slept inside
the window. It can fire together with Disk free; each has its own cooldown. Details: D-061.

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
