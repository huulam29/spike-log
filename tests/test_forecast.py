import pytest

from helpers import GB, snap
from spike_log import config
from spike_log.alerts import Engine, build_checks
from spike_log.collector import DiskUsage
from spike_log.config import Config
from spike_log.forecast import Forecast, forecast, forecasts_for, friendly_duration, hours_to_full, message

STEP = 30
WINDOW = 3600


def series(free_at, seconds=WINDOW, start=1_000_000.0, step=STEP):
    return [(start + t, int(free_at(t))) for t in range(0, seconds + 1, step)]


def test_steady_fall_gives_hours_to_full():
    pts = series(lambda t: 15 * GB - 3 * GB * t / 3600)
    assert hours_to_full(pts) == pytest.approx(15 / 3 - 1, rel=0.01)


def test_steady_fall_with_noise():
    pts = series(lambda t: 15 * GB - 3 * GB * t / 3600 + ((t * 7919) % 61 - 30) * 1e6)
    assert hours_to_full(pts) == pytest.approx(4, rel=0.05)


def test_flat_rising_and_tiny_fall_give_none():
    assert hours_to_full(series(lambda t: 50 * GB)) is None
    assert hours_to_full(series(lambda t: 50 * GB + GB * t / 3600)) is None
    assert hours_to_full(series(lambda t: 50 * GB - 0.5 * GB * t / 3600)) is None


