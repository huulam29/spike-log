import logging
import sqlite3
import time

from helpers import snap
from spike_log import config
from spike_log.alerts import Engine
from spike_log.daemon import Monitor
from spike_log.leak import BUCKET_SECONDS, MB, Leak, detect, find_leaks, fmt_memory

HOUR = 3600
WINDOW = 3 * HOUR
THRESHOLD = 300 * MB


def series(values, step=BUCKET_SECONDS, start=0.0):
    return [(start + i * step, int(v * MB)) for i, v in enumerate(values)]


def per_hour(fn, hours=3.0):
    n = int(hours * HOUR / BUCKET_SECONDS) + 1
    return series([fn(i * BUCKET_SECONDS / HOUR) for i in range(n)])


def test_steady_growth_is_a_leak():
    leak = detect(per_hour(lambda h: 1000 + 150 * h), WINDOW, THRESHOLD)
    assert leak == Leak(1000 * MB, 1450 * MB, 3.0)
    assert leak.growth == 450 * MB


def test_step_then_flat_is_not_a_leak():
    assert detect(per_hour(lambda h: 1000 if h < 0.5 else 3000), WINDOW, THRESHOLD) is None
    assert detect(per_hour(lambda h: 1000 if h < 1.5 else 3000), WINDOW, THRESHOLD) is None
    assert detect(per_hour(lambda h: 1000 if h < 2.7 else 3000), WINDOW, THRESHOLD) is None


def test_sawtooth_is_not_a_leak():
    saw = per_hour(lambda h: 1000 + 600 * (h % 1.0) + 100 * h)
    assert detect(saw, WINDOW, THRESHOLD) is None
    assert detect(per_hour(lambda h: 1000 + 500 * h - (400 if h > 2.5 else 0)), WINDOW, THRESHOLD) is None


def test_restart_drop_starts_the_window_again():
    rows = per_hour(lambda h: 2000 + 150 * h if h < 2 else 200 + 150 * (h - 2))
    assert detect(rows, WINDOW, THRESHOLD) is None


def test_growth_after_a_restart_is_found_once_the_window_has_filled():
    rows = series([2000, 100], start=-2 * BUCKET_SECONDS) + per_hour(lambda h: 100 + 150 * h)
    assert detect(rows, WINDOW, THRESHOLD) == Leak(100 * MB, 550 * MB, 3.0)


def test_sleep_gap_neither_counts_as_time_nor_resets():
    first = per_hour(lambda h: 1000 + 150 * h, hours=1.5)
    resume = first[-1][0] + 8 * HOUR
    second = series([1000 + 150 * (1.5 + i * BUCKET_SECONDS / HOUR) for i in range(1, 19)], start=resume)
    assert detect(first + second, WINDOW, THRESHOLD) is not None
    assert detect(second, WINDOW, THRESHOLD) is None, "not enough rows after the gap alone"


def test_too_few_rows():
    assert detect(per_hour(lambda h: 1000 + 150 * h)[::4], WINDOW, THRESHOLD) is None
    assert detect(series([1000]), WINDOW, THRESHOLD) is None
    assert detect(per_hour(lambda h: 1000 + 150 * h, hours=1.5), WINDOW, THRESHOLD) is None


def test_exactly_at_the_threshold():
    rows = per_hour(lambda h: 1000 + 300 * h / 3)
    assert detect(rows, WINDOW, THRESHOLD) is not None
    assert detect(rows, WINDOW, THRESHOLD + 2 * MB) is None


def test_window_shorter_than_a_slice_never_alerts():
    assert detect(per_hour(lambda h: 1000 + 150 * h), 600, THRESHOLD) is None


def rows_for(app, series_):
    return [(app, ts, rss) for ts, rss in series_]


def test_find_leaks_skips_quit_pseudo_and_own_apps():
    grow = per_hour(lambda h: 1000 + 150 * h)
    rows = rows_for("Safari", grow) + rows_for("Quit", grow) + rows_for("(kernel & short-lived)", grow)
    rows += rows_for("spike-log", grow) + rows_for("Zed", per_hour(lambda h: 1000))
    rows.sort(key=lambda r: (r[0], r[1]))
    now = grow[-1][0] + 60
    skip = {"(kernel & short-lived)", "spike-log"}
    assert set(find_leaks(rows, now, WINDOW, THRESHOLD, skip)) == {"Safari", "Quit"}
    later = grow[-1][0] + 2 * HOUR
    assert find_leaks(rows, later, WINDOW, THRESHOLD, skip) == {}


def test_find_leaks_keeps_the_biggest_few():
    rows = []
    for i in range(30):
        rows += rows_for(f"app{i:02d}", per_hour(lambda h, i=i: 1000 + (150 + i * 10) * h))
    found = find_leaks(rows, 3 * HOUR + 60, WINDOW, THRESHOLD, set())
    assert len(found) == 20 and "app29" in found and "app00" not in found


def test_memory_format():
    assert fmt_memory(1.2 * 1024**3) == "1.2 GB"
    assert fmt_memory(350 * MB) == "350 MB"


