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


def test_menu_items_only_on_per_app_cards():
    assert cards.menu_items("app_cpu", "Chrome") == [
        ("Don't alert for Chrome for 1 hour", 3600), ("Never alert for Chrome", None)]
    assert [t for t, _ in cards.menu_items("app_memory_gb", "[bold]x[/]")][1] == "Never alert for [bold]x[/]"
    assert cards.menu_items("app_leak", "Café 🎵")
    for rule, scope in [("cpu", "system"), ("memory", "system"), ("disk_free", "/"), ("more", ""),
                        ("app_cpu", "(kernel & short-lived)"), ("app_cpu", "(system & short-lived)")]:
        assert cards.menu_items(rule, scope) == []


def _pull_down(panel):
    from AppKit import NSPopUpButton

    return next((v for v in panel.contentView().subviews() if isinstance(v, NSPopUpButton)), None)


def test_per_app_card_has_the_pull_down_and_other_cards_do_not():
    appkit = pytest.importorskip("AppKit")
    if not appkit.NSScreen.screens():
        pytest.skip("no screen")
    appkit.NSApplication.sharedApplication()
    muted = []
    c = cards.Cards(lambda: None, lambda name, seconds: muted.append((name, seconds)))
    try:
        c.show(("app_cpu", "[bold]Chrome[/]"), "t", "m", 0)
        c.show(("cpu", "system"), "High CPU", "m", 0)
        c.show(("app_cpu", "(kernel & short-lived)"), "t", "m", 0)
        by_key = {card["key"]: card["panel"] for card in c._cards}
        assert _pull_down(by_key[("cpu", "system")]) is None
        assert _pull_down(by_key[("app_cpu", "(kernel & short-lived)")]) is None
        pop = _pull_down(by_key[("app_cpu", "[bold]Chrome[/]")])
        titles = [str(t) for t in pop.itemTitles()]
        assert titles[1:] == ["Don't alert for [bold]Chrome[/] for 1 hour", "Never alert for [bold]Chrome[/]"]
        c.show(("app_memory_gb", "[bold]Chrome[/]"), "t", "m", 0)
        pop.menu().performActionForItemAtIndex_(2)
        assert muted == [("[bold]Chrome[/]", None)]
        assert {card["key"] for card in c._cards} == {("cpu", "system"), ("app_cpu", "(kernel & short-lived)")}
    finally:
        c.dismiss_all()
