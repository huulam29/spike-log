import sqlite3

from helpers import snap
from spike_log.store import DaySummary, Store


def test_snapshot_queries_and_prune(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    st.add_snapshot(snap(now - 8 * 86400, cpu=10), top_n=5)
    st.add_snapshot(snap(now - 60, cpu=40), top_n=5)
    st.add_snapshot(snap(now, cpu=80), top_n=1)
    assert [r["cpu"] for r in st.samples(now - 3600)] == [40, 80]
    apps = st.apps_at(now - 5)
    assert {(r["app"], r["kind"]) for r in apps} == {("Safari", "cpu"), ("Xcode", "mem")}
    rank = st.app_ranking(now - 3600, "cpu")
    assert rank[0]["app"] == "Safari" and rank[0]["ticks"] == 2
    st.prune(7, now)
    assert len(st.samples(0)) == 2


def test_spikes_and_alerts(tmp_path):
    st = Store(tmp_path / "h.db")
    sid = st.open_spike("cpu", "system", 100.0, 90.0, [{"app": "A", "cpu": 50, "rss": 1, "kind": "cpu"}])
    st.update_spike(sid, 95.0, [{"app": "B", "cpu": 70, "rss": 1, "kind": "cpu"}])
    st.update_spike(sid, 93.0, [{"app": "C", "cpu": 70, "rss": 1, "kind": "cpu"}])
    sp = st.spikes(0)[0]
    assert sp.peak == 95.0 and sp.top_apps[0]["app"] == "B" and sp.end_ts is None
    st.close_spike(sid, 200.0)
    assert st.spikes(0)[0].end_ts == 200.0
    st.add_alert(150.0, "cpu", "system", 95, 85, "High")
    assert st.alerts(0)[0]["message"] == "High"


def test_reopen_closes_dangling_spike_and_readonly(tmp_path):
    p = tmp_path / "h.db"
    st = Store(p)
    st.open_spike("cpu", "system", 100.0, 90.0, [])
    st.add_snapshot(snap(130.0), top_n=5)
    st.add_snapshot(snap(160.0), top_n=5)
    st.close()
    Store(p, owner=False).close()
    assert Store(p, readonly=True).spikes(0)[0].end_ts is None
    Store(p, owner=True).close()
    assert Store(p, readonly=True).spikes(0)[0].end_ts == 160.0


def test_damaged_database_is_moved_aside(tmp_path):
    import pytest

    p = tmp_path / "h.db"
    p.write_bytes(b"not a database" * 1000)
    with pytest.raises(sqlite3.DatabaseError):
        Store(p)
    st = Store(p, owner=True, recover=True)
    st.add_snapshot(snap(1.0), top_n=5)
    assert len(st.samples(0)) == 1
    assert [q.name for q in tmp_path.glob("h.db.damaged-*")]


def test_schema_version_is_set(tmp_path):
    st = Store(tmp_path / "h.db")
    assert st.db.execute("PRAGMA user_version").fetchone()[0] >= 1


def test_self_samples_summary_and_prune(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    st.add_self_sample(now - 8 * 86400, 9.0, 999, 9.0, 999)
    st.add_self_sample(now - 60, 0.2, 40 * 2**20, 0.5, 90 * 2**20)
    st.add_self_sample(now - 30, 3.0, 45 * 2**20, 4.0, 95 * 2**20)
    st.add_self_sample(now, 0.1, 50 * 2**20, 0.1, 50 * 2**20)
    s = st.self_summary(now - 3600)
    assert s.rows == 3 and s.peak_cpu == 3.0 and s.peak_cpu_ts == now - 30
    assert s.peak_rss == 50 * 2**20 and s.peak_rss_ts == now and s.peak_total_cpu == 4.0
    assert abs(s.avg_cpu - 1.1) < 1e-9
    st.prune(7, now)
    assert len(st.self_series(0)) == 3


def test_old_database_without_self_table(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    sqlite3.connect(p).execute("CREATE TABLE samples(ts REAL)").connection.commit()
    ro = Store(p, readonly=True)
    assert ro.self_series(0) == [] and ro.self_summary(0).rows == 0


def test_app_usage_records_active_apps_and_series(tmp_path):
    from helpers import GB
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    apps = [AppUsage("Safari", 5.0, 1 * GB, 3), AppUsage("Xcode", 3.0, 2 * GB, 1),
            AppUsage("idled", 0.1, 10 * 2**20, 1), AppUsage("bigidle", 0.0, 80 * 2**20, 1)]
    for t in (100.0, 130.0, 160.0):
        st.add_snapshot(snap(t, apps=apps if t != 130.0 else apps[1:]), top_n=1)
    names = {r[0] for r in st.db.execute("SELECT DISTINCT app FROM app_usage")}
    assert names == {"Safari", "Xcode", "bigidle"}, "an app below both limits is not recorded"
    assert st.app_series("Safari", 0) == [(100.0, 5.0, GB), (130.0, 0.0, 0), (160.0, 5.0, GB)]
    sid = st.open_spike("cpu", "system", 140.0, 90, [{"app": "Xcode", "cpu": 3, "rss": 1, "kind": "cpu"}])
    st.open_spike("app_cpu", "Safari", 150.0, 99, [])
    assert [s.id for s in st.app_spikes("Xcode", 0)] == [sid]
    assert [s.scope for s in st.app_spikes("Safari", 0)] == ["Safari"]
    assert st.app_spikes("Xcod", 0) == [], "exact app names only"


def test_cleanup_prunes_compacts_and_records_time(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    for i in range(300):
        st.add_snapshot(snap(now - 9 * 86400 + i), top_n=5)
    st.add_snapshot(snap(now), top_n=5)
    res = st.cleanup(7, now)
    assert res["vacuumed"] and res["after"] <= res["before"]
    assert len(st.samples(0)) == 1
    assert float(st.get_meta("last_cleanup")) == now


def test_store_notices_its_file_was_replaced(tmp_path):
    from spike_log.store import Store

    path = tmp_path / "h.db"
    s = Store(path)
    assert not s.replaced()
    path.rename(tmp_path / "moved.db")
    assert s.replaced()
    Store(path).close()
    assert s.replaced(), "a new file at the same path is not the one it has open"
    s.close()


def test_damage_is_told_apart_from_a_full_disk():
    import sqlite3

    from spike_log.store import is_damaged

    corrupt = sqlite3.DatabaseError("database disk image is malformed")
    corrupt.sqlite_errorname = "SQLITE_CORRUPT"
    full = sqlite3.OperationalError("database or disk is full")
    full.sqlite_errorname = "SQLITE_FULL"
    assert is_damaged(corrupt) and not is_damaged(full) and not is_damaged(OSError("x"))


def test_a_damaged_database_reads_as_empty_history_without_being_moved(tmp_path):
    p = tmp_path / "h.db"
    p.write_bytes(b"not a database" * 1000)
    ro = Store(p, readonly=True)
    assert ro.damaged
    assert ro.samples(0) == [] and ro.alerts(0) == [] and ro.spikes(0) == []
    assert ro.latest_sample_ts() is None
    ro.close()
    assert p.read_bytes().startswith(b"not a database")
    assert not list(tmp_path.glob("h.db.damaged-*"))
    assert Store(p, readonly=True).damaged
    good = tmp_path / "g.db"
    Store(good).close()
    assert Store(good, readonly=True).damaged is None


def test_rankings_and_spikes_filter_by_app_name(tmp_path):
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    apps = [AppUsage("Safari", 50.0, 100, 1), AppUsage("Xcode", 40.0, 100, 1), AppUsage("50%_off", 30.0, 100, 1),
            AppUsage("50 off", 20.0, 100, 1)]
    st.add_snapshot(snap(100, apps=apps), top_n=5, min_cpu=0, min_rss=0)
    assert [r["app"] for r in st.app_ranking(0, "cpu", "SAF")] == ["Safari"]
    assert [r["app"] for r in st.app_ranking(0, "cpu", "%_")] == ["50%_off"]
    assert len(st.app_ranking(0, "cpu")) == 4
    named = st.open_spike("cpu", "system", 100, 90, [{"app": "Xcode", "cpu": 300, "rss": 1, "kind": "cpu"}])
    about = st.open_spike("app_cpu", "Safari", 110, 90, [])
    st.open_spike("cpu", "system", 120, 90, [{"app": "kernel_task", "cpu": 300, "rss": 1, "kind": "cpu"}])
    st.db.execute("UPDATE spikes SET top_apps=NULL WHERE id=?", (about,))
    st.open_spike("disk_free", "Safari Disk", 130, 5, [])
    assert [s.id for s in st.spikes(0, "xco")] == [named]
    assert [s.id for s in st.spikes(0, "safari")] == [about]
    assert st.spikes(0, "cpu") == []
    assert len(st.spikes(0)) == 4


def test_app_buckets_group_by_local_hour_and_day(tmp_path):
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    base = 36_000.0 * 100
    for ts, cpu in ((base + 60, 10.0), (base + 1800, 30.0), (base + 3600 + 5, 50.0)):
        st.add_snapshot(snap(ts, apps=[AppUsage("Safari", cpu, 1024**3, 1)]), top_n=5)
    sid = st.open_spike("cpu", "system", base + 900, 90.0, [{"app": "Safari", "cpu": 30, "rss": 1, "kind": "cpu"}])
    st.close_spike(sid, base + 1000)
    st.open_spike("app_cpu", "Safari", base + 1200, 99.0, [])
    st.add_snapshot(snap(base - 7200, apps=[AppUsage("Old", 1.0, 1, 1)]), top_n=5)

    hours = st.app_buckets(base, "cpu", 3600)
    assert [(r["app"], r["bucket"], r["samples"], r["spikes"]) for r in hours] == [
        ("Safari", base + 3600, 1, 0), ("Safari", base, 2, 2)]
    assert hours[1]["peak_cpu"] == 30.0 and hours[1]["avg_cpu"] == 20.0

    shifted = st.app_buckets(base, "cpu", 3600, utc_offset=1800)
    assert [(r["bucket"], r["samples"]) for r in shifted] == [(base + 1800, 2), (base - 1800, 1)]

    days = st.app_buckets(0, "cpu", 86400)
    assert {r["app"]: r["samples"] for r in days} == {"Safari": 3, "Old": 1}


def test_app_buckets_filter_by_app_name(tmp_path):
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    base = 36_000.0 * 100
    apps = [AppUsage("Safari", 50.0, 100, 1), AppUsage("Xcode", 40.0, 100, 1), AppUsage("50%_off", 30.0, 100, 1),
            AppUsage("50 off", 20.0, 100, 1)]
    for ts in (base + 60, base + 3600 + 60):
        st.add_snapshot(snap(ts, apps=apps), top_n=5, min_cpu=0, min_rss=0)
    st.open_spike("cpu", "system", base + 90, 90.0, [{"app": "Xcode", "cpu": 40, "rss": 1, "kind": "cpu"}])
    rows = st.app_buckets(base, "cpu", 3600, match="XC")
    assert [(r["app"], r["bucket"], r["spikes"]) for r in rows] == [("Xcode", base + 3600, 0), ("Xcode", base, 1)]
    assert {r["app"] for r in st.app_buckets(base, "cpu", 86400, match="%_")} == {"50%_off"}
    assert len(st.app_buckets(base, "cpu", 3600)) == 8


def _spike(st, rule, scope, start, peak, apps):
    top = [{"app": a, "cpu": 1, "rss": 1, "kind": "cpu"} for a in apps]
    return st.open_spike(rule, scope, start, peak, top)


def _day_store(tmp_path):
    st = Store(tmp_path / "h.db")
    st.add_snapshot(snap(1500), top_n=5)
    return st


def test_day_summary_counts_spikes_by_start_time(tmp_path):
    st = _day_store(tmp_path)
    _spike(st, "cpu", "system", 999.0, 90, ["Before"])
    _spike(st, "cpu", "system", 1000.0, 90, ["Chrome"])
    _spike(st, "cpu", "system", 1999.0, 90, ["Chrome"])
    _spike(st, "cpu", "system", 1500.0, 90, ["Safari"])
    _spike(st, "cpu", "system", 2000.0, 90, ["After"])
    day = st.day_summary(1000.0, 2000.0)
    assert (day.samples, day.spikes, day.main_app) == (1, 3, "Chrome")
    assert st.day_summary(1000.0, 2000.0).spikes == 3, "an ongoing spike counts once"


def test_day_summary_states(tmp_path):
    st = Store(tmp_path / "h.db")
    assert st.day_summary(0, 100) == DaySummary(0, 0, None)
    st.add_snapshot(snap(50), top_n=5)
    assert (st.day_summary(0, 100).samples, st.day_summary(0, 100).spikes) == (1, 0)
    assert st.day_summary(0, 100).main_app is None


def test_day_summary_main_app_rules(tmp_path):
    st = _day_store(tmp_path)
    for rule, scope, apps in [("cpu", "system", ["Chrome"]), ("cpu", "system", ["Chrome"]),
                              ("cpu", "system", ["Safari", "Chrome"]), ("app_cpu", "Safari", [])]:
        _spike(st, rule, scope, 1100.0, 80, apps)
    assert st.day_summary(1000.0, 2000.0).main_app == "Chrome", "tie on 2 and 2 and on peak goes to the name"
    st.db.execute("UPDATE spikes SET peak=95 WHERE scope='Safari'")
    assert st.day_summary(1000.0, 2000.0).main_app == "Safari", "tie on 2 and 2 goes to the higher peak"
    _spike(st, "cpu", "system", 1100.0, 10, ["Chrome"])
    assert st.day_summary(1000.0, 2000.0).main_app == "Chrome", "most spikes first"


def test_day_summary_ignores_pseudo_apps_and_damaged_apps(tmp_path):
    st = _day_store(tmp_path)
    _spike(st, "cpu", "system", 1100.0, 90, ["(kernel & short-lived)", "Safari"])
    _spike(st, "cpu", "system", 1200.0, 90, ["(system & short-lived)"])
    sid = _spike(st, "cpu", "system", 1300.0, 90, ["Safari"])
    st.db.execute("UPDATE spikes SET top_apps='{broken' WHERE id=?", (sid,))
    day = st.day_summary(1000.0, 2000.0)
    assert (day.spikes, day.main_app) == (3, None)
