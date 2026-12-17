import logging
import sys
import types

from helpers import snap
from spike_log import config, thermal
from spike_log.alerts import Engine
from spike_log.collector import AppUsage, Collector, Snapshot
from spike_log.store import Store
from spike_log.tui.history import HistoryView

real_state = thermal.state


def cfg(threshold=2):
    c = config.Config()
    c.alerts.thermal.threshold = threshold
    return c


def fresh_reader(monkeypatch):
    monkeypatch.setattr(thermal, "_reader", thermal._Reader())


def fake_foundation(monkeypatch, level):
    calls = []

    def read():
        calls.append(1)
        if isinstance(level, Exception):
            raise level
        return level

    info = types.SimpleNamespace(thermalState=read)
    mod = types.SimpleNamespace(NSProcessInfo=types.SimpleNamespace(processInfo=lambda: info))
    monkeypatch.setitem(sys.modules, "Foundation", mod)
    fresh_reader(monkeypatch)
    return calls


def test_snapshot_defaults_to_nominal():
    assert Snapshot(ts=0, cpu=0, mem_percent=0, mem_total=1, mem_used=0, swap_used=0, pressure=1).thermal == 0


def test_collector_puts_the_state_on_every_snapshot(monkeypatch):
    monkeypatch.setattr(thermal, "state", lambda: 2)
    col = Collector()
    assert col.sample().thermal == 2 and col.sample().thermal == 2


def test_state_reads_the_process_info_and_clamps(monkeypatch):
    fake_foundation(monkeypatch, 3)
    assert real_state() == 3
    fake_foundation(monkeypatch, 9)
    assert real_state() == 3
    fake_foundation(monkeypatch, -1)
    assert real_state() == 0


def test_failing_call_is_nominal_and_logged_once(monkeypatch, caplog):
    calls = fake_foundation(monkeypatch, RuntimeError("boom"))
    with caplog.at_level(logging.WARNING, logger="spike_log.thermal"):
        assert [real_state() for _ in range(5)] == [0] * 5
    assert len(calls) == 1
    assert len([r for r in caplog.records if r.name == "spike_log.thermal"]) == 1


def test_missing_pyobjc_is_nominal_and_logged_once(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "Foundation", None)
    fresh_reader(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="spike_log.thermal"):
        assert [real_state() for _ in range(3)] == [0, 0, 0]
    assert len([r for r in caplog.records if r.name == "spike_log.thermal"]) == 1


def test_labels():
    assert [thermal.label(i) for i in range(4)] == ["nominal", "fair", "serious", "critical"]
    assert thermal.label(7) == "unknown"


def test_rule_alerts_after_duration_then_waits_cooldown():
    e, c = Engine(), cfg()
    assert not e.evaluate(snap(0, thermal=2), c).alerts
    assert not e.evaluate(snap(20, thermal=2), c).alerts
    res = e.evaluate(snap(30, thermal=2), c)
    assert [a.rule for a in res.alerts] == ["thermal"]
    assert res.spikes[0].action == "open" and res.spikes[0].ts == 0
    assert [t for t in range(35, 900, 5) if e.evaluate(snap(t, thermal=2), c).alerts] == []
    assert e.evaluate(snap(930, thermal=2), c).alerts


def test_alert_text_names_the_state_and_the_top_app():
    e, c = Engine(), cfg()
    apps = [AppUsage("Xcode", 85.0, 1, 1)]
    e.evaluate(snap(0, thermal=3, apps=apps), c)
    a = e.evaluate(snap(30, thermal=3, apps=apps), c).alerts[0]
    assert a.title == "Mac is throttling" and a.scope == "system"
    assert a.message == "macOS is slowing the Mac down (thermal state: critical). Top: Xcode 85%"
    res = e.evaluate(snap(35, thermal=3, apps=apps), c)
    assert res.spikes[0].action == "update"


def test_threshold_picks_the_lowest_alerting_state():
    for threshold, level, fires in [(1, 1, True), (2, 1, False), (3, 2, False), (3, 3, True)]:
        e, c = Engine(), cfg(threshold)
        e.evaluate(snap(0, thermal=level), c)
        assert bool(e.evaluate(snap(30, thermal=level), c).alerts) is fires


def test_nominal_never_alerts_and_rule_off_is_silent():
    e, c = Engine(), cfg()
    e.evaluate(snap(0), c)
    assert not e.evaluate(snap(60), c).alerts
    c.alerts.thermal.enabled = False
    e.evaluate(snap(100, thermal=3), c)
    res = e.evaluate(snap(140, thermal=3), c)
    assert not res.alerts and not [s for s in res.spikes if s.rule == "thermal"]


def test_flapping_inside_the_dip_window_is_one_spike():
    e, c = Engine(), cfg()
    events = []
    for t, level in [(0, 2), (30, 2), (35, 1), (40, 2), (45, 3)]:
        events += e.evaluate(snap(t, thermal=level), c).spikes
    assert [s.action for s in events] == ["open", "update", "update"]


def test_sleep_gap_ends_the_spike_at_the_last_sample():
    e, c = Engine(), cfg()
    e.evaluate(snap(0, thermal=2), c)
    e.evaluate(snap(30, thermal=2), c)
    res = e.evaluate(snap(4000, thermal=2), c)
    assert [(s.action, s.ts) for s in res.spikes if s.action == "close"] == [("close", 30)]


def test_snooze_does_not_stop_the_spike():
    e, c = Engine(), cfg()
    e.paused_until = 1000
    e.evaluate(snap(0, thermal=2), c)
    res = e.evaluate(snap(30, thermal=2), c)
    assert not res.alerts and res.spikes[0].action == "open"


def test_bad_threshold_values_are_ignored_in_the_file(tmp_path):
    for bad in ("0", "4", "2.5", '"x"'):
        p = tmp_path / "c.toml"
        p.write_text(f"[alerts.thermal]\nthreshold = {bad}\n")
        assert config.load(p).alerts.thermal.threshold == 2


def test_errors_explain_the_range():
    c = config.Config()
    c.alerts.thermal.threshold = 4
    assert any("thermal rule threshold must be between 1 and 3" in m for m in config.errors(c))


def test_history_shows_the_state_name():
    assert HistoryView._fmt_value("thermal", 2) == "serious"
    assert HistoryView._fmt_value("thermal", 3.0) == "critical"


async def test_settings_row_validates_the_threshold(tmp_path):
    from spike_log.tui.app import SpikeLogApp

    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        assert app.query_one("#thermal-threshold").value == "2"
        for bad, text in [("0", "between 1 and 3"), ("4", "between 1 and 3"), ("x", "is not a number")]:
            app.query_one("#thermal-threshold").value = bad
            app.query_one("#save").press()
            await pilot.pause()
            assert text in str(app.query_one("#settings-msg").render())
        app.query_one("#thermal-threshold").value = "3"
        app.query_one("#thermal-enabled").value = False
        app.query_one("#save").press()
        await pilot.pause()
        t = config.load().alerts.thermal
        assert t.threshold == 3 and t.enabled is False