def test_sawtooth_gives_none():
    pts = series(lambda t: 40 * GB - (5 * GB if (t // 1200) % 2 == 0 else 0) * (t % 1200) / 1200
                 if (t // 1200) % 2 == 0 else 40 * GB - 5 * GB * (1 - (t % 1200) / 1200))
    assert hours_to_full(pts) is None


def test_purge_jump_gives_none():
    pts = series(lambda t: 20 * GB - 3 * GB * t / 3600 + (10 * GB if t > 2400 else 0))
    assert hours_to_full(pts) is None


def test_one_big_drop_then_flat_gives_none():
    pts = series(lambda t: 40 * GB - (20 * GB if t > 600 else 0))
    assert hours_to_full(pts) is None
    assert hours_to_full(series(lambda t: 40 * GB - (20 * GB if t > 1800 else 0))) is None


def test_too_few_points_or_short_span_gives_none():
    assert hours_to_full([]) is None
    assert hours_to_full(series(lambda t: 15 * GB - 3 * GB * t / 3600, step=900)) is None
    assert hours_to_full(series(lambda t: 15 * GB - 3 * GB * t / 3600, seconds=900)) is None


def test_a_gap_restarts_the_series():
    early = series(lambda t: 30 * GB - 3 * GB * t / 3600, seconds=1800)
    late = series(lambda t: 20 * GB - 3 * GB * t / 3600, seconds=1200, start=1_000_000.0 + 20000)
    assert hours_to_full(early + late) is None
    late = series(lambda t: 20 * GB - 3 * GB * t / 3600, start=1_000_000.0 + 20000)
    assert hours_to_full(early + late) == pytest.approx(17 / 3, rel=0.01)


def test_zero_free_gives_none():
    assert hours_to_full(series(lambda t: max(0, 3 * GB - 3 * GB * t / 3600))) is None


def test_epoch_times_make_dst_irrelevant():
    start = 1_711_846_800.0
    pts = series(lambda t: 15 * GB - 3 * GB * t / 3600, start=start)
    assert hours_to_full(pts) == pytest.approx(4, rel=0.01)


@pytest.mark.parametrize(("minutes", "text"), [
    (1, "about 5 min"), (20, "about 20 min"), (22, "about 20 min"), (56, "about 55 min"), (59, "about 1 h"),
    (61, "about 1 h"), (100, "about 2 h"), (180, "about 3 h"), (2900, "about 2 days"),
    (60 * 24 * 10, "about 10 days"), (100_000, "more than 30 days"),
])
def test_friendly_duration(minutes, text):
    assert friendly_duration(minutes / 60) == text


def test_message_wording():
    found = Forecast(hours=3.2, free=int(12.4 * GB), bytes_per_hour=4 * GB)
    assert message("Macintosh HD", found) == (
        "At this rate, Macintosh HD is full in about 3 h (12.4 GB free, falling 4 GB/h)")
    assert "falling 12 GB/h" in message("X", Forecast(1.0, GB, 12.2 * GB))


def rows(**volumes):
    out = []
    for label, pts in volumes.items():
        out += [{"ts": t, "label": label.replace("_", " "), "free_bytes": f} for t, f in pts]
    return sorted(out, key=lambda r: r["ts"])


def test_one_forecast_per_container_and_ejected_volumes_skipped():
    pts = series(lambda t: 15 * GB - 3 * GB * t / 3600)
    data = rows(Macintosh_HD=pts, Data=pts, Ejected=pts)
    found = forecasts_for(data, ["Macintosh HD", "Data"], WINDOW, 90)
    assert list(found) == ["Macintosh HD"]


def snap_with(ts, found, label="Macintosh HD"):
    s = snap(ts)
    s.forecasts = found
    s.disks = [DiskUsage("/", label, 500 * GB, 250 * GB, 50.0)]
    return s


def test_engine_alerts_once_per_cooldown_and_names_the_volume():
    e, c = Engine(), Config()
    found = {"Macintosh HD": Forecast(3.0, 12 * GB, 4 * GB)}
    res = e.evaluate(snap_with(0, found), c)
    assert [(a.rule, a.scope) for a in res.alerts] == [("disk_forecast", "Macintosh HD")]
    assert "full in about 3 h" in res.alerts[0].message
    assert not e.evaluate(snap_with(300, found), c).alerts
    assert e.evaluate(snap_with(3600, found), c).alerts


def test_engine_skips_over_threshold_disabled_paused_and_ejected():
    c = Config()
    far = {"Macintosh HD": Forecast(7.0, 12 * GB, 1 * GB)}
    assert not Engine().evaluate(snap_with(0, far), c).alerts
    near = {"Macintosh HD": Forecast(3.0, 12 * GB, 4 * GB)}
    c.alerts.disk_forecast.enabled = False
    assert all(k.rule != "disk_forecast" for k in build_checks(snap_with(0, near), c))
    c.alerts.disk_forecast.enabled = True
    e = Engine()
    e.paused_until = float("inf")
    assert not e.evaluate(snap_with(0, near), c).alerts
    assert not Engine().evaluate(snap_with(0, near, label="Other"), c).alerts


def test_spike_keeps_first_value():
    e, c = Engine(), Config()
    e.evaluate(snap_with(0, {"Macintosh HD": Forecast(3.0, 12 * GB, 4 * GB)}), c)
    res = e.evaluate(snap_with(5, {"Macintosh HD": Forecast(1.0, 4 * GB, 4 * GB)}), c)
    assert [(s.action, s.new_peak) for s in res.spikes if s.rule == "disk_forecast"] == [("update", False)]


def test_label_with_markup_is_plain_text_in_the_message():
    found = Forecast(3.0, 12 * GB, 4 * GB)
    assert message("[/] 💾", found).startswith("At this rate, [/] 💾 is full")


@pytest.mark.parametrize(("name", "value", "ok"), [
    ("threshold", 0, True), ("threshold", 720, True), ("threshold", 721, False),
    ("duration", 1800, True), ("duration", 60, False),
])
def test_limits(name, value, ok):
    _, why = config.check(f"alerts.disk_forecast.{name}", value)
    assert (why is None) is ok


def test_defaults():
    r = Config().alerts.disk_forecast
    assert (r.enabled, r.threshold, r.duration, r.cooldown) == (True, 6, 3600, 3600)
    c = Config()
    c.alerts.disk_forecast.duration = 60
    assert config.errors(c) == ["disk_forecast rule 'For (s)' must be between 1800 and 86400"]


def test_forecast_function_returns_rate_and_free():
    found = forecast(series(lambda t: 15 * GB - 3 * GB * t / 3600), WINDOW, 90)
    assert found.free == int(12 * GB)
    assert found.bytes_per_hour == pytest.approx(3 * GB, rel=0.01)


def test_both_disk_rules_fire_each_with_its_own_alert():
    e, c = Engine(), Config()
    s = snap_with(0, {"Macintosh HD": Forecast(0.5, GB, 2 * GB)})
    s.disks = [DiskUsage("/", "Macintosh HD", 500 * GB, GB, 99.8)]
    assert sorted(a.rule for a in e.evaluate(s, c).alerts) == ["disk_forecast", "disk_free"]


def _fill_history(m, label="Macintosh HD", fall_per_hour=3 * GB, end=None):
    end = end or m.last_tick or 0
    start = end - 3600
    with m.store.db:
        for t in range(0, 3601, 30):
            m.store.db.execute("INSERT INTO disk_samples VALUES(?,?,?,?,?)",
                               (start + t, "/", label, 50.0, int(15 * GB - fall_per_hour * t / 3600)))


def test_monitor_reads_history_at_most_every_five_minutes(monkeypatch):
    from spike_log.daemon import Monitor

    m = Monitor()
    calls = []
    real = m.store.disk_free_series
    monkeypatch.setattr(m.store, "disk_free_series", lambda since: calls.append(since) or real(since))
    s = snap(10_000.0)
    s.disks = [DiskUsage("/", "Macintosh HD", 500 * GB, 12 * GB, 97.0)]
    _fill_history(m, end=10_000.0)
    assert list(m._forecasts(s)) == ["Macintosh HD"]
    s2 = snap(10_100.0)
    s2.disks = s.disks
    assert list(m._forecasts(s2)) == ["Macintosh HD"]
    assert len(calls) == 1
    assert calls[0] == 10_000.0 - 3600
    s3 = snap(10_000.0 + 301)
    s3.disks = s.disks
    m._forecasts(s3)
    assert len(calls) == 2
    m.close()


def test_monitor_survives_a_database_error_in_the_forecast(monkeypatch):
    import sqlite3

    from spike_log.daemon import Monitor

    m = Monitor()

    def failing(since):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(m.store, "disk_free_series", failing)
    assert m._forecasts(snap(10_000.0)) == {}
    m.close()


def test_monitor_does_not_read_when_the_rule_is_off():
    from spike_log.daemon import Monitor

    m = Monitor()
    m.cfg.alerts.disk_forecast.enabled = False
    m.store.disk_free_series = None
    assert m._forecasts(snap(10_000.0)) == {}
    m.close()
