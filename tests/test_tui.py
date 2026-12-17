import time

from helpers import snap
from spike_log import config
from spike_log.store import Store
from spike_log.tui.app import SpikeLogApp
from spike_log.tui.history import Chart, HistoryView


def seeded_store(tmp_path):
    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(200):
        st.add_snapshot(snap(now - 3600 + i * 18, cpu=20 + (i % 50)), top_n=5)
    sid = st.open_spike("cpu", "system", now - 600, 92, [{"app": "Xcode", "cpu": 300, "rss": 1, "kind": "cpu"}])
    st.close_spike(sid, now - 500)
    st.add_alert(now - 560, "cpu", "system", 92, 85, "CPU 92% (limit 85%). Top: Xcode 300%")
    for i in range(100):
        st.add_self_sample(now - 3000 + i * 30, 7.5 if i == 50 else 0.3, 48 * 2**20, 0.5, 100 * 2**20)
    return st


async def test_tabs_render(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(1.5)
        assert app.query_one("#live-apps").row_count > 0
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        assert len(hv.points) == 200
        assert app.query_one("#spikes").row_count == 1
        assert app.query_one("#rank-cpu").row_count == 2
        app.query_one(Chart).focus()
        await pilot.press("left", "left")
        assert hv.cursor == 197
        assert "Top CPU" in str(app.query_one("#hist-detail").render())
        summary = str(app.query_one("#self-summary").render())
        assert "peak 7.50%" in summary and "48 MB" in summary
        await pilot.press("3")
        await pilot.pause()
        assert app.query_one("#alerts-table").row_count == 1


async def test_settings_save(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        app.query_one("#cpu-threshold").value = "70"
        app.query_one("#save").press()
        await pilot.pause()
        assert config.load().alerts.cpu.threshold == 70
        app.query_one("#cpu-duration").value = "abc"
        app.query_one("#save").press()
        await pilot.pause()
        assert "Not saved" in str(app.query_one("#settings-msg").render())


async def test_stat_collector_tab(tmp_path, monkeypatch):
    from spike_log import control
    from spike_log.tui import collector_tab

    state = {"running": False, "login": True}
    calls = []

    def fake_status():
        return control.Status(state["running"], 123 if state["running"] else None, None, state["login"],
                              state["running"])

    def fake_start():
        calls.append("start")
        state["running"] = True
        return True, "Started the Stat Collector; its readings are in the menu bar."

    monkeypatch.setattr(collector_tab.control, "status", fake_status)
    monkeypatch.setattr(collector_tab.control, "start", fake_start)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.press("5")
        await pilot.pause()
        assert app.query_one("TabbedContent").active == "collector"
        assert "Stat Collector" in str(app.query_one("Tab#--content-tab-collector").label)
        status = str(app.query_one("#mb-status").render())
        assert "Stat Collector" in status and "Not running" in status
        assert app.query_one("#mb-stop").disabled and not app.query_one("#mb-start").disabled
        assert app.query_one("#mb-login").value is True
        await pilot.click("#mb-start")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert calls == ["start"]
        assert "Running" in str(app.query_one("#mb-status").render())
        assert "Started" in str(app.query_one("#mb-msg").render())


async def test_stat_collector_tab_shows_the_last_self_stop(tmp_path, monkeypatch):
    from spike_log import control, guard
    from spike_log.tui import collector_tab

    guard.record_trip(guard.Trip("memory", "it used 250 MB of memory (limit 200 MB)"))
    monkeypatch.setattr(collector_tab.control, "status", lambda: control.Status(False, None, None, False, False))
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.press("5")
        await pilot.pause()
        usage = str(app.query_one("#mb-usage").render())
        assert "Stopped itself" in usage and "250 MB" in usage


async def test_enter_opens_app_history(tmp_path):
    from spike_log.tui.app_history import AppHistoryScreen

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        await pilot.pause(1.5)
        table = app.query_one("#live-apps")
        table.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, AppHistoryScreen)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("2")
        await pilot.pause()
        from textual.widgets import TabbedContent
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        await pilot.pause()
        app.query_one("#rank-cpu").focus()
        await pilot.press("enter")
        await pilot.pause()
        scr = app.screen
        assert isinstance(scr, AppHistoryScreen) and scr.app_name == "Safari"
        summary = str(scr.query_one("#ah-summary").render())
        assert "peak 5.0%" in summary and "Active in 100%" in summary
        scr.query_one("#ah-range").value = 3600
        await pilot.pause()
        assert scr.range == 3600
        await pilot.press("3")
        await pilot.pause()
        assert not isinstance(app.screen, AppHistoryScreen)
        assert app.query_one(TabbedContent).active == "alerts"


MB = 1024**2


async def test_details_at_a_zoomed_out_peak_name_the_peak_apps(tmp_path):
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    st.db.execute("PRAGMA synchronous=OFF")
    now = time.time()
    rows_in_24h_at_30s = 2880
    n = rows_in_24h_at_30s
    peak_row_inside_a_bucket = int(200 * n / 400) + 1
    peak_row = peak_row_inside_a_bucket
    for i in range(n):
        ts = now - 86400 + 15 + i * 30
        if i == peak_row:
            apps = [AppUsage("Culprit", 700.0, 100 * MB, 1), AppUsage("Bystander", 5.0, 100 * MB, 1)]
            st.add_snapshot(snap(ts, cpu=99, apps=apps), top_n=5)
        else:
            st.add_snapshot(snap(ts, cpu=10, apps=[AppUsage("Bystander", 5.0, 100 * MB, 1)]), top_n=5)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        i = max(range(len(hv.points)), key=lambda k: hv.points[k][1])
        hv.cursor = i
        hv.move_cursor(0)
        text = str(app.query_one("#hist-detail").render())
        assert "CPU 99%" in text and "Culprit" in text


async def test_refresh_keeps_the_selected_spike(tmp_path):
    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(5):
        st.add_snapshot(snap(now - 3000 + i * 600), top_n=5)
        sid = st.open_spike("cpu", "system", now - 3000 + i * 600, 90 + i,
                            [{"app": f"App{i}", "cpu": 100, "rss": 1, "kind": "cpu"}])
        st.close_spike(sid, now - 2900 + i * 600)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        table = app.query_one("#spikes")
        table.focus()
        await pilot.press("down", "down", "down")
        await pilot.pause()
        assert table.cursor_row == 3 and "App1" in str(app.query_one("#hist-detail").render())
        sid = st.open_spike("cpu", "system", now - 60, 99,
                            [{"app": "New", "cpu": 100, "rss": 1, "kind": "cpu"}])
        app.query_one(HistoryView).load()
        await pilot.pause()
        assert table.cursor_row == 4, "the same spike, one row lower"
        assert "App1" in str(app.query_one("#hist-detail").render())


async def test_time_cursor_stays_on_its_moment(tmp_path, monkeypatch):
    from spike_log.tui import history

    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(120):
        st.add_snapshot(snap(now - 3600 + 15 + i * 30), top_n=5)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        hv = app.query_one(HistoryView)
        app.query_one("#hist-range").value = 3600
        await pilot.pause()
        hv.move_cursor(-(len(hv.points) - 1 - 60))
        ts0 = hv.points[hv.cursor][0]
        for i in range(10):
            st.add_snapshot(snap(now + 15 + i * 30), top_n=5)
        monkeypatch.setattr(history.time, "time", lambda: now + 300)
        hv.load()
        await pilot.pause()
        assert hv.points[hv.cursor][0] == ts0


async def test_alerts_tab_keeps_position_on_refresh(tmp_path):
    from spike_log.tui.alerts_view import AlertsView

    st = Store(tmp_path / "h.db")
    now = time.time()
    for i in range(200):
        st.add_alert(now - 600 - i * 60, "cpu", "system", 90, 85, f"alert {i}")
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 40)) as pilot:
        await pilot.press("3")
        await pilot.pause()
        table = app.query_one("#alerts-table")
        table.focus()
        for _ in range(60):
            await pilot.press("down")
        await pilot.pause()
        scroll = table.scroll_y
        assert table.cursor_row == 60 and scroll > 0
        app.query_one(AlertsView).load()
        await pilot.pause()
        assert table.cursor_row == 60 and table.scroll_y == scroll
        st.add_alert(now, "cpu", "system", 95, 85, "newest")
        app.query_one(AlertsView).load()
        await pilot.pause()
        await pilot.pause()
        assert table.cursor_row == 61, "still on the same alert"
        assert "alert 60" in str(table.get_row_at(table.cursor_row))


