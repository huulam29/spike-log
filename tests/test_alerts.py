from helpers import GB, snap
from spike_log.alerts import Engine
from spike_log.collector import AppUsage
from spike_log.config import Config


def cfg():
    c = Config()
    c.alerts.cpu.threshold = 85
    c.alerts.cpu.duration = 30
    c.alerts.cpu.cooldown = 600
    return c


def test_cpu_alert_needs_sustained_breach():
    e, c = Engine(), cfg()
    assert not e.evaluate(snap(0, cpu=95), c).alerts
    assert not e.evaluate(snap(20, cpu=95), c).alerts
    res = e.evaluate(snap(30, cpu=95), c)
    assert [a.rule for a in res.alerts] == ["cpu"]
    assert res.spikes[0].action == "open" and res.spikes[0].ts == 0


def test_dip_resets_sustain_timer():
    e, c = Engine(), cfg()
    e.evaluate(snap(0, cpu=95), c)
    e.evaluate(snap(20, cpu=50), c)
    assert not e.evaluate(snap(35, cpu=95), c).alerts
    assert e.evaluate(snap(65, cpu=95), c).alerts


def test_cooldown_and_spike_close():
    e, c = Engine(), cfg()
    alerts = [t for t in range(0, 101, 5) if e.evaluate(snap(t, cpu=95), c).alerts]
    assert alerts == [30], "one alert, then quiet during the cooldown"
    assert not e.evaluate(snap(105, cpu=20), c).spikes
    assert not e.evaluate(snap(110, cpu=20), c).spikes
    res = e.evaluate(snap(115, cpu=20), c)
    assert [(s.action, s.ts) for s in res.spikes] == [("close", 105)]
    alerts = [t for t in range(120, 731, 5) if e.evaluate(snap(t, cpu=95), c).alerts]
    assert alerts == [630], "alerts again once the 600 s cooldown has passed"


def test_short_dip_keeps_one_spike():
    e, c = Engine(), cfg()
    for t in range(0, 41, 5):
        e.evaluate(snap(t, cpu=95), c)
    one_sample_just_below = snap(45, cpu=80)
    e.evaluate(one_sample_just_below, c)
    res = e.evaluate(snap(50, cpu=95), c)
    assert [s.action for s in res.spikes] == ["update"]


def test_sleep_ends_spikes_at_last_sample():
    e, c = Engine(), cfg()
    for t in range(0, 41, 5):
        e.evaluate(snap(t, cpu=95), c)
    woke_up_still_busy = snap(8 * 3600, cpu=95)
    res = e.evaluate(woke_up_still_busy, c)
    actions = [(s.action, s.ts) for s in res.spikes]
    assert ("close", 40) in actions, "the old spike ends where measuring stopped"
    assert not any(a == "open" for a, _ in actions), "a new spike needs its own sustained breach"


def test_unattributed_cpu_never_triggers_app_rules():
    from spike_log.collector import OTHER_APP

    e, c = Engine(), cfg()
    c.alerts.app_cpu.duration = 0
    res = e.evaluate(snap(0, apps=[AppUsage(OTHER_APP, 400.0, 0, 0)]), c)
    assert not [a for a in res.alerts if a.rule == "app_cpu"]


def test_spike_update_reports_new_peak_only():
    e, c = Engine(), cfg()
    e.evaluate(snap(0, cpu=90), c)
    e.evaluate(snap(30, cpu=90), c)
    up = e.evaluate(snap(35, cpu=97), c).spikes[0]
    assert up.action == "update" and up.new_peak and up.top_apps
    same = e.evaluate(snap(40, cpu=92), c).spikes[0]
    assert not same.new_peak and same.top_apps is None


def test_pause_suppresses_alerts_but_records_spikes():
    e, c = Engine(), cfg()
    e.mutes.pause(float("inf"))
    e.evaluate(snap(0, cpu=95), c)
    res = e.evaluate(snap(30, cpu=95), c)
    assert not res.alerts and res.spikes


