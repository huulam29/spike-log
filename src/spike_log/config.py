"""Configuration: dataclasses with defaults, TOML load/save, and mtime-based reload."""
from __future__ import annotations

import logging
import math
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import tomli_w

from . import paths

log = logging.getLogger(__name__)


@dataclass
class Rule:
    """One alert rule: value > threshold sustained for `duration` seconds."""

    enabled: bool = True
    threshold: float = 0.0
    duration: int = 30
    cooldown: int = 600


@dataclass
class Sampling:
    live_interval: int = 5
    history_interval: int = 30
    retention_days: int = 7
    top_n: int = 5
    app_min_cpu: float = 0.5
    app_min_mem_mb: int = 50
    system_processes: bool = True


@dataclass
class Alerts:
    notifications: bool = True
    keep_on_screen: bool = True
    card_seconds: int = 0
    cpu: Rule = field(default_factory=lambda: Rule(threshold=85, duration=30))
    memory: Rule = field(default_factory=lambda: Rule(threshold=90, duration=30))
    memory_pressure_critical: bool = True
    disk_free: Rule = field(default_factory=lambda: Rule(threshold=10, duration=0, cooldown=3600))
    disk_forecast: Rule = field(default_factory=lambda: Rule(threshold=6, duration=3600, cooldown=3600))
    app_cpu: Rule = field(default_factory=lambda: Rule(threshold=80, duration=120))
    app_memory_gb: Rule = field(default_factory=lambda: Rule(threshold=4, duration=30))
    thermal: Rule = field(default_factory=lambda: Rule(threshold=2, duration=30, cooldown=900))
    leak: Rule = field(default_factory=lambda: Rule(threshold=300, duration=10800, cooldown=21600))
    ignore_apps: list[str] = field(default_factory=list)


@dataclass
class Config:
    sampling: Sampling = field(default_factory=Sampling)
    alerts: Alerts = field(default_factory=Alerts)

    def to_dict(self) -> dict:
        return asdict(self)


RULE_NAMES = ("cpu", "memory", "disk_free", "disk_forecast", "app_cpu", "app_memory_gb", "thermal", "leak")


LIMITS: dict[str, tuple[float, float, type]] = {
    "sampling.live_interval": (1, 3600, int),
    "sampling.history_interval": (5, 86400, int),
    "sampling.retention_days": (1, 366, int),
    "sampling.top_n": (1, 50, int),
    "sampling.app_min_cpu": (0, 10_000, float),
    "sampling.app_min_mem_mb": (0, 1_000_000, int),
    "alerts.cpu.threshold": (0, 100, float),
    "alerts.memory.threshold": (0, 100, float),
    "alerts.disk_free.threshold": (0, 100, float),
    "alerts.disk_forecast.threshold": (0, 720, float),
    "alerts.disk_forecast.duration": (1800, 86400, int),
    "alerts.app_cpu.threshold": (0, 100_000, float),
    "alerts.app_memory_gb.threshold": (0, 100_000, float),
    "alerts.thermal.threshold": (1, 3, int),
    "alerts.leak.threshold": (1, 100_000, float),
    "alerts.leak.duration": (7200, 86400, int),
    "alerts.card_seconds": (0, 86400, int),
    "duration": (0, 86400, int),
    "cooldown": (0, 30 * 86400, int),
}

MAX_NAMES = 200
MAX_NAME_LENGTH = 200

LABELS = {
    "live_interval": "Live sample interval", "history_interval": "History interval",
    "retention_days": "Keep history (days)", "top_n": "Apps stored per record",
    "app_min_cpu": "App history CPU limit", "app_min_mem_mb": "App history memory limit",
    "card_seconds": "Card closes after (s)", "threshold": "threshold", "duration": "'For (s)'", "cooldown": "cooldown",
}


def check(path: str, val) -> tuple[object, str | None]:
    """Validate one number. Returns (value converted to the right type, None) or (None, reason)."""
    lim = LIMITS.get(path) or LIMITS.get(path.rsplit(".", 1)[-1])
    if lim is None:
        return val, None
    lo, hi, kind = lim
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None, "is not a number"
    if kind is int:
        if val != int(val):
            return None, "must be a whole number"
        val = int(val)
    else:
        val = float(val)
    if not lo <= val <= hi:
        return None, f"must be between {lo:g} and {hi:g}"
    return val, None


