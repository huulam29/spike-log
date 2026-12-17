"""Which alerts are muted: a global pause, snoozed (rule, scope) pairs and muted apps (D-058)."""
from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from datetime import time as day_time

from . import paths

log = logging.getLogger(__name__)

FOREVER = float("inf")
Key = tuple[str, str]


def next_midnight(now: float) -> float:
    """The next local midnight after `now`, right on days when daylight saving starts or ends (D-058)."""
    local = datetime.fromtimestamp(now)
    return datetime.combine(local.date() + timedelta(days=1), day_time.min).timestamp()


def describe_until(until: float, now: float) -> str:
    """'14:05', 'Fri 00:00' for another day, or 'resumed' for a pause with no end."""
    if until == FOREVER:
        return "resumed"
    end = datetime.fromtimestamp(until)
    if end.date() == datetime.fromtimestamp(now).date():
        return end.strftime("%H:%M")
    return end.strftime("%a %H:%M")


class Mutes:
    """Pure and thread-safe: menu callbacks write, the monitor thread asks `is_muted` (D-015)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pause = 0.0
        self._snoozes: dict[Key, float] = {}
        self._apps: dict[str, float] = {}

    def pause(self, until: float) -> None:
        with self._lock:
            self._pause = until

    def pause_for(self, seconds: float, now: float) -> float:
        until = now + seconds
        self.pause(until)
        return until

    def pause_until_tomorrow(self, now: float) -> float:
        until = next_midnight(now)
        self.pause(until)
        return until

    def resume(self) -> None:
        self.pause(0.0)

    def paused_until(self, now: float) -> float | None:
        with self._lock:
            return self._pause if now < self._pause else None

    def paused(self, now: float) -> bool:
        return self.paused_until(now) is not None

    def snooze(self, rule: str, scope: str, until: float) -> None:
        with self._lock:
            self._snoozes[(rule, scope)] = until

    def unsnooze(self, rule: str, scope: str) -> None:
        with self._lock:
            self._snoozes.pop((rule, scope), None)

    def mute_app(self, app: str, until: float) -> None:
        with self._lock:
            self._apps[app] = until

    def unmute_app(self, app: str) -> None:
        with self._lock:
            self._apps.pop(app, None)

    def is_muted(self, rule: str, scope: str, now: float) -> bool:
        with self._lock:
            if now < self._pause or now < self._snoozes.get((rule, scope), 0.0):
                return True
            return rule.startswith("app_") and now < self._apps.get(scope, 0.0)

    def snoozes(self, now: float) -> dict[Key, float]:
        with self._lock:
            return {k: u for k, u in self._snoozes.items() if now < u}

    def muted_apps(self, now: float) -> dict[str, float]:
        with self._lock:
            return {a: u for a, u in self._apps.items() if now < u}

    def to_dict(self, now: float) -> dict:
        with self._lock:
            data: dict = {
                "snoozes": [{"rule": r, "scope": s, "until": _out(u)}
                            for (r, s), u in self._snoozes.items() if now < u],
                "apps": {a: _out(u) for a, u in self._apps.items() if now < u},
            }
            if now < self._pause:
                data["pause"] = _out(self._pause)
            return data

    @classmethod
    def from_dict(cls, data: dict, now: float) -> Mutes:
        mutes = cls()
        pause = _in(data["pause"]) if "pause" in data else 0.0
        mutes._pause = pause if now < pause else 0.0
        for s in data.get("snoozes", []):
            until = _in(s["until"])
            if now < until:
                mutes._snoozes[(str(s["rule"]), str(s["scope"]))] = until
        for app, raw in data.get("apps", {}).items():
            until = _in(raw)
            if now < until:
                mutes._apps[str(app)] = until
        return mutes


def _out(until: float) -> float | None:
    return None if until == FOREVER else until


def _in(raw) -> float:
    return FOREVER if raw is None else float(raw)


_save_lock = threading.Lock()


def mutes_file():
    return paths.mutes_file()


def load(now: float | None = None) -> Mutes:
    """Read the saved mutes, dropping the ended ones; a missing file is empty, a bad one is logged once."""
    now = time.time() if now is None else now
    try:
        raw = mutes_file().read_text()
    except FileNotFoundError:
        return Mutes()
    except OSError as exc:
        log.warning("Could not read %s, starting with no mutes: %s", mutes_file(), exc)
        return Mutes()
    try:
        return Mutes.from_dict(json.loads(raw), now)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("Ignoring %s, it is not valid (%s: %s)", mutes_file(), type(exc).__name__, exc)
        return Mutes()


def save(mutes: Mutes, now: float | None = None) -> None:
    """Write the mutes atomically so a crash never leaves half a file (D-058)."""
    now = time.time() if now is None else now
    with _save_lock:
        path = mutes_file()
        tmp = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(mutes.to_dict(now)))
            os.replace(tmp, path)
        except OSError as exc:
            log.error("Could not save the mutes to %s: %s", path, exc)
            with contextlib.suppress(OSError):
                tmp.unlink()
