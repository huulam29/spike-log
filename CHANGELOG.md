# Changelog

All notable changes to spike-log are recorded here, newest first.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

Add entries under **Unreleased**; CI moves them into the next version's section after the merge.
Versions and releases: docs/guides/releasing.md.

## [Unreleased]

### Added

- **Pause alerts** has For 15 minutes and Until tomorrow, next to For 1 hour, Until resumed and Resume. The
  menu shows when the pause ends, `spike-log status` shows it too, and a pause now lasts through a restart.
  Spikes are still recorded while paused, and a rule still over its limit alerts as soon as the pause ends.
- **Snooze on alert cards**: a Snooze pull-down on each card stops that rule's alerts for that volume or app
  for 15 minutes or 1 hour, and survives a restart.
- **Mute an app from its alert card**: a per-app card's pull-down also stops alerts for that app for 1 hour,
  or for good (`alerts.ignore_apps`, listed with Remove in the Settings tab). History still records the app, and
  CPU, memory and disk alerts still fire.
- **Thermal alerts.** spike-log now alerts when macOS slows the Mac down to stay cool (thermal state
  serious by default, adjustable), naming the state and the apps using the most CPU. It is **on by default for
  everyone after the upgrade**; change the level or turn it off in Settings (Thermal row).
- **Memory growth alert**: an alert when one app's memory keeps growing for hours (by default 300 MB
  over 3 h), such as "Safari: memory grew from 1.2 GB to 2.8 GB over 3 h". A jump that stays flat, a
  rise and fall, or a restarted app does not alert. It has its own row in Settings and its spikes open
  the app's history. Apps below the history recording limits are not seen.
- **Disk-full forecast**: an alert such as "At this rate, Macintosh HD is full in about 3 h (12.4 GB free,
  falling 4 GB/h)", from how fast free space fell over the last hour. It stays quiet for short writes,
  macOS freeing space and one big drop that stopped. Set it in Settings (Disk forecast); it can fire
  together with Disk free.
- The History tab opens with a line for yesterday, such as "Yesterday: 4 spikes, mostly Chrome", or "no spikes"
  or "no data" when spike-log was not recording.
- Press **?** in the dashboard to list the keys that work on the tab you are on, or on an app's history
  screen; **?** or **Esc** closes the list. The footer shows the hint.
- `spike-log doctor` checks the login item, `/bin/ps`, the history database and the Command Line Tools,
  names a fix for each problem, and changes nothing.

### Changed

- In the Settings tab, "Also alert on critical memory pressure" is greyed out while the Memory rule is off,
  and the rule table fits an 80-column terminal.

## [0.5.3] - 2026-12-15

### Changed

