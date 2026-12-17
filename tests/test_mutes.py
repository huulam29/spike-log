import json
import logging
import os
import threading
import time
from datetime import datetime

import pytest

from spike_log import cli, mutes, paths
from spike_log.mutes import FOREVER, Mutes


@pytest.fixture
def tz(monkeypatch):
    old = os.environ.get("TZ")

    def use(name):
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield use
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def local(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi).timestamp()


def test_nothing_is_muted_by_default():
    assert not Mutes().is_muted("cpu", "system", 5.0)
    assert Mutes().paused_until(5.0) is None


def test_pause_ends_at_its_time_and_resume_clears_it():
    m = Mutes()
    assert m.pause_for(900, 1000.0) == 1900.0
    assert m.is_muted("cpu", "system", 1899.9) and m.paused(1500.0)
    assert not m.is_muted("cpu", "system", 1900.0)
    m.pause(FOREVER)
    assert m.paused_until(1e12) == FOREVER
    m.resume()
    assert not m.paused(0.0)


def test_snooze_and_app_mute_are_narrow():
    m = Mutes()
    m.snooze("app_cpu", "Chrome", 100)
    m.mute_app("Slack", 100)
    assert m.is_muted("app_cpu", "Chrome", 50) and not m.is_muted("app_memory_gb", "Chrome", 50)
    assert m.is_muted("app_cpu", "Slack", 50) and m.is_muted("app_memory_gb", "Slack", 50)
    assert not m.is_muted("cpu", "Slack", 50) and not m.is_muted("app_cpu", "Other", 50)
    assert not m.is_muted("app_cpu", "Chrome", 100) and not m.is_muted("app_cpu", "Slack", 100)
    m.unsnooze("app_cpu", "Chrome")
    m.unmute_app("Slack")
    assert not m.is_muted("app_cpu", "Chrome", 50) and not m.is_muted("app_cpu", "Slack", 50)


def test_resume_keeps_snoozes_and_app_mutes():
    m = Mutes()
    m.pause(FOREVER)
    m.snooze("app_cpu", "Chrome", 100)
    m.mute_app("Slack", 100)
    m.resume()
    assert m.is_muted("app_cpu", "Chrome", 50) and m.is_muted("app_cpu", "Slack", 50)


def test_until_tomorrow_is_the_next_local_midnight(tz):
    tz("America/Chicago")
    assert mutes.next_midnight(local(2026, 6, 10, 23, 59)) == local(2026, 6, 11, 0, 0)
    assert mutes.next_midnight(local(2026, 6, 10, 0, 1)) == local(2026, 6, 11, 0, 0)
    assert mutes.next_midnight(local(2026, 12, 31, 12, 0)) == local(2027, 1, 1, 0, 0)


def test_until_tomorrow_across_daylight_saving(tz):
    tz("America/New_York")
    start_day = mutes.next_midnight(local(2026, 3, 8, 0, 1))
    assert start_day == local(2026, 3, 9, 0, 0)
    assert start_day - local(2026, 3, 8, 0, 1) == 22 * 3600 + 59 * 60
    assert mutes.next_midnight(local(2026, 3, 7, 23, 59)) == local(2026, 3, 8, 0, 0)
    end_day = mutes.next_midnight(local(2026, 11, 1, 0, 1))
    assert end_day == local(2026, 11, 2, 0, 0)
    assert end_day - local(2026, 11, 1, 0, 1) == 25 * 3600 - 60


def test_describe_until(tz):
    tz("America/Chicago")
    now = local(2026, 6, 10, 13, 0)
    assert mutes.describe_until(local(2026, 6, 10, 14, 5), now) == "14:05"
    assert mutes.describe_until(local(2026, 6, 11, 0, 0), now) == "Thu 00:00"
    assert mutes.describe_until(FOREVER, now) == "resumed"


def test_save_and_load_keep_everything_and_drop_ended_entries():
    m = Mutes()
    m.pause(FOREVER)
    m.snooze("app_cpu", "Chrome", 500)
    m.snooze("app_cpu", "Old", 50)
    m.mute_app("Slack", 500)
    m.mute_app("Gone", 50)
    mutes.save(m, now=100.0)
    back = mutes.load(now=200.0)
    assert back.paused_until(200.0) == FOREVER
    assert back.snoozes(200.0) == {("app_cpu", "Chrome"): 500}
    assert back.muted_apps(200.0) == {"Slack": 500}
    assert mutes.load(now=600.0).snoozes(600.0) == {}


def test_a_timed_pause_survives_a_restart_and_ends_on_the_wall_clock():
    m = Mutes()
    m.pause_for(900, 1000.0)
    mutes.save(m, now=1000.0)
    assert mutes.load(now=1800.0).paused_until(1800.0) == 1900.0
    assert mutes.load(now=1900.0).paused_until(1900.0) is None


def test_resume_is_saved_as_no_pause():
    m = Mutes()
    m.pause(FOREVER)
    mutes.save(m, now=0.0)
    m.resume()
    mutes.save(m, now=0.0)
    assert "pause" not in json.loads(paths.mutes_file().read_text())


def test_a_missing_file_is_empty_and_silent(caplog):
    with caplog.at_level(logging.DEBUG):
        assert not mutes.load().paused(0.0)
    assert not caplog.records


@pytest.mark.parametrize("text", ["{not json", "[]", '{"pause": "soon"}', '{"snoozes": [{"rule": "x"}]}', ""])
def test_a_corrupt_file_is_ignored_with_one_warning(text, caplog):
    paths.mutes_file().parent.mkdir(parents=True, exist_ok=True)
    paths.mutes_file().write_text(text)
    with caplog.at_level(logging.DEBUG):
        m = mutes.load()
    assert not m.paused(time.time()) and not m.snoozes(0.0)
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


def test_save_leaves_no_temporary_file():
    mutes.save(Mutes())
    assert [p.name for p in paths.data_dir().iterdir()] == ["mutes.json"]


def test_threads_can_write_and_ask_at_once():
    m = Mutes()
    errors: list[Exception] = []

    def writer(n):
        try:
            for i in range(2000):
                m.snooze("app_cpu", f"a{n}-{i % 20}", i)
                m.pause_for(1, i)
                m.mute_app(f"b{n}", i)
                m.unsnooze("app_cpu", f"a{n}-{(i + 5) % 20}")
                m.to_dict(0.0)
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            for i in range(4000):
                m.is_muted("app_cpu", f"a0-{i % 20}", 5.0)
                m.snoozes(0.0)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(3)] + [threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_status_shows_the_pause(capsys):
    assert cli.status() == 0
    assert "Alerts:" not in capsys.readouterr().out
    m = Mutes()
    m.pause_for(900, time.time())
    mutes.save(m)
    cli.status()
    assert "Alerts: paused until " in capsys.readouterr().out