async def test_live_selection_follows_the_app(tmp_path):
    from spike_log.collector import AppUsage
    from spike_log.tui.app_history import AppHistoryScreen
    from spike_log.tui.live import LiveView

    first = snap(1, apps=[AppUsage("Alpha", 50.0, 100 * MB, 1), AppUsage("Beta", 10.0, 100 * MB, 1)])
    second = snap(2, apps=[AppUsage("Alpha", 5.0, 100 * MB, 1), AppUsage("Beta", 60.0, 100 * MB, 1)])
    current = {"snap": first}
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: current["snap"]
        lv.refresh_data()
        table = app.query_one("#live-apps")
        table.focus()
        await pilot.pause()
        assert lv._shown[table.cursor_row][0] == "Alpha"
        current["snap"] = second
        lv.refresh_data()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, AppHistoryScreen) and app.screen.app_name == "Alpha"


async def test_settings_rejects_out_of_range_and_reloads_hand_edits(tmp_path):
    import os

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        app.query_one("#live_interval").value = "0"
        app.query_one("#save").press()
        await pilot.pause()
        assert "Not saved" in str(app.query_one("#settings-msg").render())
        from spike_log import paths

        p = paths.config_file()
        cfg = config.load()
        cfg.alerts.cpu.threshold = 42
        config.save(cfg)
        os.utime(p, (1, 1))
        await pilot.press("1", "4")
        await pilot.pause()
        assert app.query_one("#cpu-threshold").value == "42"