def test_still_breaching_rule_alerts_on_the_next_sample_after_a_pause_ends():
    e, c = Engine(), cfg()
    e.mutes.pause(100)
    for t in range(30, 100, 5):
        assert not e.evaluate(snap(t, cpu=95), c).alerts
    assert [a.rule for a in e.evaluate(snap(100, cpu=95), c).alerts] == ["cpu"]


def test_pause_clears_a_cooldown_that_was_running():
    e, c = Engine(), cfg()
    c.alerts.cpu.cooldown = 3600
    e.evaluate(snap(0, cpu=95), c)
    assert e.evaluate(snap(30, cpu=95), c).alerts
    e.mutes.pause(60)
    assert not e.evaluate(snap(35, cpu=95), c).alerts
    assert e.evaluate(snap(60, cpu=95), c).alerts


def test_snooze_mutes_only_that_rule_and_scope():
    e, c = Engine(), cfg()
    c.alerts.app_cpu.duration = 0
    e.mutes.snooze("app_cpu", "yes", 1000)
    apps = [AppUsage("yes", 99.0, 1024, 1), AppUsage("no", 99.0, 1024, 1)]
    res = e.evaluate(snap(0, apps=apps), c)
    assert [(a.rule, a.scope) for a in res.alerts] == [("app_cpu", "no")]
    assert {s.scope for s in res.spikes} == {"yes", "no"}


def test_memory_pressure_critical():
    e, c = Engine(), cfg()
    c.alerts.memory.duration = 0
    res = e.evaluate(snap(0, mem=60, pressure=4), c)
    assert [a.rule for a in res.alerts] == ["memory"]
    assert "pressure critical" in res.alerts[0].message


def test_disk_free_immediate():
    e, c = Engine(), cfg()
    res = e.evaluate(snap(0, disk_free_pct=5), c)
    assert [(a.rule, a.scope) for a in res.alerts] == [("disk_free", "Macintosh HD")]


def test_per_app_cpu_and_memory():
    e, c = Engine(), cfg()
    c.alerts.app_cpu.duration = 10
    apps = [AppUsage("yes", 99.0, 1024, 1), AppUsage("Chrome", 5.0, 6 * GB, 20)]
    e.evaluate(snap(0, apps=apps), c)
    res = e.evaluate(snap(30, apps=apps), c)
    got = {(a.rule, a.scope) for a in res.alerts}
    assert got == {("app_cpu", "yes"), ("app_memory_gb", "Chrome")}
    rest = [AppUsage("Chrome", 5.0, 6 * GB, 20)]
    e.evaluate(snap(35, apps=rest), c)
    res = e.evaluate(snap(45, apps=rest), c)
    assert ("close", "yes") in {(s.action, s.scope) for s in res.spikes}


def test_notifications_off():
    e, c = Engine(), cfg()
    c.alerts.notifications = False
    c.alerts.cpu.duration = 0
    res = e.evaluate(snap(0, cpu=99), c)
    assert not res.alerts and res.spikes


def _hot_chrome(t, cpu=95.0):
    return snap(t, cpu=cpu, apps=[AppUsage("Chrome", 99.0, 6 * GB, 20), AppUsage("Safari", 90.0, GB, 3)])


def _app_cfg():
    c = Config()
    c.alerts.app_cpu.duration = 0
    c.alerts.app_memory_gb.duration = 0
    c.alerts.cpu.duration = 0
    c.alerts.memory.duration = 0
    return c


def test_ignored_app_keeps_spikes_but_never_alerts():
    e, c = Engine(), _app_cfg()
    c.alerts.ignore_apps = ["Chrome"]
    res = e.evaluate(_hot_chrome(0), c)
    alerts = {(a.rule, a.scope) for a in res.alerts}
    assert alerts == {("cpu", "system"), ("app_cpu", "Safari")}
    spikes = {(s.rule, s.scope) for s in res.spikes if s.action == "open"}
    assert {("app_cpu", "Chrome"), ("app_memory_gb", "Chrome")} <= spikes


