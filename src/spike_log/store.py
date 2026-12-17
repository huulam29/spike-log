"""SQLite history store (WAL mode so the daemon writes while the TUI reads)."""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .collector import OTHER_APPS, Snapshot

log = logging.getLogger(__name__)
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples(
    ts REAL PRIMARY KEY, cpu REAL, mem_pct REAL, mem_used INTEGER, swap_used INTEGER, pressure INTEGER);
CREATE TABLE IF NOT EXISTS disk_samples(
    ts REAL, mount TEXT, label TEXT, pct_used REAL, free_bytes INTEGER);
CREATE INDEX IF NOT EXISTS disk_ts ON disk_samples(ts);
CREATE TABLE IF NOT EXISTS app_samples(
    ts REAL, app TEXT, cpu REAL, rss INTEGER, kind TEXT);
CREATE INDEX IF NOT EXISTS app_ts ON app_samples(ts);
CREATE INDEX IF NOT EXISTS app_name_ts ON app_samples(app, ts);
CREATE TABLE IF NOT EXISTS alerts(
    id INTEGER PRIMARY KEY, ts REAL, rule TEXT, scope TEXT, value REAL, threshold REAL, message TEXT);
CREATE INDEX IF NOT EXISTS alerts_ts ON alerts(ts);
CREATE TABLE IF NOT EXISTS spikes(
    id INTEGER PRIMARY KEY, rule TEXT, scope TEXT, start_ts REAL, end_ts REAL, peak REAL, top_apps TEXT);
CREATE INDEX IF NOT EXISTS spikes_start ON spikes(start_ts);
CREATE TABLE IF NOT EXISTS app_usage(
    ts REAL, app TEXT, cpu REAL, rss INTEGER);
CREATE INDEX IF NOT EXISTS app_usage_app_ts ON app_usage(app, ts);
CREATE INDEX IF NOT EXISTS app_usage_ts ON app_usage(ts);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS self_samples(
    ts REAL PRIMARY KEY, cpu REAL, rss INTEGER, total_cpu REAL, total_rss INTEGER);
"""
LIKE = r"LIKE :pat ESCAPE '\'"
APP_SPIKE = r"rule LIKE 'app\_%' ESCAPE '\'"
TOP_APP_NAMES = ("SELECT 1 FROM (SELECT json_extract(value, '$.app') AS name FROM json_each("
                 "CASE WHEN json_valid(top_apps) THEN top_apps ELSE '[]' END)) WHERE 1")


def like_pattern(text: str) -> str:
    """A LIKE pattern matching names that contain `text` literally (D-057)."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


PROCESS_ACTIONS = """
CREATE TABLE IF NOT EXISTS process_actions(
    id INTEGER PRIMARY KEY, ts REAL, app TEXT, action TEXT, pids TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS process_actions_ts ON process_actions(ts);
"""
SCHEMA += PROCESS_ACTIONS


@dataclass
class SelfSummary:
    """spike-log's own usage over a time range (from self_samples)."""

    rows: int
    avg_cpu: float
    peak_cpu: float
    peak_cpu_ts: float | None
    peak_rss: int
    peak_rss_ts: float | None
    peak_total_cpu: float


@dataclass
class Spike:
    id: int
    rule: str
    scope: str
    start_ts: float
    end_ts: float | None
    peak: float
    top_apps: list[dict]


@dataclass
class DaySummary:
    samples: int
    spikes: int
    main_app: str | None


