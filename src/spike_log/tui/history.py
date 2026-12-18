"""History tab: CPU and memory charts, spikes, app rankings and a time cursor."""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from datetime import time as clock

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.widgets import DataTable, Input, Select, Static, TabbedContent, TabPane
from textual_plotext import PlotextPlot

from .. import thermal
from ..alerts import RULE_LABELS
from ..forecast import friendly_duration
from ..store import DaySummary, Spike, Store
from .common import AppFilter, fmt_bytes, fmt_duration, fmt_ts, lines, refill

RANGES = [("Last hour", 3600), ("Last 24 hours", 86400), ("Last 7 days", 7 * 86400)]
AGGREGATES = [("Aggregate: off", 0), ("Aggregate: 1 hour", 3600), ("Aggregate: 1 day", 86400)]
RANK_COLUMNS = ("App", "Peak CPU %", "Avg CPU %", "Peak memory", "Avg memory", "Times in top")
BUCKET_COLUMNS = ("App", "From", "Samples", "Spikes", "Peak CPU %", "Avg CPU %", "Peak memory", "Avg memory")
MAX_POINTS = 400


def yesterday_bounds(now: float) -> tuple[float, float]:
    """Local midnight to midnight of the day before `now`, right on 23 h and 25 h days (D-062)."""
    today = datetime.fromtimestamp(now).date()
    start = datetime.combine(today - timedelta(days=1), clock.min).timestamp()
    return start, datetime.combine(today, clock.min).timestamp()


def daily_line(day: DaySummary) -> Content:
    if day.samples == 0:
        return Content("Yesterday: no data")
    if day.spikes == 0:
        return Content("Yesterday: no spikes")
    count = f"{day.spikes} spike" + ("" if day.spikes == 1 else "s")
    if day.main_app is None:
        return Content.from_markup("Yesterday: $count", count=count)
    return Content.from_markup("Yesterday: $count, mostly $app", count=count, app=day.main_app)


class Chart(PlotextPlot):
    """Plot with a movable time cursor (left/right, shift for bigger steps)."""

    can_focus = True
    BINDINGS = [
        Binding("left", "move(-1)", "Cursor earlier", show=False),
        Binding("right", "move(1)", "Cursor later", show=False),
        Binding("shift+left", "move(-10)", "Cursor earlier ×10", show=False),
        Binding("shift+right", "move(10)", "Cursor later ×10", show=False),
    ]

    def action_move(self, step: int) -> None:
        self.parent_view.move_cursor(step)

    @property
    def parent_view(self) -> HistoryView:
        return next(a for a in self.ancestors if isinstance(a, HistoryView))


def _bucket_max(rows, n: int, cols: tuple[str, ...]) -> list[tuple]:
    """At most n points of (ts, *cols), each its bucket's maximum (D-032)."""
    if len(rows) <= n:
        return [(r["ts"], *(r[c] for c in cols)) for r in rows]
    size = len(rows) / n
    out = []
    for i in range(n):
        chunk = rows[int(i * size): int((i + 1) * size)] or rows[-1:]
        peak = max(chunk, key=lambda r: r[cols[0]])
        out.append((peak["ts"], *(max(r[c] for r in chunk) for c in cols)))
    return out


def _apps_text(apps: list[dict]) -> Content:
    cpu = [a for a in apps if a.get("kind") == "cpu"]
    mem = [a for a in apps if a.get("kind") == "mem"]
    parts: list[Content | str] = []
    if cpu:
        parts.append(Content.from_markup("[b]Top CPU[/]"))
        parts += [f"  {a['app'][:28]:28} {a['cpu']:6.1f}%" for a in cpu]
    if mem:
        parts.append(Content.from_markup("[b]Top memory[/]"))
        parts += [f"  {a['app'][:28]:28} {fmt_bytes(a['rss']):>8}" for a in mem]
    return lines(*parts) if parts else Content("No app data recorded.")