async def test_settings_card_time_saves_and_keeps_a_hand_edited_value(tmp_path):
    import os

    from spike_log import paths

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#card_seconds"))
        select = app.query_one("#card_seconds")
        assert select.value == 0
        select.value = 30
        app.query_one("#save").press()
        await _until(pilot, lambda: config.load().alerts.card_seconds == 30)
        cfg = config.load()
        cfg.alerts.card_seconds = 45
        config.save(cfg)
        os.utime(paths.config_file(), (1, 1))
        await pilot.press("1", "4")
        await _until(pilot, lambda: app.query_one("#card_seconds").value == 45)
        app.query_one("#save").press()
        await pilot.pause()
        assert config.load().alerts.card_seconds == 45

async def test_versions_are_shown_and_a_stale_menu_bar_app_is_flagged(tmp_path, monkeypatch):
    from spike_log import __version__, control
    from spike_log.tui import collector_tab

    running = {"version": "0.1.0"}
    monkeypatch.setattr(collector_tab.control, "status",
                        lambda: control.Status(True, 123, None, False, False, running["version"]))
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(150, 50)) as pilot:
        assert f"v{__version__}" in app.sub_title
        await pilot.press("5")
        await pilot.pause()
        status = str(app.query_one("#mb-status").render())
        assert "version 0.1.0" in status and "Stop, then Start" in status
        running["version"] = __version__
        app.query_one(collector_tab.CollectorView).refresh_status()
        await pilot.pause()
        assert "Stop, then Start" not in str(app.query_one("#mb-status").render())


async def _until(pilot, cond, limit: float = 15.0) -> None:
    deadline = time.monotonic() + limit
    while not cond():
        screen = pilot.app.screen
        assert time.monotonic() < deadline, (
            f"timed out on {screen!r}, stage={getattr(screen, 'stage', None)!r}")
        await pilot.pause(0.05)


def _cancel_focused(app) -> bool:
    """Textual moves focus on the next turn of the event loop, after the dialog has changed stage."""
    return app.focused is not None and app.focused.id == "cancel"


async def _press(pilot, selector: str) -> None:
    """Press a dialog button directly instead of clicking its position (D-041)."""
    await pilot.pause()
    pilot.app.screen.query_one(selector).press()
    await pilot.pause()


async def test_quit_dialog_confirms_then_quits_and_records(tmp_path, sleeper):
    from spike_log.tui.quit_dialog import QuitDialog

    proc = sleeper()
    store = seeded_store(tmp_path)
    app = SpikeLogApp(store=store)
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(sleeper.name, "CPU 0.0%")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm"
                     and _cancel_focused(app))
        text = str(app.screen.query_one("#quit-text").render())
        assert str(proc.pid) in text and "SIGTERM" in text
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))
        assert proc.poll() is None

        app.open_quit_dialog(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm")
        await _press(pilot, "#go")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))
        assert proc.wait(5) == -15
        rows = store.process_actions(0)
        assert [(r["app"], r["action"]) for r in rows] == [(sleeper.name, "quit")]
        assert rows[0]["result"].endswith("ended")

        await pilot.press("3")
        await pilot.pause()
        table = app.query_one("#alerts-table")
        assert any(str(table.get_row_at(i)[1]) == "You: quit" for i in range(table.row_count))
        assert "1 quit by you" in table.border_title


async def test_quit_dialog_offers_force_quit(tmp_path, sleeper, monkeypatch):
    from spike_log.tui import quit_dialog

    monkeypatch.setattr(quit_dialog, "GRACE_SECONDS", 0.5)
    proc = sleeper(ignore_term=True)
    store = seeded_store(tmp_path)
    app = SpikeLogApp(store=store)
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, quit_dialog.QuitDialog) and app.screen.stage == "confirm")
        await _press(pilot, "#go")
        await _until(pilot, lambda: getattr(app.screen, "stage", None) == "force" and _cancel_focused(app))
        assert proc.poll() is None
        assert "Unsaved work will be lost" in str(app.screen.query_one("#quit-text").render())
        await _press(pilot, "#go")
        await _until(pilot, lambda: not isinstance(app.screen, quit_dialog.QuitDialog))
        assert proc.wait(5) == -9
        assert [r["action"] for r in store.process_actions(0)] == ["force quit", "quit"]


async def test_quit_dialog_refuses_protected_apps(tmp_path):
    from spike_log.tui.quit_dialog import QuitDialog

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog("loginwindow")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "done")
        assert "logs you out" in str(app.screen.query_one("#quit-text").render())
        assert not app.screen.query_one("#go").display
        await pilot.press("enter")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))