class Store:
    """SQLite history; `owner` is the daemon, the one process that records (D-025)."""

    def __init__(self, path: Path | None = None, readonly: bool = False, owner: bool = False,
                 recover: bool = False):
        self.path = path or paths.db_file()
        self.damaged: str | None = None
        if readonly:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                Store(self.path).close()
            self._open_ro()
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._open_rw(check=recover)
            except sqlite3.OperationalError:
                raise
            except sqlite3.DatabaseError as exc:
                if not recover:
                    raise
                self._quarantine(exc)
                self._open_rw(check=False)
            if owner:
                self.db.execute("""UPDATE spikes SET end_ts=MAX(start_ts, COALESCE(
                                       (SELECT MAX(ts) FROM samples WHERE samples.ts>=spikes.start_ts), start_ts))
                                   WHERE end_ts IS NULL""")
                self.db.commit()
        self.db.row_factory = sqlite3.Row
        self._identity = self._file_identity()

    def _file_identity(self) -> tuple[int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return st.st_dev, st.st_ino

    def replaced(self) -> bool:
        """True if the file was deleted, moved or replaced since it was opened (D-048)."""
        return self._file_identity() != self._identity

    def _open_ro(self) -> None:
        """A damaged file reads as empty history; only the daemon replaces it (D-025, D-049)."""
        self.db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
        try:
            self.db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        except sqlite3.DatabaseError as exc:
            if not is_damaged(exc):
                raise
            self.db.close()
            self.damaged = str(exc)
            self.db = sqlite3.connect(":memory:", check_same_thread=False)
            self.db.executescript(SCHEMA)

    def _open_rw(self, check: bool) -> None:
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        try:
            if check:
                res = self.db.execute("PRAGMA quick_check").fetchone()[0]
                if res != "ok":
                    raise sqlite3.DatabaseError(f"integrity check failed: {res}")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            self._migrate()
            self.db.commit()
        except BaseException:
            self.db.close()
            raise

    def _migrate(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _quarantine(self, exc: Exception) -> None:
        quarantine(self.path, exc)

    def close(self) -> None:
        self.db.close()

    def add_snapshot(self, s: Snapshot, top_n: int, min_cpu: float = 0.5, min_rss: int = 50 * 1024**2) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",
                (s.ts, s.cpu, s.mem_percent, s.mem_used, s.swap_used, s.pressure),
            )
            self.db.executemany(
                "INSERT INTO disk_samples VALUES(?,?,?,?,?)",
                [(s.ts, d.mount, d.label, d.percent_used, d.free) for d in s.disks],
            )
            rows = [(s.ts, a.name, a.cpu, a.rss, "cpu") for a in s.top_cpu(top_n)]
            rows += [(s.ts, a.name, a.cpu, a.rss, "mem") for a in s.top_mem(top_n)]
            self.db.executemany("INSERT INTO app_samples VALUES(?,?,?,?,?)", rows)
            keep = {r[1] for r in rows}
            active = [a for a in s.apps if a.name in keep or a.cpu >= min_cpu or a.rss >= min_rss]
            self.db.executemany("INSERT INTO app_usage VALUES(?,?,?,?)",
                                [(s.ts, a.name, a.cpu, a.rss) for a in active])

    def add_self_sample(self, ts: float, cpu: float, rss: int, total_cpu: float, total_rss: int) -> None:
        """Store spike-log's own usage: the Stat Collector alone and all spike-log processes together."""
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO self_samples VALUES(?,?,?,?,?)",
                            (ts, cpu, rss, total_cpu, total_rss))

    def add_alert(self, ts: float, rule: str, scope: str, value: float, threshold: float, message: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO alerts(ts,rule,scope,value,threshold,message) VALUES(?,?,?,?,?,?)",
                (ts, rule, scope, value, threshold, message),
            )

    def open_spike(self, rule: str, scope: str, ts: float, value: float, top_apps: list[dict]) -> int:
        with self.db:
            cur = self.db.execute(
                "INSERT INTO spikes(rule,scope,start_ts,end_ts,peak,top_apps) VALUES(?,?,?,NULL,?,?)",
                (rule, scope, ts, value, json.dumps(top_apps)),
            )
        return int(cur.lastrowid)

    def update_spike(self, spike_id: int, value: float, top_apps: list[dict] | None) -> None:
        """Raise the peak; when it is a new peak, keep the apps that were on top at that moment."""
        with self.db:
            if top_apps is None:
                self.db.execute("UPDATE spikes SET peak=MAX(peak,?) WHERE id=?", (value, spike_id))
            else:
                self.db.execute(
                    "UPDATE spikes SET peak=?, top_apps=? WHERE id=? AND peak<?",
                    (value, json.dumps(top_apps), spike_id, value),
                )

    def close_spike(self, spike_id: int, ts: float) -> None:
        with self.db:
            self.db.execute("UPDATE spikes SET end_ts=? WHERE id=?", (ts, spike_id))

    def prune(self, retention_days: int, now: float | None = None) -> None:
        cutoff = (now or time.time()) - retention_days * 86400
        with self.db:
            for table, col in (("samples", "ts"), ("disk_samples", "ts"), ("app_samples", "ts"),
                               ("app_usage", "ts"), ("self_samples", "ts"),
                               ("alerts", "ts"), ("spikes", "start_ts"), ("process_actions", "ts")):
                self.db.execute(f"DELETE FROM {table} WHERE {col} < ?", (cutoff,))  # noqa: S608

    def samples(self, since: float) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM samples WHERE ts>=? ORDER BY ts", (since,)).fetchall()

    def disk_series(self, since: float) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT ts,label,pct_used,free_bytes FROM disk_samples WHERE ts>=? ORDER BY ts", (since,)
        ).fetchall()

    def disk_free_series(self, since: float) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT ts,label,free_bytes FROM disk_samples WHERE ts>=? ORDER BY ts", (since,)
        ).fetchall()

    def apps_at(self, ts: float) -> list[sqlite3.Row]:
        """Top apps recorded at the history tick closest to `ts`."""
        row = self.db.execute(
            "SELECT ts FROM samples ORDER BY ABS(ts-?) LIMIT 1", (ts,)
        ).fetchone()
        if row is None:
            return []
        return self.db.execute(
            "SELECT app,cpu,rss,kind FROM app_samples WHERE ts=? ORDER BY kind, cpu DESC, rss DESC", (row["ts"],)
        ).fetchall()

    def app_ranking(self, since: float, kind: str, match: str = "") -> list[sqlite3.Row]:
        """Per app: average and peak over ticks where it was in the top list, and how often it was there."""
        order = "peak_cpu" if kind == "cpu" else "peak_rss"
        named = f"AND app {LIKE}" if match else ""
        return self.db.execute(
            f"""SELECT app, COUNT(*) AS ticks, AVG(cpu) AS avg_cpu, MAX(cpu) AS peak_cpu,
                       AVG(rss) AS avg_rss, MAX(rss) AS peak_rss
                FROM app_samples WHERE ts>=:since AND kind=:kind {named}
                GROUP BY app ORDER BY {order} DESC LIMIT 30""",  # noqa: S608
            {"since": since, "kind": kind, "pat": like_pattern(match)},
        ).fetchall()

    def app_buckets(self, since: float, kind: str, bucket: int, utc_offset: int = 0,
                    limit: int = 1000, match: str = "") -> list[sqlite3.Row]:
        """Per app and local time bucket: top-list samples, spikes, peak and average (D-056)."""
        order = "peak_cpu" if kind == "cpu" else "peak_rss"
        named = f"AND app {LIKE}" if match else ""
        return self.db.execute(
            f"""WITH agg AS (
                    SELECT app, CAST((ts + :off) / :size AS INTEGER) * :size - :off AS bucket,
                           COUNT(*) AS samples, AVG(cpu) AS avg_cpu, MAX(cpu) AS peak_cpu,
                           AVG(rss) AS avg_rss, MAX(rss) AS peak_rss
                    FROM app_samples WHERE ts>=:since AND kind=:kind {named} GROUP BY app, bucket),
                spike_apps AS (
                    SELECT s.id, CAST((s.start_ts + :off) / :size AS INTEGER) * :size - :off AS bucket,
                           json_extract(j.value, '$.app') AS app
                    FROM spikes s, json_each(CASE WHEN json_valid(s.top_apps) THEN s.top_apps ELSE '[]' END) j
                    WHERE s.start_ts>=:since
                    UNION
                    SELECT id, CAST((start_ts + :off) / :size AS INTEGER) * :size - :off, scope
                    FROM spikes WHERE start_ts>=:since AND rule LIKE 'app\\_%' ESCAPE '\\'),
                spike_counts AS (
                    SELECT app, bucket, COUNT(DISTINCT id) AS spikes FROM spike_apps GROUP BY app, bucket)
                SELECT agg.*, COALESCE(spike_counts.spikes, 0) AS spikes
                FROM agg LEFT JOIN spike_counts USING (app, bucket)
                ORDER BY agg.bucket DESC, agg.{order} DESC LIMIT :limit""",  # noqa: S608
            {"since": since, "kind": kind, "size": bucket, "off": utc_offset, "limit": limit,
             "pat": like_pattern(match)},
        ).fetchall()

    def spikes(self, since: float, match: str = "") -> list[Spike]:
        """Spikes since `since`; with `match`, only those about or naming an app whose name contains it (D-057)."""
        named = f"AND ({APP_SPIKE} AND scope {LIKE} OR EXISTS ({TOP_APP_NAMES} AND name {LIKE}))" if match else ""
        rows = self.db.execute(
            f"SELECT * FROM spikes WHERE start_ts>=:since {named} ORDER BY start_ts DESC",  # noqa: S608
            {"since": since, "pat": like_pattern(match)},
        ).fetchall()
        return [
            Spike(r["id"], r["rule"], r["scope"], r["start_ts"], r["end_ts"], r["peak"],
                  json.loads(r["top_apps"] or "[]"))
            for r in rows
        ]

    def day_summary(self, start: float, end: float) -> DaySummary:
        """Samples and spikes that started in [start, end), and the app named first in the most spikes (D-062)."""
        rows = self.db.execute(
            """SELECT n.samples, s.rule, s.scope, s.peak, s.top_apps
               FROM (SELECT COUNT(*) AS samples FROM samples WHERE ts>=:start AND ts<:end) n
               LEFT JOIN spikes s ON s.start_ts>=:start AND s.start_ts<:end""",
            {"start": start, "end": end},
        ).fetchall()
        counts: dict[str, int] = {}
        peaks: dict[str, float] = {}
        spikes = 0
        for r in rows:
            if r["rule"] is None:
                continue
            spikes += 1
            app = _spike_app(r["rule"], r["scope"], r["top_apps"])
            if app is None:
                continue
            counts[app] = counts.get(app, 0) + 1
            peaks[app] = max(peaks.get(app, r["peak"]), r["peak"])
        main = min(counts, key=lambda a: (-counts[a], -peaks[a], a), default=None)
        return DaySummary(rows[0]["samples"], spikes, main)

    def alerts(self, since: float, limit: int = 500) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM alerts WHERE ts>=? ORDER BY ts DESC LIMIT ?", (since, limit)
        ).fetchall()

    def process_actions(self, since: float, limit: int = 500) -> list[sqlite3.Row]:
        try:
            return self.db.execute(
                "SELECT * FROM process_actions WHERE ts>=? ORDER BY ts DESC LIMIT ?", (since, limit)
            ).fetchall()
        except sqlite3.OperationalError:
            return []

    def self_series(self, since: float) -> list[sqlite3.Row]:
        try:
            return self.db.execute("SELECT * FROM self_samples WHERE ts>=? ORDER BY ts", (since,)).fetchall()
        except sqlite3.OperationalError:
            return []

    def self_summary(self, since: float) -> SelfSummary:
        empty = SelfSummary(0, 0.0, 0.0, None, 0, None, 0.0)
        try:
            agg = self.db.execute(
                "SELECT COUNT(*) n, AVG(cpu) a, MAX(total_cpu) t FROM self_samples WHERE ts>=?", (since,)
            ).fetchone()
            if not agg["n"]:
                return empty
            pc = self.db.execute(
                "SELECT ts, cpu FROM self_samples WHERE ts>=? ORDER BY cpu DESC LIMIT 1", (since,)).fetchone()
            pm = self.db.execute(
                "SELECT ts, rss FROM self_samples WHERE ts>=? ORDER BY rss DESC LIMIT 1", (since,)).fetchone()
        except sqlite3.OperationalError:
            return empty
        return SelfSummary(agg["n"], agg["a"], pc["cpu"], pc["ts"], pm["rss"], pm["ts"], agg["t"])

    def app_series(self, app: str, since: float) -> list[tuple[float, float, int]]:
        """(ts, cpu, rss) for one app at every history tick since `since`, zero when absent."""
        ticks = [r["ts"] for r in self.db.execute("SELECT ts FROM samples WHERE ts>=? ORDER BY ts", (since,))]
        try:
            found = self.db.execute(
                """SELECT ts, MAX(cpu) AS cpu, MAX(rss) AS rss FROM (
                       SELECT ts, cpu, rss FROM app_usage WHERE app=? AND ts>=?
                       UNION ALL SELECT ts, cpu, rss FROM app_samples WHERE app=? AND ts>=?)
                   GROUP BY ts""", (app, since, app, since)).fetchall()
        except sqlite3.OperationalError:
            found = self.db.execute(
                "SELECT ts, MAX(cpu) AS cpu, MAX(rss) AS rss FROM app_samples WHERE app=? AND ts>=? GROUP BY ts",
                (app, since)).fetchall()
        by_ts = {r["ts"]: (r["cpu"], r["rss"]) for r in found}
        return [(t, *by_ts.get(t, (0.0, 0))) for t in ticks]

    def leak_rows(self, since: float, bucket: int) -> list[tuple[str, float, int]]:
        """(app, bucket start, peak rss) per app per `bucket` seconds since `since`, for the leak detector."""
        rows = self.db.execute(
            """SELECT app, CAST(ts / ? AS INTEGER) * ? AS b, MAX(rss) FROM app_usage WHERE ts>=?
               GROUP BY app, b ORDER BY app, b""", (bucket, bucket, since)).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def app_spikes(self, app: str, since: float) -> list[Spike]:
        """Spikes about this app (per-app rules) or where it was among the top apps at the peak."""
        needle = f'"app": {json.dumps(app)}'
        rows = self.db.execute(
            """SELECT * FROM spikes WHERE start_ts>=? AND (scope=? OR instr(top_apps, ?) > 0)
               ORDER BY start_ts DESC""", (since, app, needle)).fetchall()
        return [
            Spike(r["id"], r["rule"], r["scope"], r["start_ts"], r["end_ts"], r["peak"],
                  json.loads(r["top_apps"] or "[]"))
            for r in rows
        ]

    def get_meta(self, key: str) -> str | None:
        try:
            row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return None
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    def cleanup(self, retention_days: int, now: float | None = None) -> dict:
        """Delete expired rows, compact the file and truncate the WAL; returns sizes before and after."""
        now = now or time.time()
        before = self._size()
        self.prune(retention_days, now)
        vacuumed = True
        try:
            self.db.execute("PRAGMA busy_timeout=5000")
            self.db.execute("VACUUM")
        except sqlite3.OperationalError:
            vacuumed = False
        with contextlib.suppress(sqlite3.OperationalError):
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.set_meta("last_cleanup", str(now))
        return {"before": before, "after": self._size(), "vacuumed": vacuumed}

    def _size(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            if p.exists():
                total += p.stat().st_size
        return total

    def latest_sample_ts(self) -> float | None:
        row = self.db.execute("SELECT MAX(ts) AS t FROM samples").fetchone()
        return row["t"] if row else None


def _spike_app(rule: str, scope: str, top_apps: str | None) -> str | None:
    if rule.startswith("app_"):
        name = scope
    else:
        try:
            first = json.loads(top_apps or "[]")[0]
            name = first["app"]
        except (ValueError, LookupError, TypeError):
            return None
    return name if isinstance(name, str) and name not in OTHER_APPS else None


def quarantine(path: Path, exc: Exception) -> None:
    """Move a damaged database and its WAL aside, so a new one can start in its place."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.rename(Path(f"{path}.damaged-{stamp}{suffix}"))
    log.error("History database %s is damaged (%s); moved it aside as %s.damaged-%s and started a "
              "new one", path, exc, path.name, stamp)


def is_damaged(exc: BaseException) -> bool:
    return getattr(exc, "sqlite_errorname", "") in ("SQLITE_CORRUPT", "SQLITE_NOTADB")


def record_process_action(path: Path, app: str, action: str, pids: list[int], result: str,
                          ts: float | None = None) -> None:
    """Record a Quit / Force Quit from the dashboard on a short write connection (D-024)."""
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.executescript(PROCESS_ACTIONS)
            db.execute("INSERT INTO process_actions(ts, app, action, pids, result) VALUES(?,?,?,?,?)",
                       (ts or time.time(), app, action, json.dumps(pids), result))
    finally:
        db.close()
