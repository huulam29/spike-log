"""Command line entry point: `spike-log <command>`, see `spike-log --help`."""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time

from . import config as config_mod
from . import control, guard, paths
from . import mutes as mutes_mod

DAMAGED_HINT = "the Stat Collector sets it aside and starts a new one while it runs"


def _run(result: tuple[bool, str]) -> int:
    ok, msg = result
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def status() -> int:
    from . import __version__

    st = control.status()
    print(f"Version:  {__version__}")
    if st.running:
        ver = st.version or "before 0.2.0"
        stale = "" if ver == __version__ else " (restart it to run this version: `spike-log stop`, `spike-log start`)"
        print(f"Stat Collector: running (pid {st.pid}, version {ver}){stale}")
    else:
        print("Stat Collector: stopped (start it with `spike-log start` or from the dashboard's Stat Collector tab)")
    print(f"Start at login: {'on' if st.login_enabled else 'off'}")
    now = time.time()
    until = mutes_mod.load(now).paused_until(now)
    if until is not None:
        print(f"Alerts: paused until {mutes_mod.describe_until(until, now)}")
    trip = guard.last_trip_line()
    if trip:
        print(trip)
    print(f"Config:   {paths.config_file()}")
    print(f"History:  {paths.db_file()}")
    print(f"Logs:     {paths.log_dir()}")
    if paths.db_file().exists():
        from .store import Store

        db = Store(readonly=True)
        if db.damaged:
            db.close()
            print(f"Records:  can't be read, the file is damaged ({DAMAGED_HINT})")
            return 0
        latest = db.latest_sample_ts()
        n = db.db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        db.close()
        if latest:
            print(f"Records:  {n}, last {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(latest))}")
    return 0


def cleanup() -> int:
    from .store import Store, is_damaged

    cfg = config_mod.load()
    try:
        st = Store()
    except sqlite3.DatabaseError as exc:
        if not is_damaged(exc):
            raise
        print(f"History can't be cleaned up: {paths.db_file()} is damaged ({DAMAGED_HINT}).", file=sys.stderr)
        return 1
    res = st.cleanup(cfg.sampling.retention_days)
    st.close()
    print(f"Removed history older than {cfg.sampling.retention_days} days. "
          f"Database: {res['before'] / 2**20:.1f} MB -> {res['after'] / 2**20:.1f} MB"
          + ("" if res["vacuumed"] else " (not compacted: it is in use; try again with the dashboard closed)"))
    return 0


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    ap = argparse.ArgumentParser(prog="spike-log", description="macOS system monitor")
    ap.add_argument("--version", action="version", version=f"spike-log {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tui", help="open the dashboard (default)")
    sub.add_parser("start", help="start the Stat Collector if it is not running")
    sub.add_parser("stop", help="stop the Stat Collector")
    d = sub.add_parser("daemon", help="run the Stat Collector in the foreground")
    d.add_argument("--headless", action="store_true", help="no menu bar, just collect and alert")
    d.add_argument("--log-file", action="store_true", help="log to ~/Library/Logs/spike-log instead of stderr")
    sub.add_parser("install-agent", help="start the Stat Collector at login (and start it now)")
    sub.add_parser("uninstall-agent", help="don't start the Stat Collector at login")
    sub.add_parser("status", help="show whether the Stat Collector runs, and file locations")
    sub.add_parser("config", help="print the config file path (creates it with defaults)")
    sub.add_parser("cleanup", help="delete expired history and compact the database now (also runs daily)")
    sub.add_parser("doctor", help="check the login item, /bin/ps, the history and the Command Line Tools (read-only, "
                   "no network)")
    args = ap.parse_args(argv)

    if args.cmd in (None, "tui"):
        from .tui.app import run

        return run()
    if args.cmd == "start":
        return _run(control.start())
    if args.cmd == "stop":
        return _run(control.stop())
    if args.cmd == "daemon":
        from . import daemon

        return daemon.run_headless() if args.headless else daemon.run_menubar(to_file=args.log_file)
    if args.cmd == "install-agent":
        return _run(control.enable_login())
    if args.cmd == "uninstall-agent":
        return _run(control.disable_login())
    if args.cmd == "status":
        return status()
    if args.cmd == "cleanup":
        return cleanup()
    if args.cmd == "doctor":
        from . import doctor

        return doctor.run()
    if args.cmd == "config":
        print(config_mod.ensure_exists())
        return 0
    return 2