async def test_app_history_screen_has_a_kill_button(tmp_path, sleeper):
    from spike_log.tui.app_history import AppHistoryScreen
    from spike_log.tui.live import LiveView
    from spike_log.tui.quit_dialog import QuitDialog

    assert any(b.description == "Kill-it" for b in LiveView.BINDINGS)
    proc = sleeper()
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_app_history(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen) and app.screen.query("#ah-kill"))
        await pilot.pause()
        button = app.screen.query_one("#ah-kill")
        assert str(button.label) == "Kill-it" and not button.can_focus
        await pilot.click("#ah-kill")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm"
                     and _cancel_focused(app))
        assert app.screen.app_name == sleeper.name
        await pilot.press("escape")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))
        await pilot.press("k")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog))
        await pilot.press("escape")
        await pilot.pause()
        assert proc.poll() is None


async def test_live_table_marks_the_sort_column(tmp_path):
    from spike_log.tui.live import LiveView

    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(1.5)
        table = app.query_one("#live-apps")

        def header() -> str:
            return "".join(seg.text for seg in table.render_line(0))

        assert app.query_one(LiveView).sort_by == "cpu"
        assert "CPU % ▼" in header() and "Memory ▼" not in header()
        table.focus()
        await pilot.press("s")
        await pilot.pause()
        assert "Memory ▼" in header() and "CPU % ▼" not in header()
        await pilot.press("s")
        await pilot.pause()
        assert "CPU % ▼" in header() and "Memory ▼" not in header()


async def test_live_table_shows_owner_and_hides_root(tmp_path):
    from spike_log.collector import AppUsage
    from spike_log.tui.live import LiveView

    owned = [AppUsage("Safari", 20.0, 100 * MB, 3, owner="me"),
             AppUsage("launchd", 10.0, 50 * MB, 1, owner="root"),
             AppUsage("Safari", 5.0, 10 * MB, 1, owner="root")]
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: snap(1, by_owner=owned)
        lv.refresh_data()
        await pilot.pause()
        table = app.query_one("#live-apps")
        assert "Owner" in "".join(seg.text for seg in table.render_line(0))
        assert [r[:2] for r in lv._shown] == [("Safari", "me"), ("launchd", "root"), ("Safari", "root")]
        table.focus()
        await _until(pilot, lambda: table.has_focus)
        await pilot.press("r")
        await _until(pilot, lambda: table.row_count == 1)
        assert [r[:2] for r in lv._shown] == [("Safari", "me")], "root's rows still listed"
        assert "root hidden" in str(table.border_title)
        await pilot.press("r")
        await _until(pilot, lambda: table.row_count == 3)


async def test_dashboard_opens_on_a_damaged_history_file():
    from spike_log import paths

    paths.db_file().parent.mkdir(parents=True, exist_ok=True)
    paths.db_file().write_bytes(b"not a database" * 1000)
    app = SpikeLogApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await _until(pilot, lambda: any("damaged" in str(n.message) for n in app._notifications))
        for key in "2345":
            await pilot.press(key)
            await pilot.pause()
        assert app.query_one("#alerts-table").row_count == 0


async def test_history_aggregate_toggle(tmp_path):
    from textual.widgets import TabbedContent

    from spike_log.tui.app_history import AppHistoryScreen

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        hv = app.query_one(HistoryView)
        table = app.query_one("#rank-cpu")
        await _until(pilot, lambda: table.row_count == 2)
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        table.focus()
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 3600 and "From" in str(table.columns[list(table.columns)[1]].label))
        assert table.row_count >= 2
        assert app.query_one("#hist-agg").value == 3600
        first = table.get_row_at(0)
        assert str(first[0]) in ("Safari", "Xcode") and int(str(first[2])) > 0
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 86400)
        assert table.row_count in (2, 4)
        assert sum(int(str(table.get_row_at(i)[2])) for i in range(table.row_count)) == 400
        table.move_cursor(row=1)
        hv.load()
        await pilot.pause()
        assert table.cursor_row == 1
        await pilot.press("enter")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))
        assert app.screen.app_name in ("Safari", "Xcode")
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, AppHistoryScreen))
        app.query_one("#hist-agg").value = 0
        await _until(pilot, lambda: hv.aggregate == 0 and table.row_count == 2)
        assert str(table.columns[list(table.columns)[-1]].label) == "Times in top"


async def test_history_aggregate_shows_app_names_as_written(tmp_path):
    from textual.widgets import TabbedContent

    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    name = "[red]Evil[/] [link=x]app[/link]"
    st.add_snapshot(snap(time.time() - 60, apps=[AppUsage(name, 50.0, MB, 1)]), top_n=5)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        hv = app.query_one(HistoryView)
        table = app.query_one("#rank-cpu")
        await _until(pilot, lambda: table.row_count == 1)
        hv.query_one("#hist-agg").value = 3600
        await _until(pilot, lambda: hv.aggregate == 3600 and table.row_count == 1
                     and str(table.columns[list(table.columns)[1]].label) == "From")
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        await _until(pilot, lambda: name in table.render_line(1).text)


