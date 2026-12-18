from __future__ import annotations

from typing import NamedTuple

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Static

from .app_history import AppHistoryScreen
from .history import Chart, HistoryView
from .live import LiveView

HISTORY_SCREEN = "app-history"
FILTER_TABS = ("live", "history")
KEY_LABELS = {"slash": "/", "question_mark": "?", "escape": "Esc", "enter": "Enter", "left": "←", "right": "→",
              "shift+left": "Shift+←", "shift+right": "Shift+→"}


class Row(NamedTuple):
    keys: tuple[str, ...]
    description: str


EXTRA = {
    "live": [Row(("enter",), "Open the history of the selected app")],
    "history": [Row(("enter",), "Open the history of the selected app or spike")],
}


def label(row: Row) -> str:
    keys = row.keys
    if len(keys) > 2 and all(k.isdigit() for k in keys):
        return f"{keys[0]}-{keys[-1]}"
    return " ".join(KEY_LABELS.get(k, k) for k in keys)


def binding_rows(bindings) -> list[Row]:
    merged: dict[str, tuple[list[str], str]] = {}
    for binding in bindings:
        group = "tab" if binding.action.startswith("tab(") else f"{binding.action}|{binding.description}"
        description = "Switch tab" if group == "tab" else binding.description
        keys, _ = merged.setdefault(group, ([], description))
        keys.extend(binding.key.split(","))
    return [Row(tuple(keys), description) for keys, description in merged.values()]


def tab_title(tab: str) -> str:
    from .app import SpikeLogApp

    return next(b.description for b in SpikeLogApp.BINDINGS if b.action == f"tab('{tab}')")


def sections(context: str) -> list[tuple[str, list[Row]]]:
    from .app import SpikeLogApp

    if context == HISTORY_SCREEN:
        found = [("This screen", binding_rows(AppHistoryScreen.BINDINGS))]
    elif context == "live":
        found = [("Live", binding_rows(LiveView.BINDINGS) + EXTRA["live"])]
    elif context == "history":
        found = [("History", binding_rows(HistoryView.BINDINGS) + EXTRA["history"]),
                 ("History chart", binding_rows(Chart.BINDINGS))]
    else:
        found = []
    taken = {k for _, rows in found for row in rows for k in row.keys}
    everywhere = [r for r in binding_rows(SpikeLogApp.BINDINGS) if not taken.issuperset(r.keys)]
    if context not in FILTER_TABS:
        everywhere = [r for r in everywhere if r.keys != ("slash",)]
    return [*found, ("Everywhere", everywhere)]


def all_rows() -> list[Row]:
    contexts = [HISTORY_SCREEN, "live", "history", "alerts", "settings", "collector"]
    return [row for context in contexts for _, rows in sections(context) for row in rows]


def render(context: str) -> Text:
    text = Text()
    for i, (title, rows) in enumerate(sections(context)):
        if i:
            text.append("\n")
        text.append(f"{title}\n", style="bold")
        width = max(len(label(row)) for row in rows)
        for row in rows:
            text.append(f"  {label(row):<{width}}", style="bold cyan")
            text.append(f"  {row.description}\n")
    return text


class KeysScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close"), Binding("question_mark", "close", "Close", show=False)]

    DEFAULT_CSS = """
    KeysScreen { align: center middle; }
    #keys-box { width: 64; max-width: 100%; height: auto; max-height: 90%; border: thick $primary;
                background: $surface; padding: 0 2; }
    #keys-scroll { height: auto; max-height: 100%; }
    #keys-hint { color: $text-muted; }
    """

    def __init__(self, context: str) -> None:
        super().__init__()
        self.context = context

    def compose(self) -> ComposeResult:
        with Vertical(id="keys-box"):
            with VerticalScroll(id="keys-scroll"):
                yield Static(render(self.context), id="keys-list")
            yield Static("Esc or ? closes this list", id="keys-hint")

    def on_mount(self) -> None:
        title = "this app's history" if self.context == HISTORY_SCREEN else tab_title(self.context)
        self.query_one("#keys-box").border_title = Content(f"Keys: {title}")
        self.query_one("#keys-scroll").focus()

    def action_close(self) -> None:
        self.dismiss(None)