def test_system_alert_still_fires_when_its_top_app_is_ignored():
    e, c = Engine(), _app_cfg()
    c.alerts.ignore_apps = ["Chrome"]
    res = e.evaluate(snap(0, cpu=95, mem=95, disk_free_pct=2, apps=[AppUsage("Chrome", 99.0, 6 * GB, 20)]), c)
    assert {a.rule for a in res.alerts} == {"cpu", "memory", "disk_free"}
    assert "Chrome" in next(a for a in res.alerts if a.rule == "cpu").message


def test_ignore_matches_the_exact_name():
    e, c = Engine(), _app_cfg()
    c.alerts.ignore_apps = ["chrome", "Google Chrome Helper"]
    res = e.evaluate(snap(0, apps=[AppUsage("Chrome", 99.0, GB, 20)]), c)
    assert [a.scope for a in res.alerts] == ["Chrome"]


def test_removing_an_ignore_alerts_on_the_next_sample():
    e, c = Engine(), _app_cfg()
    c.alerts.ignore_apps = ["Chrome"]
    assert not e.evaluate(snap(0, apps=[AppUsage("Chrome", 99.0, GB, 20)]), c).alerts
    c.alerts.ignore_apps = []
    assert [a.scope for a in e.evaluate(snap(5, apps=[AppUsage("Chrome", 99.0, GB, 20)]), c).alerts] == ["Chrome"]


def test_hour_mute_silences_one_app_for_every_per_app_rule_then_ends():
    e, c = Engine(), _app_cfg()
    e.mutes.mute_app("Chrome", 3600)
    res = e.evaluate(_hot_chrome(0), c)
    assert {(a.rule, a.scope) for a in res.alerts} == {("cpu", "system"), ("app_cpu", "Safari")}
    c.alerts.app_cpu.cooldown = 0
    c.alerts.app_memory_gb.cooldown = 0
    assert not [a for a in e.evaluate(_hot_chrome(3599), c).alerts if a.scope == "Chrome"]
    late = {a.rule for a in e.evaluate(_hot_chrome(3600), c).alerts if a.scope == "Chrome"}
    assert late == {"app_cpu", "app_memory_gb"}


def test_mute_ignore_and_pause_are_independent():
    e, c = Engine(), _app_cfg()
    c.alerts.ignore_apps = ["Chrome"]
    e.mutes.mute_app("Safari", 3600)
    e.mutes.pause(100.0)
    assert not e.evaluate(_hot_chrome(0), c).alerts
    e.mutes.resume()
    c.alerts.ignore_apps = []
    assert {(a.rule, a.scope) for a in e.evaluate(_hot_chrome(5), c).alerts} >= {
        ("app_cpu", "Chrome"), ("cpu", "system")}
    assert set(e.mutes.muted_apps(5)) == {"Safari"}


def test_pseudo_apps_and_system_rules_are_not_per_app():
    from spike_log.alerts import per_app
    from spike_log.collector import OTHER_APP

    assert per_app("app_cpu", "Chrome") and per_app("app_memory_gb", "Chrome") and per_app("app_leak", "Chrome")
    assert not per_app("app_cpu", OTHER_APP)
    assert not per_app("cpu", "system") and not per_app("disk_free", "/")

def test_rule_turned_off_closes_its_open_spike_and_opens_no_new_one():
    c = cfg()
    c.alerts.cpu.duration = 0
    e = Engine()
    r = e.evaluate(snap(100, cpu=95), c)
    assert [s.action for s in r.spikes] == ["open"] and len(r.alerts) == 1
    c.alerts.cpu.enabled = False
    r = e.evaluate(snap(105, cpu=95), c)
    assert r.spikes == [] and r.alerts == []
    r = e.evaluate(snap(116, cpu=95), c)
    assert [(s.action, s.rule, s.ts) for s in r.spikes] == [("close", "cpu", 105)]
    assert e.evaluate(snap(121, cpu=95), c).spikes == []
    c.alerts.cpu.enabled = True
    r = e.evaluate(snap(126, cpu=95), c)
    assert [s.action for s in r.spikes] == ["open"]


def test_memory_off_ignores_critical_pressure():
    c = cfg()
    c.alerts.memory.enabled = False
    c.alerts.memory.duration = 0
    r = Engine().evaluate(snap(100, mem=10, pressure=4), c)
    assert r.alerts == [] and r.spikes == []