MARKUP_NAMES = ["[/]", "Foo[/b]", "[@click=app.quit]Evil[/]", "[$accent]Tint", "[B]Caps[/B]", "back\\"]


def _table_text(table) -> str:
    return "\n".join("".join(seg.text for seg in table.render_line(y)) for y in range(table.row_count + 1))


async def test_live_tab_shows_markup_like_names_as_written(tmp_path):
    from dataclasses import replace

    from spike_log.collector import AppUsage
    from spike_log.tui.live import LiveView

    apps = [AppUsage(name, 50.0 - i, 100 * MB, 1, owner="me") for i, name in enumerate(MARKUP_NAMES)]
    base = snap(1, apps=apps, by_owner=apps)
    shot = replace(base, disks=[replace(base.disks[0], label="[/]")])
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: shot
        lv.refresh_data()
        await pilot.pause()
        table = app.query_one("#live-apps")
        await _until(pilot, lambda: table.row_count == len(MARKUP_NAMES))
        shown = _table_text(table)
        assert app.is_running, "a markup-like name ended the dashboard"
        for name in MARKUP_NAMES:
            assert name in shown, f"{name!r} not shown as written"
        assert "[/]" in str(app.query_one("#live-disks").render()), "volume name not shown as written"


async def test_stored_markup_like_names_are_shown_as_written(tmp_path):
    from spike_log.collector import AppUsage
    from spike_log.store import record_process_action
    from spike_log.tui.app_history import AppHistoryScreen

    st = Store(tmp_path / "h.db")
    now = time.time()
    apps = [AppUsage(name, 50.0, 100 * MB, 1) for name in MARKUP_NAMES]
    for i in range(20):
        st.add_snapshot(snap(now - 600 + i * 18, apps=apps), top_n=len(apps))
    for start in (now - 400, now - 300):
        sid = st.open_spike("app_cpu", "[/]", start, 90, [{"app": "[/]", "cpu": 90, "rss": 1, "kind": "cpu"}])
        st.close_spike(sid, start + 50)
    st.add_alert(now - 250, "app_cpu", "[/]", 90, 80, "[/]: 90% CPU (limit 80%)")
    record_process_action(st.path, "Foo[/b]", "quit", [1], "[red]ended")
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        await pilot.pause()
        spikes = app.query_one("#spikes")
        await _until(pilot, lambda: spikes.row_count == 2)
        assert "[/]" in _table_text(spikes)
        hv = app.query_one(HistoryView)
        hv.move_cursor(0)
        assert "[@click=app.quit]Evil[/]" in str(app.query_one("#hist-detail").render())
        spikes.focus()
        await _until(pilot, lambda: spikes.has_focus)
        await pilot.press("down")
        await _until(pilot, lambda: "Apps at the peak" in str(app.query_one("#hist-detail").render()))
        assert "App CPU — [/]" in str(app.query_one("#hist-detail").render())
        from textual.widgets import TabbedContent

        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        rank = app.query_one("#rank-cpu")
        await _until(pilot, lambda: rank.row_count == len(MARKUP_NAMES) and "Foo[/b]" in _table_text(rank))
        ranking = _table_text(rank)
        for name in MARKUP_NAMES:
            assert name in ranking, f"{name!r} not shown as written in the ranking"
        await pilot.press("3")
        await pilot.pause()
        alerts = _table_text(app.query_one("#alerts-table"))
        assert "[/]: 90% CPU" in alerts and "Foo[/b]" in alerts and "[red]ended" in alerts
        app.open_app_history("[@click=app.quit]Evil[/]")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))
        await pilot.pause()
        assert "[@click=app.quit]Evil[/]" in str(app.screen.query_one("#ah-title").render())
        assert app.is_running, "a stored markup-like name ended the dashboard"


async def test_quit_dialog_shows_command_lines_as_written(tmp_path, monkeypatch):
    from spike_log import proccontrol
    from spike_log.tui.quit_dialog import QuitDialog

    name = "[$accent]Tint"
    procs = [proccontrol.Proc(901, 0.0, "a", "a [#000000 on #000000]", own=True, main=False),
             proccontrol.Proc(902, 0.0, "b", "b [@click=app.quit]x[/]", own=True, main=False),
             proccontrol.Proc(903, 0.0, "c", "c", own=False, main=False)]
    monkeypatch.setattr(proccontrol, "plan", lambda app_name: proccontrol.Plan(app_name, procs))
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(name, "CPU [/]")
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm")
        text = str(app.screen.query_one("#quit-text").render())
        assert "a [#000000 on #000000]" in text and "b [@click=app.quit]x[/]" in text
        assert "902" in text and f"1 process of {name} run as another user" in text, \
            "a command line hid the lines after it"
        assert "CPU [/]" in text
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))


