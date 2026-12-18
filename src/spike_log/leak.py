"""Finds apps whose memory keeps growing, as a pure function over per-app memory series (D-060)."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby, pairwise

MB = 1024**2
BUCKET_SECONDS = 300
GAP_SECONDS = 900
SLICE_SECONDS = 3600
TOLERANCE = 0.03
RESTART_DROP = 0.3
MIN_COVERAGE = 0.8
MAX_STEP_SHARE = 0.4
MAX_VERDICTS = 20


@dataclass(frozen=True)
class Leak:
    start: int
    end: int
    hours: float

    @property
    def growth(self) -> int:
        return self.end - self.start


def detect(series: list[tuple[float, int]], window: float, threshold: int) -> Leak | None:
    """`series` is (bucket start, peak rss) in time order; `window` is seconds, `threshold` bytes."""
    if len(series) < 2 or window < SLICE_SECONDS:
        return None
    series = _since_restart(series)
    clock = _active_clock([ts for ts, _ in series])
    first = next((i for i, c in enumerate(clock) if c >= clock[-1] - window), len(series))
    values = [rss for _, rss in series[first:]]
    clock = clock[first:]
    if len(values) < MIN_COVERAGE * window / BUCKET_SECONDS or clock[-1] - clock[0] < MIN_COVERAGE * window:
        return None
    slices = max(1, round(window / SLICE_SECONDS))
    peaks: list[int | None] = [None] * slices
    for c, rss in zip(clock, values, strict=True):
        i = min(slices - 1, int((c - (clock[-1] - window)) / SLICE_SECONDS))
        peaks[i] = rss if peaks[i] is None else max(peaks[i], rss)
    if any(p is None for p in peaks):
        return None
    if any(b < a * (1 - TOLERANCE) for a, b in pairwise(peaks)):
        return None
    growth = values[-1] - values[0]
    if growth < threshold or values[-1] < max(values) * (1 - TOLERANCE):
        return None
    if slices > 1 and peaks[-1] - peaks[-2] < threshold / (4 * slices):
        return None
    if max(b - a for a, b in pairwise(values)) > MAX_STEP_SHARE * growth:
        return None
    return Leak(values[0], values[-1], window / 3600)


def _since_restart(series: list[tuple[float, int]]) -> list[tuple[float, int]]:
    start = 0
    for i in range(1, len(series)):
        if series[i][1] < series[i - 1][1] * (1 - RESTART_DROP):
            start = i
    return series[start:]


def _active_clock(stamps: list[float]) -> list[float]:
    """Time with sleep gaps taken out: a gap counts as one bucket (D-011, D-060)."""
    clock = [0.0]
    for a, b in pairwise(stamps):
        step = b - a
        clock.append(clock[-1] + (step if step <= GAP_SECONDS else BUCKET_SECONDS))
    return clock


def find_leaks(rows, now: float, window: float, threshold: int, skip: frozenset[str] | set[str]) -> dict[str, Leak]:
    """`rows` are (app, bucket start, peak rss) ordered by app and time. Only apps still running count."""
    found: dict[str, Leak] = {}
    for app, group in groupby(rows, key=lambda r: r[0]):
        series = [(ts, rss) for _, ts, rss in group]
        if app in skip or now - series[-1][0] > GAP_SECONDS:
            continue
        leak = detect(series, window, threshold)
        if leak is not None:
            found[app] = leak
    top = sorted(found.items(), key=lambda kv: kv[1].growth, reverse=True)[:MAX_VERDICTS]
    return dict(top)


def fmt_memory(n: float) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / MB:.0f} MB"
