import time

import pytest

from spike_log import cards


def test_stack_frames_top_right_newest_first():
    frames = cards.stack_frames((0, 0, 1440, 875), [100, 80], width=360, margin=12, gap=8)
    assert frames[0] == (1440 - 360 - 12, 875 - 12 - 100, 360, 100)
    assert frames[1] == (1068, 875 - 12 - 100 - 8 - 80, 360, 80)


@pytest.fixture
def stack():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    app = appkit.NSApplication.sharedApplication()
    app.setActivationPolicy_(appkit.NSApplicationActivationPolicyAccessory)
    opened = []
    c = cards.Cards(lambda: opened.append(1))
    c.opened = opened
    yield c
    c.dismiss_all()


def _buttons(panel):
    from AppKit import NSButton

    return {v.title(): v for v in panel.contentView().subviews() if isinstance(v, NSButton)}


def test_cards_stay_stack_and_merge_repeats(stack):
    now = time.time()
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", now)
    stack.show(("memory", "system"), "High memory", "Memory 95%", now)
    stack.show(("cpu", "system"), "High CPU", "CPU 97%", now + 600)
    assert stack.count() == 2
    top = stack._cards[0]["panel"]
    assert top.isVisible()
    texts = [v.stringValue() for v in top.contentView().subviews() if hasattr(v, "stringValue")]
    assert "High CPU (2×)" in texts and "CPU 97%" in texts
    a, b = (c["panel"].frame() for c in stack._cards)
    assert a.origin.y > b.origin.y, "newest on top"
    for i in range(6):
        stack.show(("app_cpu", f"App{i}"), "App using a lot of CPU", "x", now)
    assert stack.count() == cards.MAX_CARDS


def test_long_message_wraps_into_a_taller_card(stack):
    stack.show(("a", "1"), "Short", "One line.", 0)
    stack.show(("a", "2"), "Long", "word " * 80, 0)
    long_h, short_h = (c["panel"].frame().size.height for c in stack._cards)
    assert long_h > short_h + 40


def test_buttons_dismiss_and_open_dashboard(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    stack.show(("memory", "system"), "High memory", "Memory 95%", 0)
    _buttons(stack._cards[0]["panel"])["Dismiss"].performClick_(None)
    assert stack.count() == 1 and stack._cards[0]["key"] == ("cpu", "system")
    panel = stack._cards[0]["panel"]
    _buttons(panel)["Open dashboard"].performClick_(None)
    assert stack.count() == 0 and stack.opened == [1] and not panel.isVisible()


def test_close_button_closes_only_its_card(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    stack.show(("memory", "system"), "High memory", "Memory 95%", 0)
    panel = stack._cards[0]["panel"]
    close = next(v for v in panel.contentView().subviews() if v.identifier() == "close")
    frame = close.frame()
    assert frame.origin.x + frame.size.width <= cards.WIDTH - cards.CARD_PADDING + 0.5, "inside the card"
    assert frame.origin.y + frame.size.height > panel.frame().size.height - 2 * cards.CARD_PADDING, "at the top"
    assert close.toolTip() == "Close"
    close.performClick_(None)
    assert stack.count() == 1 and stack._cards[0]["key"] == ("cpu", "system")
    assert not panel.isVisible() and stack.opened == []


def test_cards_stay_without_a_time(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    assert stack._cards[0]["timer"] is None


def test_timed_card_closes_itself_and_a_repeat_restarts_the_time(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0, seconds=30)
    stack.show(("memory", "system"), "High memory", "Memory 95%", 0)
    first_timer = stack._cards[1]["timer"]
    assert 28 < first_timer.fireDate().timeIntervalSinceNow() <= 30
    stack.show(("cpu", "system"), "High CPU", "CPU 97%", 0, seconds=30)
    assert not first_timer.isValid()
    card = stack._cards[0]
    panel = card["panel"]
    card["timer"].fire()
    assert stack.count() == 1 and stack._cards[0]["key"] == ("memory", "system")
    assert not panel.isVisible()


def test_dismissing_a_timed_card_stops_its_timer(stack):
    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0, seconds=15)
    timer = stack._cards[0]["timer"]
    _buttons(stack._cards[0]["panel"])["Dismiss"].performClick_(None)
    assert stack.count() == 0 and not timer.isValid()


def _pointer(panel, kind):
    from AppKit import NSEvent

    parts = ("enterExitEventWithType", "location", "modifierFlags", "timestamp", "windowNumber", "context",
             "eventNumber", "trackingNumber", "userData", "")
    make = getattr(NSEvent, "_".join(parts))
    return make(kind, (10, 10), 0, 0, panel.windowNumber(), None, 0, 0, None)


def test_pointer_over_a_timed_card_pauses_it_until_it_leaves(stack):
    from AppKit import NSEventTypeMouseEntered, NSEventTypeMouseExited

    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0, seconds=15)
    card = stack._cards[0]
    panel = card["panel"]
    areas = panel.contentView().trackingAreas()
    assert any(a.owner() == stack._target for a in areas)
    timer = card["timer"]
    stack._target.mouseEntered_(_pointer(panel, NSEventTypeMouseEntered))
    assert card["timer"] is None and not timer.isValid()
    stack._target.mouseExited_(_pointer(panel, NSEventTypeMouseExited))
    assert 13 < card["timer"].fireDate().timeIntervalSinceNow() <= 15
    assert stack.count() == 1 and panel.isVisible()


def test_untimed_card_ignores_the_pointer(stack):
    from AppKit import NSEventTypeMouseEntered, NSEventTypeMouseExited

    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0)
    panel = stack._cards[0]["panel"]
    assert not panel.contentView().trackingAreas()
    stack._target.mouseEntered_(_pointer(panel, NSEventTypeMouseEntered))
    stack._target.mouseExited_(_pointer(panel, NSEventTypeMouseExited))
    assert stack._cards[0]["timer"] is None