async def test_settings_shows_markup_like_input_in_its_error(tmp_path):
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await pilot.pause()
        app.query_one("#live_interval").value = "[/]"
        app.query_one("#save").press()
        await pilot.pause()
        assert "'[/]' is not a number" in str(app.query_one("#settings-msg").render())


async def test_live_filter_narrows_the_app_table(tmp_path):
    from textual.widgets import TabbedContent

    from spike_log.collector import AppUsage
    from spike_log.tui.live import LiveView

    apps = [AppUsage("Safari", 30.0, 100 * MB, 1), AppUsage("Xcode", 20.0, 100 * MB, 1),
            AppUsage("Safari Web Content", 10.0, 100 * MB, 1)]
    app = SpikeLogApp(store=Store(tmp_path / "h.db"))
    async with app.run_test(size=(160, 50)) as pilot:
        lv = app.query_one(LiveView)
        lv.collector.sample = lambda: snap(1, apps=apps)
        lv.refresh_data()
        table = app.query_one("#live-apps")
        box = app.query_one("#live-filter")
        await _until(pilot, lambda: table.row_count == 3)
        table.focus()
        await _until(pilot, lambda: table.has_focus)
        await pilot.press("slash")
        await _until(pilot, lambda: box.has_focus)
        await pilot.press(*"SAFARI")
        await _until(pilot, lambda: table.row_count == 2)
        assert [r[0] for r in lv._shown] == ["Safari", "Safari Web Content"]
        assert "2 matching the filter" in str(table.border_title)
        lv.refresh_data()
        await pilot.pause()
        assert [r[0] for r in lv._shown] == ["Safari", "Safari Web Content"], "a tick dropped the filter"
        await pilot.press("enter")
        await _until(pilot, lambda: table.has_focus)
        await pilot.press("escape")
        await _until(pilot, lambda: table.row_count == 3 and box.value == "")
        await pilot.press("slash")
        await _until(pilot, lambda: box.has_focus)
        await pilot.press(*"nothing")
        await _until(pilot, lambda: table.row_count == 0)
        await pilot.press("escape")
        await _until(pilot, lambda: table.row_count == 3 and table.has_focus)
        assert app.is_running
        await pilot.press("2")
        await _until(pilot, lambda: app.query_one(TabbedContent).active == "history")
        await pilot.pause(0.3)
        assert app.query_one(TabbedContent).active == "history", "focus pulled the Live tab back"


async def test_history_filter_narrows_spikes_and_rankings(tmp_path):
    from textual.widgets import TabbedContent

    st = seeded_store(tmp_path)
    now = time.time()
    st.open_spike("app_cpu", "Safari", now - 300, 150, [])
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        hv = app.query_one(HistoryView)
        spikes, rank = app.query_one("#spikes"), app.query_one("#rank-cpu")
        box = app.query_one("#hist-filter")
        await _until(pilot, lambda: spikes.row_count == 2 and rank.row_count == 2)
        await pilot.press("slash")
        await _until(pilot, lambda: box.has_focus)
        await pilot.press(*"xc")
        await _until(pilot, lambda: spikes.row_count == 1 and rank.row_count == 1)
        assert str(rank.get_row_at(0)[0]) == "Xcode"
        assert "about the filtered apps" in str(spikes.border_title)
        hv.load()
        await pilot.pause()
        assert rank.row_count == 1, "a reload dropped the filter"
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        await pilot.press("enter")
        await _until(pilot, lambda: rank.has_focus)
        await pilot.press("escape")
        await _until(pilot, lambda: box.value == "" and spikes.row_count == 2 and rank.row_count == 2)


async def test_filter_key_does_nothing_outside_live_and_history(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("3")
        await pilot.pause()
        await pilot.press("slash")
        await pilot.pause()
        assert app.query_one("#live-filter").value == "" and not app.query_one("#live-filter").has_focus
        assert not app.query_one("#hist-filter").has_focus


async def test_history_filter_narrows_aggregated_rows(tmp_path):
    from textual.widgets import TabbedContent

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press("2")
        hv = app.query_one(HistoryView)
        rank, box = app.query_one("#rank-cpu"), app.query_one("#hist-filter")
        await _until(pilot, lambda: rank.row_count == 2)
        app.query_one("#hist-tabs", TabbedContent).active = "tab-rank-cpu"
        rank.focus()
        await _until(pilot, lambda: rank.has_focus)
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 3600 and "From" in str(rank.columns[list(rank.columns)[1]].label))
        everything = rank.row_count
        apps = {str(rank.get_row_at(i)[0]) for i in range(everything)}
        assert apps == {"Safari", "Xcode"}
        await pilot.press("slash")
        await _until(pilot, lambda: box.has_focus)
        await pilot.press(*"xC")
        await _until(pilot, lambda: 0 < rank.row_count < everything)
        assert {str(rank.get_row_at(i)[0]) for i in range(rank.row_count)} == {"Xcode"}
        await pilot.press("enter")
        await _until(pilot, lambda: rank.has_focus)
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 86400 and rank.row_count > 0)
        assert {str(rank.get_row_at(i)[0]) for i in range(rank.row_count)} == {"Xcode"}
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 0 and rank.row_count == 1)
        assert str(rank.get_row_at(0)[0]) == "Xcode"
        await pilot.press("a")
        await _until(pilot, lambda: hv.aggregate == 3600 and 0 < rank.row_count < everything)
        await pilot.press("escape")
        await _until(pilot, lambda: box.value == "" and rank.row_count == everything)


