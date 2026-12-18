import re
from pathlib import Path

import pytest
from textual.widgets import DataTable, Input, Select

from helpers import snap
from spike_log.collector import AppUsage, Collector
from spike_log.tui import keys_help
from spike_log.tui.app import SpikeLogApp
from spike_log.tui.app_history import AppHistoryScreen
from spike_log.tui.keys_help import KeysScreen
from spike_log.tui.live import LiveView
from spike_log.tui.quit_dialog import QuitDialog
from test_tui import _until, seeded_store

USAGE = Path(__file__).resolve().parents[1] / "docs" / "guides" / "usage.md"
DOC_NAMES = {"Esc": "escape", "Enter": "enter", "/": "slash", "?": "question_mark", "←": "left", "→": "right"}


def doc_keys() -> set[str]:
    keys: set[str] = set()
    table = USAGE.read_text(encoding="utf-8").split("| Key | Where | Does |")[1].split("\n\n")[0]
    for line in table.splitlines()[2:]:
        cell = line.split("|")[1].strip()
        names = re.findall(r"\*\*(.+?)\*\*", cell)
        if re.fullmatch(r"\*\*(\d)\*\*-\*\*(\d)\*\*", cell):
            keys.update(str(n) for n in range(int(names[0]), int(names[1]) + 1))
            continue
        found = {DOC_NAMES.get(n, n) for n in names}
        keys.update(found)
        if "with shift" in cell:
            keys.update(f"shift+{k}" for k in found)
    return keys


def listed_keys() -> set[str]:
    return {k for row in keys_help.all_rows() for k in row.keys}


def test_the_list_and_the_usage_table_name_the_same_keys():
    doc, code = doc_keys(), listed_keys()
    assert code - doc == set(), f"keys in the code but not in usage.md: {sorted(code - doc)}"
    assert doc - code == set(), f"keys in usage.md but not in the list: {sorted(doc - code)}"


def test_every_binding_is_in_the_list():
    bindings = [*SpikeLogApp.BINDINGS, *keys_help.LiveView.BINDINGS, *keys_help.HistoryView.BINDINGS,
                *keys_help.Chart.BINDINGS, *AppHistoryScreen.BINDINGS]
    wanted = {k for b in bindings for k in b.key.split(",")}
    assert wanted <= listed_keys()


def test_tabs_do_not_list_each_others_keys():
    live = {k for _, rows in keys_help.sections("live") for r in rows for k in r.keys}
    history = {k for _, rows in keys_help.sections("history") for r in rows for k in r.keys}
    alerts = {k for _, rows in keys_help.sections("alerts") for r in rows for k in r.keys}
    assert {"s", "k"} <= live and not {"a", "left"} & live
    assert {"a", "left"} <= history and not {"s", "k"} & history
    assert alerts == {"q", "1", "2", "3", "4", "5", "question_mark"}


def shown_text(app) -> str:
    return str(app.screen.query_one("#keys-list").render())


@pytest.mark.parametrize(("key", "tab", "expected"), [
    ("1", "live", ["Sort CPU/Mem", "Kill-it", "Enter"]),
    ("2", "history", ["Aggregate", "Reload", "Cursor earlier", "Shift+←"]),
    ("3", "alerts", ["Switch tab"]),
    ("4", "settings", ["Switch tab"]),
    ("5", "collector", ["Switch tab"]),
])
async def test_question_mark_lists_the_keys_of_each_tab(tmp_path, key, tab, expected):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.press(key)
        await _until(pilot, lambda: app.query_one("TabbedContent").active == tab)
        await pilot.press("question_mark")
        await _until(pilot, lambda: isinstance(app.screen, KeysScreen))
        text = shown_text(app)
        assert all(want in text for want in expected), text
        assert "Quit" in text and "1-5" in text and "Keys" in text
        assert ("Filter apps" in text) == (tab in ("live", "history"))
        await pilot.press("question_mark")
        await _until(pilot, lambda: not isinstance(app.screen, KeysScreen))