def test_timed_card_closes_while_a_menu_is_open(stack):
    from AppKit import NSEventTrackingRunLoopMode
    from Foundation import NSDate, NSRunLoop

    stack.show(("cpu", "system"), "High CPU", "CPU 92%", 0, seconds=1)
    deadline = time.monotonic() + 5
    while stack.count() and time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runMode_beforeDate_(
            NSEventTrackingRunLoopMode, NSDate.dateWithTimeIntervalSinceNow_(0.1))
    assert stack.count() == 0


def test_monitor_uses_its_alert_sink():
    from spike_log.daemon import Monitor

    m = Monitor()
    assert m.alert_sink.__func__ is Monitor.alert_sink
    m.close()


def test_menu_items_snooze_for_every_real_rule_and_mute_only_per_app():
    assert cards.menu_items("cpu", "system") == [
        ("Snooze for 15 minutes", "snooze", 900), ("Snooze for 1 hour", "snooze", 3600)]
    assert cards.menu_items("disk_free", "[/]")[0][1:] == ("snooze", 900)
    assert cards.menu_items("app_cpu", "Chrome")[2:] == [
        ("Don't alert for Chrome for 1 hour", "mute", 3600), ("Never alert for Chrome", "mute", None)]
    assert cards.menu_items("app_memory_gb", "[bold]x[/]")[3][0] == "Never alert for [bold]x[/]"
    assert len(cards.menu_items("app_leak", "Café 🎵")) == 4
    for scope in ("(kernel & short-lived)", "(system & short-lived)"):
        assert [k for _, k, _ in cards.menu_items("app_cpu", scope)] == ["snooze", "snooze"]
    assert cards.menu_items("more", "") == []


def _pull_down(panel):
    from AppKit import NSPopUpButton

    return next((v for v in panel.contentView().subviews() if isinstance(v, NSPopUpButton)), None)


def test_cards_have_the_pull_down_except_the_more_card():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    appkit.NSApplication.sharedApplication()
    muted, snoozed = [], []
    c = cards.Cards(lambda: None, lambda name, seconds: muted.append((name, seconds)),
                    lambda rule, scope, seconds: snoozed.append((rule, scope, seconds)))
    try:
        c.show(("app_cpu", "[bold]Chrome[/]"), "t", "m", 0)
        c.show(("cpu", "system"), "High CPU", "m", 0)
        c.show(("more", ""), "More alerts", "m", 0)
        c.show(("disk_free", "Macintosh HD"), "Disk", "m", 0)
        by_key = {card["key"]: card["panel"] for card in c._cards}
        assert _pull_down(by_key[("more", "")]) is None
        titles = [str(t) for t in _pull_down(by_key[("cpu", "system")]).itemTitles()]
        assert titles == ["Snooze", "Snooze for 15 minutes", "Snooze for 1 hour"]
        pop = _pull_down(by_key[("app_cpu", "[bold]Chrome[/]")])
        titles = [str(t) for t in pop.itemTitles()]
        assert titles[3:] == ["Don't alert for [bold]Chrome[/] for 1 hour", "Never alert for [bold]Chrome[/]"]
        c.show(("app_memory_gb", "[bold]Chrome[/]"), "t", "m", 0)
        pop.menu().performActionForItemAtIndex_(4)
        assert muted == [("[bold]Chrome[/]", None)] and not snoozed
        assert {card["key"] for card in c._cards} == {("cpu", "system"), ("more", ""), ("disk_free", "Macintosh HD")}
        _pull_down(by_key[("disk_free", "Macintosh HD")]).menu().performActionForItemAtIndex_(2)
        assert snoozed == [("disk_free", "Macintosh HD", 3600)]
        assert {card["key"] for card in c._cards} == {("cpu", "system"), ("more", "")}
    finally:
        c.dismiss_all()


def test_a_snooze_only_closes_its_own_card():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    appkit.NSApplication.sharedApplication()
    snoozed = []
    c = cards.Cards(lambda: None, None, lambda *a: snoozed.append(a))
    try:
        c.show(("app_cpu", "A"), "t", "m", 0)
        c.show(("app_memory_gb", "A"), "t", "m", 0)
        pop = _pull_down(next(x["panel"] for x in c._cards if x["key"] == ("app_cpu", "A")))
        assert [str(t) for t in pop.itemTitles()] == ["Snooze", "Snooze for 15 minutes", "Snooze for 1 hour"]
        pop.menu().performActionForItemAtIndex_(1)
        assert snoozed == [("app_cpu", "A", 900)]
        assert [x["key"] for x in c._cards] == [("app_memory_gb", "A")]
    finally:
        c.dismiss_all()


def test_an_open_menu_holds_a_timed_card():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    appkit.NSApplication.sharedApplication()
    c = cards.Cards(lambda: None, None, lambda *a: None)
    try:
        c.show(("cpu", "system"), "t", "m", 0, seconds=30)
        card = c._cards[0]
        menu = _pull_down(card["panel"]).menu()
        assert card["timer"] is not None
        c._menu_state(menu, True)
        assert card["timer"] is None
        c._menu_state(menu, False)
        assert card["timer"] is not None
    finally:
        c.dismiss_all()