async def test_settings_lists_ignored_apps_removes_one_and_keeps_the_rest(tmp_path):
    from textual.widgets import Button

    cfg = config.load()
    cfg.alerts.ignore_apps = ["[/]", "Zed", "Alpha", "[bold]x"]
    config.save(cfg)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: len(app.query("#ignored-list .remove")) == 4)
        assert [b.name for b in app.query("#ignored-list .remove")] == ["[/]", "Zed", "Alpha", "[bold]x"]
        app.query("#ignored-list .remove").first(Button).press()
        await _until(pilot, lambda: len(app.query("#ignored-list .remove")) == 3)
        added = config.load()
        added.alerts.ignore_apps.append("Added meanwhile")
        config.save(added)
        app.query_one("#cpu-threshold").value = "70"
        app.query_one("#save").press()
        await _until(pilot, lambda: config.load().alerts.cpu.threshold == 70)
        assert config.load().alerts.ignore_apps == ["Zed", "Alpha", "[bold]x", "Added meanwhile"]
        assert "Saved" in str(app.query_one("#settings-msg").render())


async def test_settings_save_without_touching_the_list_keeps_order(tmp_path):
    cfg = config.load()
    cfg.alerts.ignore_apps = ["Zed", "Alpha", "Mid"]
    config.save(cfg)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#save"))
        app.query_one("#cpu-threshold").value = "71"
        app.query_one("#save").press()
        await _until(pilot, lambda: config.load().alerts.cpu.threshold == 71)
        assert config.load().alerts.ignore_apps == ["Zed", "Alpha", "Mid"]


async def test_settings_reset_to_defaults_empties_the_ignored_list(tmp_path):
    cfg = config.load()
    cfg.alerts.ignore_apps = ["Zed"]
    config.save(cfg)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: len(app.query("#ignored-list .remove")) == 1)
        app.query_one("#defaults").press()
        await _until(pilot, lambda: len(app.query("#ignored-list .remove")) == 0)
        assert config.load().alerts.ignore_apps == []
        assert "ignored apps" in str(app.query_one("#settings-msg").render())


async def test_settings_has_a_row_and_unit_for_every_rule(tmp_path):
    from spike_log.alerts import RULE_LABELS
    from spike_log.tui.settings import UNITS

    assert set(config.RULE_NAMES) <= set(RULE_LABELS) and set(config.RULE_NAMES) == set(UNITS)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#save"))
        for name in config.RULE_NAMES:
            assert app.query_one(f"#{name}-enabled").value is True
        assert all(len(u) <= 17 for u in UNITS.values())