async def test_escape_closes_and_focus_and_the_view_stay_put(tmp_path, monkeypatch):
    steady = snap(1, apps=[AppUsage(f"App{i}", 50.0 - i, 100 * 2**20, 1) for i in range(5)])
    monkeypatch.setattr(Collector, "sample", lambda self: steady)
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await _until(pilot, lambda: app.query_one("#live-apps").row_count == 5)
        table = app.query_one("#live-apps", DataTable)
        live = app.query_one(LiveView)
        table.focus()
        await _until(pilot, lambda: table.has_focus)
        await pilot.press("down")
        await _until(pilot, lambda: table.cursor_row == 1)
        before = (table.cursor_row, table.scroll_y, app.focused, live._shown[1][0])
        await pilot.press("question_mark")
        await _until(pilot, lambda: isinstance(app.screen, KeysScreen))
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, KeysScreen) and app.focused is table)
        assert (table.cursor_row, table.scroll_y, app.focused, live._shown[table.cursor_row][0]) == before


async def type_question_mark_in_the_filter(app, pilot, key, name, box_id):
    await pilot.press(key)
    await _until(pilot, lambda: app.query_one("TabbedContent").active == name)
    box = app.query_one(box_id, Input)
    await _until(pilot, lambda: box.region.area > 0)
    await pilot.press("slash")
    await _until(pilot, lambda: box.has_focus)
    await pilot.press("a", "question_mark")
    await _until(pilot, lambda: box.value == "a?")
    assert not isinstance(app.screen, KeysScreen)
    await pilot.press("escape")
    await _until(pilot, lambda: box.value == "" and not box.has_focus)


async def test_question_mark_is_text_in_the_filter_boxes(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await type_question_mark_in_the_filter(app, pilot, "1", "live", "#live-filter")
        await type_question_mark_in_the_filter(app, pilot, "2", "history", "#hist-filter")


async def test_question_mark_is_text_in_a_settings_input_and_an_open_select_list(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.press("4")
        await _until(pilot, lambda: app.query_one("TabbedContent").active == "settings")
        box = app.query_one("#cpu-threshold", Input)
        box.focus()
        await _until(pilot, lambda: app.focused is box)
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert not isinstance(app.screen, KeysScreen)
        assert app.check_action("show_keys", ()) is False
        select = app.query_one("#card_seconds", Select)
        select.focus()
        await _until(pilot, lambda: app.focused is not None and select in (app.focused, *app.focused.ancestors))
        assert app.check_action("show_keys", ()) is True
        await pilot.press("enter")
        await _until(pilot, lambda: select.expanded and type(app.focused).__name__ == "SelectOverlay")
        assert app.check_action("show_keys", ()) is False
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert not isinstance(app.screen, KeysScreen) and select.expanded


async def test_the_list_opens_over_an_apps_history_screen(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await _until(pilot, lambda: app.query_one("#live-apps").row_count > 0)
        app.query_one("#live-apps").focus()
        await pilot.press("enter")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))
        await pilot.press("question_mark")
        await _until(pilot, lambda: isinstance(app.screen, KeysScreen))
        text = shown_text(app)
        assert "Back" in text and "Kill-it" in text and "Sort CPU/Mem" not in text and "Filter" not in text
        await pilot.press("question_mark")
        await _until(pilot, lambda: isinstance(app.screen, AppHistoryScreen))


async def test_the_list_is_not_offered_in_the_quit_dialog(tmp_path, sleeper):
    sleeper()
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        app.open_quit_dialog(sleeper.name)
        await _until(pilot, lambda: isinstance(app.screen, QuitDialog) and app.screen.stage == "confirm"
                     and app.focused is not None and app.focused.id == "cancel")
        await pilot.press("question_mark")
        await pilot.pause(0.2)
        assert isinstance(app.screen, QuitDialog) and app.focused.id == "cancel"
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, QuitDialog))


async def test_the_tabs_keep_refreshing_under_the_list_without_moving(tmp_path):
    app = SpikeLogApp(store=seeded_store(tmp_path))
    async with app.run_test(size=(160, 50)) as pilot:
        await _until(pilot, lambda: app.query_one("#live-apps").row_count > 1)
        table = app.query_one("#live-apps", DataTable)
        table.focus()
        await pilot.press("slash")
        await pilot.press("s")
        box = app.query_one("#live-filter", Input)
        await _until(pilot, lambda: box.value == "s")
        await pilot.press("enter")
        await pilot.press("question_mark")
        await _until(pilot, lambda: isinstance(app.screen, KeysScreen))
        app.query_one("LiveView").refresh_data()
        await pilot.pause(0.3)
        await pilot.press("escape")
        await _until(pilot, lambda: not isinstance(app.screen, KeysScreen))
        assert box.value == "s" and table.cursor_row >= 0