def clean_names(val, path: str = "list") -> list[str] | None:
    """A list of names with blanks, non-strings, overlong names and repeats dropped; None when unusable."""
    if not isinstance(val, list):
        log.warning("Config %s = %r ignored: must be a list of names", path, val if len(str(val)) < 80 else "...")
        return None
    if len(val) > MAX_NAMES:
        log.warning("Config %s ignored: %d names, at most %d allowed", path, len(val), MAX_NAMES)
        return None
    out: list[str] = []
    dropped = 0
    for item in val:
        if not isinstance(item, str) or not item.strip() or len(item) > MAX_NAME_LENGTH or item in out:
            dropped += 1
            continue
        out.append(item)
    if dropped:
        log.warning("Config %s: %d blank, repeated, too long or non-text entries dropped", path, dropped)
    return out


def _merge(dc_obj, data: dict, prefix: str = ""):
    """Overlay `data` onto `dc_obj`, ignoring unknown keys, bad types and out-of-range numbers."""
    for f in fields(dc_obj):
        if f.name not in data:
            continue
        cur = getattr(dc_obj, f.name)
        val = data[f.name]
        path = f"{prefix}{f.name}"
        if hasattr(cur, "__dataclass_fields__"):
            if isinstance(val, dict):
                _merge(cur, val, path + ".")
        elif isinstance(cur, bool):
            if isinstance(val, bool):
                setattr(dc_obj, f.name, val)
            else:
                log.warning("Config %s = %r ignored: must be true or false", path, val)
        elif isinstance(cur, (int, float)):
            ok, why = check(path, val)
            if why is None:
                setattr(dc_obj, f.name, ok)
            else:
                log.warning("Config %s = %r ignored (%s); using %r", path, val, why, cur)
        elif isinstance(cur, list):
            names = clean_names(val, path)
            if names is not None:
                setattr(dc_obj, f.name, names)
    return dc_obj


def errors(cfg: Config) -> list[str]:
    """Problems with a config built in code (the Settings tab), as readable messages."""
    out = []

    def walk(obj, prefix):
        for f in fields(obj):
            v = getattr(obj, f.name)
            path = f"{prefix}{f.name}"
            if hasattr(v, "__dataclass_fields__"):
                walk(v, path + ".")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                _, why = check(path, v)
                if why:
                    parts = path.split(".")
                    what = LABELS.get(parts[-1], parts[-1])
                    if parts[0] == "alerts" and len(parts) == 3:
                        what = f"{parts[1]} rule {what}"
                    out.append(f"{what} {why}")

    walk(cfg, "")
    return out


def load(path: Path | None = None) -> Config:
    path = path or paths.config_file()
    cfg = Config()
    if path.exists():
        try:
            with path.open("rb") as fh:
                _merge(cfg, tomllib.load(fh))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            log.error("Could not read %s, using defaults: %s", path, exc)
    return cfg


def save(cfg: Config, path: Path | None = None) -> None:
    path = path or paths.config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(tomli_w.dumps(cfg.to_dict()).encode())
    tmp.replace(path)


def ignore_app(name: str, path: Path | None = None) -> bool:
    """Add `name` to alerts.ignore_apps in the file; False, with a log line, when it can't be added."""
    path = path or paths.config_file()
    if not name.strip() or len(name) > MAX_NAME_LENGTH:
        log.warning("Not ignoring %r: not a usable app name", name[:MAX_NAME_LENGTH])
        return False
    if path.exists():
        try:
            with path.open("rb") as fh:
                tomllib.load(fh)
        except (tomllib.TOMLDecodeError, OSError) as exc:
            log.error("Not changing %s, it cannot be read: %s", path, exc)
            return False
    cfg = load(path)
    if name in cfg.alerts.ignore_apps:
        return True
    if len(cfg.alerts.ignore_apps) >= MAX_NAMES:
        log.warning("Not ignoring %r: the list already has %d apps", name, MAX_NAMES)
        return False
    cfg.alerts.ignore_apps.append(name)
    save(cfg, path)
    log.info("Alerts for %r are off (alerts.ignore_apps)", name)
    return True


def ensure_exists(path: Path | None = None) -> Path:
    path = path or paths.config_file()
    if not path.exists():
        save(Config(), path)
    return path


class Watcher:
    """Reloads the config when the file's mtime changes."""

    def __init__(self, path: Path | None = None):
        self.path = path or paths.config_file()
        self._mtime = self._stat()
        self.config = load(self.path)

    def _stat(self) -> float:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0

    def poll(self) -> bool:
        m = self._stat()
        if m != self._mtime:
            self._mtime = m
            self.config = load(self.path)
            log.info("Config reloaded from %s", self.path)
            return True
        return False