def test_engine_alerts_with_the_message_and_applies_the_cooldown():
    c = config.Config()
    e = Engine()
    s = snap(0)
    s.leaks = {"Safari": Leak(int(1.2 * 1024**3), int(2.8 * 1024**3), 3.0)}
    res = e.evaluate(s, c)
    assert [(a.rule, a.scope) for a in res.alerts] == [("app_leak", "Safari")]
    assert res.alerts[0].message == "Safari: memory grew from 1.2 GB to 2.8 GB over 3 h"
    assert round(res.alerts[0].value, 1) == 2.8
    assert [(x.action, x.rule) for x in res.spikes] == [("open", "app_leak")]
    s2 = snap(60)
    s2.leaks = s.leaks
    assert not e.evaluate(s2, c).alerts


def test_cooldown_holds_for_six_hours():
    c = config.Config()
    e = Engine()
    s = snap(0)
    s.leaks = {"Safari": Leak(MB * 1000, MB * 1500, 3.0)}
    assert e.evaluate(s, c).alerts
    for t in range(5, 6 * HOUR, 600):
        s = snap(t)
        s.leaks = {"Safari": Leak(MB * 1000, MB * 1500, 3.0)}
        assert not e.evaluate(s, c).alerts
    s = snap(6 * HOUR + 5)
    s.leaks = {"Safari": Leak(MB * 1000, MB * 1500, 3.0)}
    assert e.evaluate(s, c).alerts


def test_rule_off_and_leak_gone_close_the_spike():
    c = config.Config()
    e = Engine()
    s = snap(0)
    s.leaks = {"Safari": Leak(MB * 1000, MB * 1500, 3.0)}
    e.evaluate(s, c)
    c.alerts.leak.enabled = False
    s = snap(5)
    s.leaks = {"Safari": Leak(MB * 1000, MB * 1500, 3.0)}
    assert not e.evaluate(s, c).alerts
    res = e.evaluate(snap(20), c)
    assert [x.action for x in res.spikes] == ["close"]


def test_limits_reject_edge_values():
    for path, bad in (("alerts.leak.threshold", 0), ("alerts.leak.threshold", 1_000_000),
                      ("alerts.leak.duration", 0), ("alerts.leak.duration", 25 * HOUR)):
        val, why = config.check(path, bad)
        assert val is None and "must be between" in why
    assert config.check("alerts.leak.duration", 24 * HOUR)[1] is None
    c = config.Config()
    c.alerts.leak.duration = 0
    assert any("leak rule" in p for p in config.errors(c))


def _fill_usage(m, app, values, now):
    n = len(values)
    with m.store.db:
        m.store.db.executemany("INSERT INTO app_usage VALUES(?,?,?,?)",
                               [(now - (n - 1 - i) * 30, app, 1.0, int(v * MB)) for i, v in enumerate(values)])


def _leaking_values(hours=3.0, rate=150.0):
    n = int(hours * HOUR / 30) + 1
    return [1000 + rate * i * 30 / HOUR for i in range(n)]


def test_monitor_finds_a_leak_in_the_database_and_checks_every_ten_minutes(monkeypatch):
    m = Monitor()
    now = time.time()
    _fill_usage(m, "Safari", _leaking_values(), now)
    calls = []
    real = m.store.leak_rows
    monkeypatch.setattr(m.store, "leak_rows", lambda *a: calls.append(a) or real(*a))
    assert set(m._check_leaks(now)) == {"Safari"}
    for dt in (5, 300, 599):
        m._check_leaks(now + dt)
    assert len(calls) == 1
    m._check_leaks(now + 601)
    assert len(calls) == 2
    m.close()


def test_a_new_monitor_finds_the_leak_from_the_database_alone():
    m = Monitor()
    now = time.time()
    _fill_usage(m, "Safari", _leaking_values(), now)
    m.close()
    again = Monitor()
    assert set(again._check_leaks(now)) == {"Safari"}
    again.close()


def test_monitor_leaves_flat_apps_and_the_rule_off_alone():
    m = Monitor()
    now = time.time()
    _fill_usage(m, "Safari", _leaking_values(), now)
    _fill_usage(m, "Mail", [2000] * 361, now)
    _fill_usage(m, "spike-log", _leaking_values(), now)
    assert set(m._check_leaks(now)) == {"Safari"}
    m.watcher.config.alerts.leak.enabled = False
    assert m._check_leaks(now) == {}
    m.close()


def test_tick_hands_the_verdict_to_the_snapshot_and_the_engine():
    m = Monitor()
    now = time.time()
    _fill_usage(m, "Safari", _leaking_values(), now)
    snapshot = m.tick()
    assert set(snapshot.leaks) == {"Safari"}
    assert [(e.rule, e.scope) for e in m.engine.evaluate(snapshot, m.cfg).spikes] == [("app_leak", "Safari")]
    m.close()


def test_a_failing_database_gives_no_verdict_and_one_log_line(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    m = Monitor()

    def broken(*a):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(m.store, "leak_rows", broken)
    now = time.time()
    for i in range(5):
        assert m._check_leaks(now + i * 700) == {}
    errors = [r for r in caplog.records if r.levelname == "ERROR" and "keeps growing" in r.getMessage()]
    assert len(errors) == 1
    m.close()