class HistoryView(Vertical):
    BINDINGS = [Binding("r", "reload", "Reload"), Binding("a", "aggregate", "Aggregate off/hour/day"),
                Binding("escape", "clear_filter", "Clear filter", show=False)]

    DEFAULT_CSS = """
    HistoryView { padding: 0 1; }
    #hist-daily { height: 1; }
    #hist-top { height: 6; }
    #hist-pickers { width: 24; }
    #hist-status { width: 1fr; padding: 0 2; color: $text-muted; }
    #hist-chart { height: 14; border: round $primary; }
    #hist-chart:focus { border: round $accent; }
    #hist-detail { width: 46; height: 6; border: round $primary; padding: 0 1; overflow-y: auto; margin-left: 1; }
    #hist-tabs { height: 1fr; }
    #self-summary { height: auto; padding: 0 1; }
    #self-chart { height: 1fr; min-height: 8; }
    """

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.range = RANGES[1][1]
        self.points: list[tuple[float, float, float]] = []
        self.cursor = -1
        self.cursor_ts: float | None = None
        self.spike_list: list[Spike] = []
        self.rank_kind = "cpu"
        self.aggregate = 0
        self.needle = ""

    def compose(self) -> ComposeResult:
        yield Static(id="hist-daily")
        with Horizontal(id="hist-top"):
            with Vertical(id="hist-pickers"):
                yield Select([(label, sec) for label, sec in RANGES], value=self.range, allow_blank=False,
                             id="hist-range")
                yield Select(AGGREGATES, value=self.aggregate, allow_blank=False, id="hist-agg")
            yield Static(id="hist-status")
            yield Static("Select a spike, or focus the chart and use ←/→ to move through time.\n\n"
                         "Press Enter on an app in the ranking tabs (or on an app spike) to see that app's "
                         "own history.", id="hist-detail")
        yield Chart(id="hist-chart")
        yield AppFilter("hist-filter")
        with TabbedContent(id="hist-tabs"):
            with TabPane("Spikes", id="tab-spikes"):
                yield DataTable(id="spikes", cursor_type="row", zebra_stripes=True)
            with TabPane("App ranking (CPU)", id="tab-rank-cpu"):
                yield DataTable(id="rank-cpu", cursor_type="row", zebra_stripes=True)
            with TabPane("App ranking (memory)", id="tab-rank-mem"):
                yield DataTable(id="rank-mem", cursor_type="row", zebra_stripes=True)
            with TabPane("spike-log itself", id="tab-self"):
                yield Static(id="self-summary")
                yield PlotextPlot(id="self-chart")

    def on_mount(self) -> None:
        sp = self.query_one("#spikes", DataTable)
        sp.add_columns("Started", "Duration", "Rule", "Scope", "Peak", "Top apps")
        for tid in ("#rank-cpu", "#rank-mem"):
            self.query_one(tid, DataTable).add_columns(*RANK_COLUMNS)
        self.query_one("#hist-detail", Static).border_title = "Details"
        self.load(daily=False)
        self.set_interval(30, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:
            self.load()

    def on_shown(self) -> None:
        self.load()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "hist-range" and isinstance(event.value, int):
            self.range = event.value
            self.cursor, self.cursor_ts = -1, None
            self.load(daily=False)
        elif event.select.id == "hist-agg" and isinstance(event.value, int) and event.value != self.aggregate:
            self.aggregate = event.value
            for tid in ("#rank-cpu", "#rank-mem"):
                table = self.query_one(tid, DataTable)
                table.clear(columns=True)
                table.add_columns(*(BUCKET_COLUMNS if self.aggregate else RANK_COLUMNS))
                table._spike_log_rows = None
            self.load(daily=False)

    def action_aggregate(self) -> None:
        values = [sec for _, sec in AGGREGATES]
        nxt = values[(values.index(self.aggregate) + 1) % len(values)]
        self.query_one("#hist-agg", Select).value = nxt

    def action_reload(self) -> None:
        self.load()

    def focus_filter(self) -> None:
        self.query_one(AppFilter).focus()

    def action_clear_filter(self) -> None:
        self.query_one(AppFilter).clear()
        self._focus_table()

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        return action != "clear_filter" or bool(self.query_one(AppFilter).value)

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.needle = self.query_one(AppFilter).needle
        self._load_apps(time.time() - self.range)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._focus_table()

    def _focus_table(self) -> None:
        tables = self.query_one("#hist-tabs", TabbedContent).active_pane.query(DataTable)
        if tables:
            tables.first().focus()
        else:
            self.query_one(Chart).focus()

    def _load_apps(self, since: float) -> None:
        self._load_spikes(since)
        self._load_ranking(since, "cpu", "#rank-cpu")
        self._load_ranking(since, "mem", "#rank-mem")

    def load(self, daily: bool = True) -> None:
        since = time.time() - self.range
        rows = self.store.samples(since)
        self.points = _bucket_max(rows, MAX_POINTS, ("cpu", "mem_pct"))
        if self.cursor_ts is None or not self.points or self.cursor_ts < self.points[0][0]:
            self.cursor_ts = None
            self.cursor = len(self.points) - 1
        else:
            self.cursor = self._index_of(self.cursor_ts)
        self._status(rows)
        self._draw()
        self._load_apps(since)
        self._load_self(since)
        if daily:
            self._load_daily()

    def _load_daily(self) -> None:
        start, end = yesterday_bounds(time.time())
        self.query_one("#hist-daily", Static).update(daily_line(self.store.day_summary(start, end)))

    def _load_self(self, since: float) -> None:
        """spike-log's own CPU and memory, recorded by the Stat Collector with every history row."""
        rows = self.store.self_series(since)
        summary = self.query_one("#self-summary", Static)
        chart = self.query_one("#self-chart", PlotextPlot)
        plt = chart.plt
        plt.clear_data()
        plt.clear_figure()
        if not rows:
            summary.update("No records of spike-log's own usage in this range yet. They are written by the "
                           "Stat Collector every history interval.")
            chart.refresh()
            return
        st = self.store.self_summary(since)
        summary.update(
            f"[b]Stat Collector[/]  average {st.avg_cpu:.2f}% CPU, peak [b]{st.peak_cpu:.2f}%[/] at "
            f"{fmt_ts(st.peak_cpu_ts)}, peak memory [b]{fmt_bytes(st.peak_rss)}[/] at {fmt_ts(st.peak_rss_ts)}\n"
            f"[b]All spike-log processes[/] (including an open dashboard)  peak {st.peak_total_cpu:.1f}% CPU    "
            f"[dim]{st.rows} records; CPU is % of one core[/]"
        )
        pts = _bucket_max(rows, MAX_POINTS, ("cpu", "total_cpu", "rss"))
        xs = [p[0] for p in pts]
        plt.plot(xs, [p[1] for p in pts], label="Stat Collector CPU %", color="cyan")
        plt.plot(xs, [p[2] for p in pts], label="All spike-log CPU %", color="gray")
        plt.plot(xs, [p[3] / 1024**2 for p in pts], label="Stat Collector memory MB", color="magenta", yside="right")
        fmt = "%H:%M" if self.range <= 86400 else "%a %H:%M"
        ticks = [xs[0] + (xs[-1] - xs[0]) * i / 5 for i in range(6)] if len(xs) > 1 else xs
        plt.xticks(ticks, [time.strftime(fmt, time.localtime(t)) for t in ticks])  # D-032
        plt.ylim(0, max(1.0, max(max(p[1], p[2]) for p in pts) * 1.2))
        chart.refresh()

    def _status(self, rows) -> None:
        status = self.query_one("#hist-status", Static)
        latest = self.store.latest_sample_ts()
        if latest is None:
            status.update("[yellow]No history yet.[/] History is recorded by the Stat Collector: "
                          "start it in the Stat Collector tab (5).")
        elif time.time() - latest > 120:
            status.update(f"[yellow]Last record {fmt_ts(latest)}. The Stat Collector is not recording: "
                          "start it in the Stat Collector tab (5).[/]")
        else:
            status.update(f"{len(rows)} records in range. Last record {fmt_ts(latest, with_date=False)}. "
                          "Click the chart, then ←/→ (shift for ×10) to see top apps at any time.")

    def _draw(self) -> None:
        chart = self.query_one(Chart)
        plt = chart.plt
        plt.clear_data()
        plt.clear_figure()
        if not self.points:
            plt.title("No data in this range")
            chart.refresh()
            return
        fmt = "%H:%M" if self.range <= 86400 else "%a %H:%M"
        xs = [p[0] for p in self.points]
        plt.plot(xs, [p[1] for p in self.points], label="CPU %", color="cyan")
        plt.plot(xs, [p[2] for p in self.points], label="Memory %", color="magenta")
        n_ticks = 6
        ticks = [xs[0] + (xs[-1] - xs[0]) * i / (n_ticks - 1) for i in range(n_ticks)] if len(xs) > 1 else xs
        plt.xticks(ticks, [time.strftime(fmt, time.localtime(t)) for t in ticks])  # D-032
        plt.ylim(0, 100)
        if 0 <= self.cursor < len(xs):
            plt.vline(xs[self.cursor], "yellow")
        plt.title("CPU and memory (peak per point)")
        chart.refresh()

    def _index_of(self, ts: float) -> int:
        return min(range(len(self.points)), key=lambda i: abs(self.points[i][0] - ts))

    def move_cursor(self, step: int) -> None:
        if not self.points:
            return
        self.cursor = max(0, min(len(self.points) - 1, self.cursor + step))
        at_end = self.cursor == len(self.points) - 1 and step >= 0
        self.cursor_ts = None if at_end else self.points[self.cursor][0]
        self._draw()
        ts, cpu, mem = self.points[self.cursor]
        apps = [dict(r) for r in self.store.apps_at(ts)]
        self._detail(lines(Content.from_markup(f"[b]{fmt_ts(ts)}[/]"), f"CPU {cpu:.0f}%   Memory {mem:.0f}%", "",
                           _apps_text(apps)))

    def _detail(self, text: Content | str) -> None:
        self.query_one("#hist-detail", Static).update(text)

    def _load_spikes(self, since: float) -> None:
        table = self.query_one("#spikes", DataTable)
        self.spike_list = self.store.spikes(since, self.needle)
        now = time.time()
        rows = []
        for sp in self.spike_list:
            end = sp.end_ts if sp.end_ts is not None else now
            dur = fmt_duration(end - sp.start_ts) + ("" if sp.end_ts is not None else " (ongoing)")
            names = ", ".join(a["app"] for a in sp.top_apps[:3])
            rows.append((str(sp.id), (fmt_ts(sp.start_ts), dur, RULE_LABELS.get(sp.rule, sp.rule), sp.scope,
                                      self._fmt_value(sp.rule, sp.peak), names)))
        refill(table, rows)
        about = " about the filtered apps" if self.needle else ""
        table.border_title = f"{len(self.spike_list)} spikes{about} (Enter on an app spike: that app's history)"

    @staticmethod
    def _fmt_value(rule: str, v: float) -> str:
        if rule in ("cpu", "memory", "app_cpu"):
            return f"{v:.0f}%"
        if rule == "disk_free":
            return f"{v:.0f}% free"
        if rule == "thermal":
            return thermal.label(int(v))
        if rule == "disk_forecast":
            return friendly_duration(v)
        return f"{v:.1f} GB"

    def _load_ranking(self, since: float, kind: str, table_id: str) -> None:
        table = self.query_one(table_id, DataTable)
        if self.aggregate:
            self._load_buckets(since, kind, table)
            return
        table.border_title = None
        refill(table, [(r["app"], (r["app"], f"{r['peak_cpu']:.0f}", f"{r['avg_cpu']:.1f}", fmt_bytes(r["peak_rss"]),
                                   fmt_bytes(r["avg_rss"]), str(r["ticks"])))
                       for r in self.store.app_ranking(since, kind, self.needle)])

    def _load_buckets(self, since: float, kind: str, table: DataTable) -> None:
        offset = time.localtime().tm_gmtoff
        fmt = "%a %d %b %H:00" if self.aggregate < 86400 else "%a %d %b"
        rows = self.store.app_buckets(since, kind, self.aggregate, offset, match=self.needle)
        refill(table, [(f"{int(r['bucket'])}:{r['app']}",
                        (r["app"], time.strftime(fmt, time.localtime(r["bucket"])), str(r["samples"]),
                         str(r["spikes"]), f"{r['peak_cpu']:.0f}", f"{r['avg_cpu']:.1f}",
                         fmt_bytes(r["peak_rss"]), fmt_bytes(r["avg_rss"])))
                       for r in rows])
        per = "hour" if self.aggregate < 86400 else "day"
        table.border_title = f"Per app per {per}: {len(rows)} rows (Enter: that app's history)"

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on an app (ranking tables, or a spike about one app) opens that app's history."""
        table, key = event.data_table, event.row_key
        if key is None:
            return
        if table.id in ("rank-cpu", "rank-mem"):
            app_name = key.value.partition(":")[2] if self.aggregate else key.value
            self.app.open_app_history(app_name, self.range)
        elif table.id == "spikes":
            sp = next((s for s in self.spike_list if str(s.id) == key.value), None)
            if sp is not None and sp.rule.startswith("app_"):
                self.app.open_app_history(sp.scope, self.range)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table = event.data_table
        if (table.id == "spikes" and event.row_key is not None and table.has_focus
                and event.cursor_row == table.cursor_row):
            sp = next((s for s in self.spike_list if str(s.id) == event.row_key.value), None)
            if sp is None:
                return
            end = fmt_ts(sp.end_ts) if sp.end_ts else "ongoing"
            self._detail(lines(
                Content.from_markup("[b]$title[/]", title=f"{RULE_LABELS.get(sp.rule, sp.rule)} — {sp.scope}"),
                f"From {fmt_ts(sp.start_ts)}", f"To   {end}", f"Peak {self._fmt_value(sp.rule, sp.peak)}", "",
                Content.from_markup("[b]Apps at the peak[/]"), _apps_text(sp.top_apps)))
            self._cursor_to(sp.start_ts)

    def _cursor_to(self, ts: float) -> None:
        if not self.points:
            return
        self.cursor = self._index_of(ts)
        self.cursor_ts = self.points[self.cursor][0]
        self._draw()