async def test_settings_switches_save_each_rule_and_keep_other_fields(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#save"))
        for name in config.RULE_NAMES:
            app.query_one(f"#{name}-enabled").value = False
        app.query_one("#cpu-threshold").value = "70"
        app.query_one("#save").press()
        await _until(pilot, lambda: not config.load().alerts.cpu.enabled)
        cfg = config.load()
        assert [getattr(cfg.alerts, n).enabled for n in config.RULE_NAMES] == [False] * len(config.RULE_NAMES)
        assert cfg.alerts.cpu.threshold == 70
        assert cfg.alerts.memory.threshold == 90
        assert cfg.alerts.disk_free.cooldown == 3600
        app.query_one("#cpu-enabled").value = True
        app.query_one("#save").press()
        await _until(pilot, lambda: config.load().alerts.cpu.enabled)
        assert not config.load().alerts.memory.enabled


async def test_settings_reset_turns_every_rule_back_on(tmp_path):
    cfg = config.Config()
    for name in config.RULE_NAMES:
        getattr(cfg.alerts, name).enabled = False
    config.save(cfg)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#defaults"))
        assert app.query_one("#cpu-enabled").value is False
        app.query_one("#defaults").press()
        await _until(pilot, lambda: all(config.load().alerts.__dict__[n].enabled for n in config.RULE_NAMES))
        assert all(app.query_one(f"#{n}-enabled").value for n in config.RULE_NAMES)


async def test_settings_shows_a_hand_edited_switch_and_save_keeps_it(tmp_path):
    import os

    from spike_log import paths

    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#save"))
        assert app.query_one("#app_cpu-enabled").value is True
        cfg = config.load()
        cfg.alerts.app_cpu.enabled = False
        cfg.alerts.cpu.threshold = 55
        config.save(cfg)
        os.utime(paths.config_file(), (1, 1))
        await pilot.press("1", "4")
        await _until(pilot, lambda: app.query_one("#app_cpu-enabled").value is False)
        app.query_one("#memory-threshold").value = "80"
        app.query_one("#save").press()
        await _until(pilot, lambda: config.load().alerts.memory.threshold == 80)
        saved = config.load()
        assert saved.alerts.app_cpu.enabled is False
        assert saved.alerts.cpu.threshold == 55


async def test_pressure_switch_is_greyed_out_while_memory_is_off(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query("#save"))
        assert app.query_one("#pressure").disabled is False
        app.query_one("#memory-enabled").value = False
        await _until(pilot, lambda: app.query_one("#pressure").disabled)
        app.query_one("#memory-enabled").value = True
        await _until(pilot, lambda: not app.query_one("#pressure").disabled)


def test_yesterday_bounds_follow_the_local_day(monkeypatch):
    import os
    from datetime import datetime

    from spike_log.tui.history import yesterday_bounds

    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        for day, hours in (("2026-03-09", 23), ("2026-11-02", 25), ("2026-06-10", 24)):
            now = datetime.fromisoformat(f"{day}T00:00:30").timestamp()
            start, end = yesterday_bounds(now)
            assert (end - start) / 3600 == hours, day
            assert datetime.fromtimestamp(end).isoformat() == f"{day}T00:00:00"
        late = datetime.fromisoformat("2026-06-10T23:59:59").timestamp()
        assert yesterday_bounds(late) == yesterday_bounds(late - 3600)
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
        assert os.environ.get("TZ") is None


def test_daily_line_texts():
    from spike_log.store import DaySummary
    from spike_log.tui.history import daily_line

    assert daily_line(DaySummary(0, 0, None)).plain == "Yesterday: no data"
    assert daily_line(DaySummary(5, 0, None)).plain == "Yesterday: no spikes"
    assert daily_line(DaySummary(5, 1, "Safari")).plain == "Yesterday: 1 spike, mostly Safari"
    assert daily_line(DaySummary(5, 4, "Chrome")).plain == "Yesterday: 4 spikes, mostly Chrome"
    assert daily_line(DaySummary(5, 2, None)).plain == "Yesterday: 2 spikes"
    for name in MARKUP_NAMES:
        assert daily_line(DaySummary(5, 2, name)).plain == f"Yesterday: 2 spikes, mostly {name}"


class CountingStore(Store):
    queries = 0

    def day_summary(self, start, end):
        self.queries += 1
        return super().day_summary(start, end)


async def test_history_daily_line(tmp_path, monkeypatch):
    from datetime import datetime

    from spike_log.tui import history

    st = CountingStore(tmp_path / "h.db")
    noon = datetime.fromisoformat("2026-06-10T12:00:00").timestamp()
    yesterday = noon - 86400
    st.add_snapshot(snap(yesterday), top_n=5)
    st.open_spike("cpu", "system", yesterday, 90, [{"app": "[bold]x", "cpu": 1, "rss": 1, "kind": "cpu"}])
    monkeypatch.setattr(history.time, "time", lambda: noon)
    app = SpikeLogApp(store=st)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.5)
        assert st.queries == 0, "queried while History was hidden"
        daily = app.query_one("#hist-daily")
        await pilot.press("2")
        await _until(pilot, lambda: "Yesterday" in str(daily.render()))
        assert str(daily.render()) == "Yesterday: 1 spike, mostly [bold]x"
        app.query_one("#hist-range").value = 3600
        app.query_one("#hist-agg").value = 3600
        app.query_one("#hist-filter").value = "zzz"
        await pilot.pause(0.3)
        assert str(daily.render()) == "Yesterday: 1 spike, mostly [bold]x"
        monkeypatch.setattr(history.time, "time", lambda: noon + 86400)
        app.query_one(HistoryView).load()
        await _until(pilot, lambda: "no data" in str(daily.render()))
        await pilot.press("1")
        queries = st.queries
        await pilot.pause(0.3)
        assert st.queries == queries


async def test_history_daily_line_on_a_damaged_file():
    from spike_log import paths

    paths.db_file().parent.mkdir(parents=True, exist_ok=True)
    paths.db_file().write_bytes(b"not a database" * 1000)
    app = SpikeLogApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("2")
        await _until(pilot, lambda: "Yesterday: no data" in str(app.query_one("#hist-daily").render()))
