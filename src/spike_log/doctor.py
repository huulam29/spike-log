"""`spike-log doctor`: read-only health checks that name a fix for each problem (D-064)."""
from __future__ import annotations

import os
import plistlib
import sqlite3
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from . import config as config_mod
from . import control, paths, store

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
PS_PATH = Path("/bin/ps")
SUBPROCESS_TIMEOUT = 5
BUSY_TIMEOUT = 0.5
STALE_INTERVALS = 24
MIN_STALE_SECONDS = 120

Result = tuple[str, str, str]
PERMISSIONS = "check the permissions of the data folder"


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, check=False, timeout=SUBPROCESS_TIMEOUT)


def _stat(path: Path) -> os.stat_result:
    return os.stat(path)


def _mb(size: int) -> str:
    return f"{size / 2**20:.1f} MB"


def _sampling_off() -> bool:
    return not config_mod.load().sampling.system_processes


def check_agent() -> Result:
    plist = paths.agent_plist()
    if not plist.exists():
        return INFO, "start at login is off", ""
    install = "run `spike-log install-agent` to write it again"
    try:
        with plist.open("rb") as fh:
            program = Path(plistlib.load(fh)["ProgramArguments"][0])
    except (OSError, plistlib.InvalidFileException, KeyError, IndexError, TypeError, ValueError) as exc:
        return FAIL, f"the login item {plist} can't be read ({exc})", install
    if not program.exists():
        return FAIL, f"the login item starts {program}, which is gone (a Homebrew upgrade can leave this)", install
    if not os.access(program, os.X_OK):
        return FAIL, f"the login item starts {program}, which is not executable", install
    if program != paths.launcher():
        return WARN, f"the login item starts {program}, not the current launcher {paths.launcher()}", install
    try:
        loaded = _run(["launchctl", "print", control._target()]).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return WARN, "can't ask launchd whether the login item is loaded", f"run `launchctl print {control._target()}`"
    if not loaded:
        return WARN, "the login item exists but launchd has not loaded it", "run `spike-log install-agent`"
    return OK, f"the login item starts {program} and launchd has it loaded", ""


def check_ps() -> Result:
    try:
        info = _stat(PS_PATH)
        setuid_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISUID)
    except OSError:
        setuid_root = False
    if setuid_root:
        return OK, f"{PS_PATH} is setuid root, so system processes can be read", ""
    if _sampling_off():
        return INFO, f"{PS_PATH} is not setuid root; system processes are off (sampling.system_processes)", ""
    return (
        WARN,
        f"{PS_PATH} is not setuid root, so spike-log can't read system processes such as WindowServer",
        "update macOS, or turn off sampling.system_processes in Settings",
    )


def _unused_wal_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            header = fh.read(20)
    except OSError:
        return False
    in_wal_mode = len(header) == 20 and header[18] == 2 and header[19] == 2
    return in_wal_mode and not Path(f"{path}-wal").exists() and not Path(f"{path}-shm").exists()


def _read_only_connection(path: Path) -> sqlite3.Connection:
    mode = "mode=ro&immutable=1" if _unused_wal_file(path) else "mode=ro"
    return sqlite3.connect(f"file:{quote(str(path))}?{mode}", uri=True, timeout=BUSY_TIMEOUT)


def _is_busy(exc: sqlite3.Error) -> bool:
    return getattr(exc, "sqlite_errorname", "") in ("SQLITE_BUSY", "SQLITE_LOCKED") or "locked" in str(exc)


def _sizes(path: Path) -> str:
    wal = Path(f"{path}-wal")
    wal_size = wal.stat().st_size if wal.exists() else 0
    return f"{_mb(path.stat().st_size)}, write-ahead log {_mb(wal_size)}"


def _newest_sample(db: sqlite3.Connection) -> float | None:
    try:
        row = db.execute("SELECT MAX(ts) FROM samples").fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def check_database() -> Result:
    path = paths.db_file()
    if not path.exists():
        return INFO, "no history yet", ""
    damaged = (
        FAIL,
        f"{path} is damaged",
        "the Stat Collector sets it aside and starts a new one while it runs: `spike-log start`",
    )
    busy = (WARN, "the history is busy right now", "try again in a moment")
    try:
        db = _read_only_connection(path)
    except sqlite3.Error as exc:
        return busy if _is_busy(exc) else (FAIL, f"the history can't be opened ({exc})", PERMISSIONS)
    try:
        problems = [row[0] for row in db.execute("PRAGMA quick_check").fetchall()]
        if problems != ["ok"]:
            return damaged
        version = db.execute("PRAGMA user_version").fetchone()[0]
        newest = _newest_sample(db)
    except sqlite3.Error as exc:
        if store.is_damaged(exc):
            return damaged
        if _is_busy(exc):
            return busy
        return FAIL, f"the history can't be read ({exc})", PERMISSIONS
    finally:
        db.close()
    sizes = _sizes(path)
    if version > store.SCHEMA_VERSION:
        return (
            WARN,
            f"the history is from a newer spike-log (schema {version}, this one reads {store.SCHEMA_VERSION}); {sizes}",
            "update spike-log, so the Stat Collector and the dashboard read the same version",
        )
    if control.is_running() and newest is not None:
        age = time.time() - newest
        limit = max(MIN_STALE_SECONDS, STALE_INTERVALS * config_mod.load().sampling.live_interval)
        if age > limit:
            return (
                WARN,
                f"the newest sample is {int(age // 60)} min old although the Stat Collector runs; {sizes}",
                "run `spike-log stop` and `spike-log start`, then read the log folder if it happens again",
            )
    return OK, f"the history is healthy; {sizes}", ""


def check_command_line_tools() -> Result:
    fix = "run `xcode-select --install`"
    try:
        res = _run(["xcode-select", "-p"])
    except (OSError, subprocess.SubprocessError):
        return FAIL, "`xcode-select -p` can't be run", fix
    folder = Path(res.stdout.strip())
    if res.returncode != 0 or not res.stdout.strip():
        return FAIL, "the Command Line Tools are not installed", fix
    if not folder.is_dir():
        return FAIL, f"xcode-select points at {folder}, which does not exist", fix
    if not (folder / "usr" / "bin" / "git").exists():
        return FAIL, f"there is no git in {folder}", fix
    return OK, f"the Command Line Tools are in {folder} (newer versions are not checked: that needs the network)", ""


CHECKS: list[tuple[str, Callable[[], Result]]] = [
    ("Agent", check_agent),
    ("System processes", check_ps),
    ("History", check_database),
    ("Command Line Tools", check_command_line_tools),
]


def run_checks() -> list[tuple[str, Result]]:
    results = []
    for name, check in CHECKS:
        try:
            result = check()
        except Exception as exc:
            result = (FAIL, f"the check itself failed ({type(exc).__name__}: {exc})", "report this as a bug")
        results.append((name, result))
    return results


def run() -> int:
    results = run_checks()
    for name, (status, message, fix) in results:
        print(f"{status:<4}  {name}: {message}")
        if fix and status in (WARN, FAIL):
            print(f"      Fix: {fix}")
    counts = {s: sum(1 for _, r in results if r[0] == s) for s in (OK, WARN, FAIL, INFO)}
    print(f"{len(results)} checks: {counts[OK]} ok, {counts[WARN]} warn, {counts[FAIL]} fail, {counts[INFO]} info")
    return 1 if counts[FAIL] else 0
