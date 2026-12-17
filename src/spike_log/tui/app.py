"""spike-log dashboard (Textual)."""
from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Input, TabbedContent, TabPane
from textual.widgets._select import SelectOverlay

from .. import __version__
from ..store import Store
from .alerts_view import AlertsView
from .collector_tab import CollectorView
from .history import HistoryView
from .keys_help import FILTER_TABS, HISTORY_SCREEN, KeysScreen
from .live import LiveView
from .settings import SettingsView


class SpikeLogApp(App):
    TITLE = "spike-log"
    SUB_TITLE = f"v{__version__} · CPU · Memory · Disk"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("1", "tab('live')", "Live"),
        Binding("2", "tab('history')", "History"),
        Binding("3", "tab('alerts')", "Alerts"),
        Binding("4", "tab('settings')", "Settings"),
        Binding("5", "tab('collector')", "Stat Collector"),
        Binding("slash", "filter", "Filter apps"),
        Binding("question_mark", "show_keys", "Keys"),
    ]

    def __init__(self, store: Store | None = None) -> None:
        super().__init__()
        self.store = store or Store(readonly=True)

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="live"):
            with TabPane("Live", id="live"):
                yield LiveView()
            with TabPane("History", id="history"):
                yield HistoryView(self.store)
            with TabPane("Alerts", id="alerts"):
                yield AlertsView(self.store)
            with TabPane("Settings", id="settings"):
                yield SettingsView()
            with TabPane("Stat Collector", id="collector"):
                yield CollectorView(self.store)
        yield Footer()

    def on_mount(self) -> None:
        if self.store.damaged:
            self.notify(f"History can't be read: {self.store.path} is damaged. The Stat Collector sets it aside "
                        "and starts a new one while it runs; reopen the dashboard to see it.",
                        title="History", severity="warning", timeout=30, markup=False)

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        for child in event.pane.children:
            shown = getattr(child, "on_shown", None)
            if shown is not None:
                shown()

    def open_app_history(self, app_name: str, range_sec: int = 86400) -> None:
        from .app_history import AppHistoryScreen

        self.push_screen(AppHistoryScreen(self.store, app_name, range_sec))

    def open_quit_dialog(self, app_name: str, usage: str | None = None) -> None:
        """Confirm, then quit (and if needed force quit) an app. See proccontrol for the rules."""
        from .quit_dialog import QuitDialog

        self.push_screen(QuitDialog(app_name, usage))

    def action_filter(self) -> None:
        pane = self.screen.query_one(TabbedContent).active_pane
        view = next((c for c in pane.children if hasattr(c, "focus_filter")), None) if pane else None
        if view is not None:
            view.focus_filter()

    def keys_context(self) -> str | None:
        from .app_history import AppHistoryScreen

        if isinstance(self.screen, AppHistoryScreen):
            return HISTORY_SCREEN
        tabs = self.screen.query(TabbedContent)
        return tabs.first().active if tabs else None

    def typing(self) -> bool:
        return isinstance(self.screen.focused, (Input, SelectOverlay))

    def action_show_keys(self) -> None:
        context = self.keys_context()
        if context is not None:
            self.push_screen(KeysScreen(context))

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action == "filter":
            return self.keys_context() in FILTER_TABS
        if action == "show_keys":
            return self.keys_context() is not None and not self.typing()
        return True

    def action_tab(self, tab: str) -> None:
        while len(self.screen_stack) > 1:
            self.pop_screen()
        self.screen.set_focus(None)  # D-057
        self.screen.query_one(TabbedContent).active = tab


def run() -> int:
    SpikeLogApp().run()
    return 0