- Filter the Live and History tabs by app name (#28)

## [0.5.2] - 2026-12-15

### Added

- The History tab can aggregate each app per hour or per day: press **a** or pick **Aggregate** to see,
  for every app and hour or day, how often it was in the top apps, the spikes that named it, and its peak
  and average CPU and memory.
- **Filter apps by name** in the dashboard's Live and History tabs: press **/**, type part of a name, and
  only matching apps, spikes and rankings are shown; **Esc** shows everything again.

## [0.5.1] - 2026-12-15

### Security

- The dashboard shows app, process and disk names exactly as written, square brackets included, so a
  crafted name, such as another user's program or a downloaded disk image, can't close the dashboard or
  change what the Quit dialog lists.

### Fixed

- The Settings tab's "is not a number" message appears for any input, square brackets included.

## [0.5.0] - 2026-12-14

### Changed

- The menu bar menu's last item reads **Quit Stat Collector**: it stops the Stat Collector and leaves the
  dashboard open.

### Fixed

- Release notes list every version since the last release, so features from versions that were never
  released on their own (such as 0.4.1's alert card timing) appear in them.
- The upgrade command in the usage guide names the formula in full, so copies installed before Homebrew
  required trust upgrade too: `brew update && brew upgrade huulam29/spike-log/spike-log`.

## [0.4.4] - 2026-12-14

### Fixed

- An alert card set to close itself waits while the pointer is over it and starts its time again when
  the pointer leaves, so it can't close while you read it.
- An alert card set to close itself also closes while the spike-log menu is open, instead of waiting for
  the menu to close.

## [0.4.3] - 2026-12-14

### Changed

- The part of spike-log that runs in the background, samples, alerts and records history is now called
  the **Stat Collector**: the dashboard's Menu bar tab is the Stat Collector tab, and `spike-log status`
  and the command help use the name.

## [0.4.2] - 2026-12-14

### Fixed

- The menu bar app no longer shows a Python icon in the Dock when installed with Homebrew, so quitting
  that icon can't stop spike-log by mistake.

## [0.4.1] - 2026-12-14

### Added

- Alert cards can close themselves after 15 s, 30 s, 1 min or 5 min: set "On-screen alerts stay" in the
  dashboard's Settings tab. By default they still stay until you dismiss them.

### Changed

- Homebrew install is two commands: `brew install huulam29/spike-log/spike-log` trusts the formula
  itself, so the separate `brew trust` step is gone.

## [0.4.0] - 2026-12-13

### Fixed

- The dashboard opens when the history file is damaged, showing empty history and a notice;
  `spike-log status` and `spike-log cleanup` say the file is damaged instead of crashing.

## [0.3.6] - 2026-12-12

### Changed

- Docs examples move out of AGENTS.md (#18)

## [0.3.5] - 2026-12-12

### Changed

- Docs for people stay an overview; ARCHITECTURE.md rewritten (#17)

## [0.3.4] - 2026-12-12

### Added

- **spike-log guards itself:** it slows down, then restarts, if it uses too much CPU or memory or stops
  responding. `spike-log status` shows the last time.
- A burst of alerts shows as one "More alerts" card; every alert is still recorded.

### Fixed

- The menu bar app no longer slowly grows in memory.
- Samples stay evenly spaced after a slow one.
- A history database that stops working is logged once, and again when it works.
- A history database deleted, moved or damaged while spike-log runs is replaced at once.
- spike-log starts, and alerts, even when its history database can't be opened.

## [0.3.3] - 2026-12-11

### Removed

- The automatic move from the old name: installs still on it are no longer moved over by themselves.
  The GitHub repository is now `huulam29/spike-log`; the old address redirects.

## [0.3.2] - 2026-12-11

### Changed

- The documentation is reorganised: a short README, and details in `docs/` (principles, architecture,
  decisions, and guides for usage, development and releasing).

## [0.3.1] - 2026-12-11

### Fixed

- Homebrew install instructions: current Homebrew installs only trusted formulae from other taps, so
  `brew tap` and `brew install` alone failed. The README now adds `brew trust --formula` for spike-log.

## [0.3.0] - 2026-12-11

### Changed

- **SysStat is now spike-log.** The name `sysstat` is taken in Homebrew and on PyPI, so the app could not
  be published under it. The command is now `spike-log`, and the Homebrew formula is `spike-log`.
- Your settings, history, logs and start-at-login setting move over by themselves the first time you
  run `spike-log`; `brew upgrade` replaces `sysstat` with `spike-log`.
- The README now explains what spike-log is for: catching what slowed your Mac down, after the fact.

## [0.2.4] - 2026-12-11

### Added

- Alert cards have an × close button at the top right, as macOS banners do, besides Dismiss.

## [0.2.3] - 2026-12-11

### Changed

- Live tab: Owner column, and r to hide or show root's apps (#9)

## [0.2.2] - 2026-12-11

### Added

- Live tab: an Owner column shows the user each app's processes run as (an app with processes
  under two users gets a row for each), and `r` hides or shows the apps that run as root.
- DECISIONS.md: the reasons behind the code, numbered so the code can point to them. The code no longer
  carries explanatory comments; the lint check (`scripts/lint.sh`, and CI) fails on new ones, allowing only
  tool pragmas and short references such as `# D-014`.
- `--help` for `install.sh`, `uninstall.sh`, `scripts/bump-version.sh` and `scripts/setup-release-bot.sh`;
  an unknown option now prints the usage instead of being ignored.

## [0.2.1] - 2026-12-11

### Added

- Kill an app from the dashboard: press `k` ("Kill-it") on an app in the Live tab, or use the
  **Kill-it** button (or `k`) on the app's history screen, which Enter opens.
  spike-log confirms first (Cancel is the default), asks the app to quit as ⌘Q does, and offers
  Force Quit only if it is still running 5 seconds later. It never quits anything on its own.
- Apps that can't be quit are refused with the reason: the desktop and session (loginwindow,
  WindowServer, Dock, Finder, menu bar), spike-log itself, the terminal running the dashboard, and
  other users' (system) processes.
- Each Quit and Force Quit is saved in the history and listed in the Alerts tab ("You: quit").
- Live tab: the column the app table is sorted by is marked with ▼ in its header ("CPU % ▼" or
  "Memory ▼"); `s` switches it.

- Lint rules (ruff, configured in `pyproject.toml`), checked by CI on every pull request: likely bugs,
  security checks, outdated syntax, import order and more. It replaces pyflakes.

### Changed

- Every merge to main gets a version: the next patch version, unless the pull request chose one with
  `scripts/bump-version.sh minor` (or `major`, or an exact version). CI moves the Unreleased entries into
  that version's section and commits it.
- Releasing is separate and only on request: label the pull request `release`, or run the CI workflow
  with "release" ticked. CI then tags the version, publishes the GitHub release, points the Homebrew
  formula at it and checks `brew install`. `scripts/release.sh` is gone.
- The Homebrew formula installs the released version's git tag, so it needs no checksum.
- CI's Homebrew install check runs on pull requests only when packaging files change (formula,
  `pyproject.toml`, `uv.lock`, launcher, entry points), before every release (which waits for it), weekly
  and on demand. Plain merges no longer wait for it, so a slow Apple Silicon runner queue can't hold up
  versioning.

### Fixed

- CI's tests no longer fail waiting for a runner: they run on Intel macOS, as GitHub's Apple Silicon
  runners were short of capacity. Apple Silicon is tested weekly and on demand by a separate workflow.
  The Homebrew install check stays on Apple Silicon, where Homebrew still has prebuilt packages (on
  Intel it would compile Rust and LLVM). Runs on main are no longer cancelled by the next push.
- Quit-dialog and Live tab tests no longer fail at random on slower machines.

## [0.2.0] - 2026-12-11

### Added

- System processes (WindowServer, Spotlight, Time Machine and others owned by root or other users)
  are measured through `/bin/ps`, so their CPU and memory show up in Live, History and alerts. Can be
  turned off in Settings ("Also measure system processes").
- CPU that no process accounts for (kernel work, processes that start and end between samples) is
  shown as "(kernel & short-lived)" instead of being left out.
- Alerts stay on screen until dismissed: the menu bar app shows each alert as a card at the top
  right (with "Open dashboard" and "Dismiss"), instead of a banner that vanished after a few seconds.
  A repeat of the same alert updates its card. Settings › "Keep alerts on screen until dismissed"
  switches back to banners.
- Database schema version (`PRAGMA user_version`).
- The version is shown in the dashboard header, in the menu bar menu and by `spike-log status`, along
  with the running menu bar app's version, so you can tell when it needs a restart after an upgrade.

### Changed

- Memory per app is the physical footprint, as in Activity Monitor, instead of summed RSS.
- Disk free is the available space Finder shows; network volumes are not checked.
- Sampling, alerts and database writes run on a background thread; the menu bar only redraws.
- A spike ends after 10 s below its threshold, so one dip no longer splits it into two spikes.
- The launchd agent waits 30 s between restarts if it keeps failing at start-up.

### Fixed

- Disk free on APFS: the boot volume showed the sealed system volume's usage, so a nearly full
  disk read as mostly free and the low-disk alert could not fire.
- Processes that started between two samples counted 0% CPU in their first sample.
- Out-of-range settings (a 0 s interval, 0 days of retention, NaN or fractional values) are ignored
  with a log line instead of causing a busy loop, deleted history or failed writes.
- A spike open when the Mac went to sleep no longer stretches across the sleep.
- A database error no longer stops the alert notification, and a failed spike write is retried.
- A damaged history database is set aside and a new one started, instead of a crash loop.
- `spike-log cleanup` no longer closes the running daemon's open spikes.
- SIGTERM stops the menu bar app at once (it waited for the next timer).
- The daemon no longer refuses to start when `spike-log status` or the dashboard checks the lock at the
  same moment.
- History tab: Details at a zoomed-out point show the apps of the peak that is drawn; the cursor,
  the selected spike and the scroll position stay put when the data refreshes. The Alerts tab and an
  app's spike list keep their place too, and the Live table's selection follows the app.
- Settings checks the same ranges as the config loader, and reloads values edited in the file.

## [0.1.0] - 2026-12-11

### Added

- Menu bar app showing CPU and memory use (`C 23% M 61%`), with disk free, top apps, recent alerts,
  pause alerts and "Open dashboard" in its menu.
- Collector sampling CPU, memory (with memory pressure and swap) and disk free per volume every 5 s,
  with processes grouped under their parent `.app`.
- 7-day history in SQLite, written every 30 s: system usage, top apps by CPU and memory, and every
  active app's usage.
- Alerts through Notification Center when a threshold is crossed for a set time, with a cooldown:
  system CPU, memory, memory pressure, disk free, and per-app CPU and memory.
- Spike records naming the apps responsible for each threshold breach.
- Terminal dashboard (Textual) with Live, History, Alerts, Settings and Menu bar tabs.
- History tab: CPU and memory charts with a cursor, spike list, app rankings, and spike-log's own usage.
- Per-app history: press Enter on an app in Live or History to see its usage and spikes over
  1 hour to 7 days.
- Settings in `~/.config/spike-log/config.toml`, editable from the dashboard and reloaded without a restart.
- Menu bar tab to start and stop the menu bar app and turn start at login on or off (launchd agent).
- spike-log records its own CPU and memory use, so it can be checked if it ever contributes to a spike.
- Daily database cleanup: pruning past the retention period and compacting.
- Install with Homebrew (`brew tap huulam29/spike-log https://github.com/huulam29/spike-log`), or from a
  git checkout with `install.sh`.
- `spike-log --version`.
- CI: tests and lint on macOS, shell script checks, dependency vulnerability audit, and a full
  Homebrew install check; Dependabot updates.

[Unreleased]: https://github.com/huulam29/spike-log/compare/v0.5.3...HEAD
[0.5.3]: https://github.com/huulam29/spike-log/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/huulam29/spike-log/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/huulam29/spike-log/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/huulam29/spike-log/compare/v0.4.4...v0.5.0
[0.4.4]: https://github.com/huulam29/spike-log/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/huulam29/spike-log/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/huulam29/spike-log/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/huulam29/spike-log/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/huulam29/spike-log/compare/v0.3.6...v0.4.0
[0.3.6]: https://github.com/huulam29/spike-log/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/huulam29/spike-log/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/huulam29/spike-log/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/huulam29/spike-log/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/huulam29/spike-log/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/huulam29/spike-log/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/huulam29/spike-log/compare/v0.2.4...v0.3.0
[0.2.4]: https://github.com/huulam29/spike-log/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/huulam29/spike-log/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/huulam29/spike-log/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/huulam29/spike-log/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/huulam29/spike-log/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/huulam29/spike-log/releases/tag/v0.1.0
