"""Disk-full forecast: hours until a volume is full at the rate it has been filling (D-061)."""
from __future__ import annotations

import itertools
from dataclasses import dataclass

GB = 1024**3
MIN_POINTS = 6
MIN_DROP_BYTES = GB
MIN_SPAN_SHARE = 0.5
HALF_SHARE = 0.25
RISE_SHARE = 0.1
BUCKETS = 6
MAX_DAYS = 30
REFRESH_SECONDS = 300.0


@dataclass(frozen=True)
class Forecast:
    hours: float
    free: int
    bytes_per_hour: float


def _slope(points: list[tuple[float, int]]) -> float:
    t0 = points[0][0]
    n = len(points)
    mean_x = sum(t - t0 for t, _ in points) / n
    mean_y = sum(y for _, y in points) / n
    sxx = sum((t - t0 - mean_x) ** 2 for t, _ in points)
    if sxx == 0:
        return 0.0
    return sum((t - t0 - mean_x) * (y - mean_y) for t, y in points) / sxx


def _since_last_gap(points: list[tuple[float, int]], max_gap: float) -> list[tuple[float, int]]:
    start = 0
    for i in range(1, len(points)):
        if points[i][0] - points[i - 1][0] > max_gap:
            start = i
    return points[start:]


def _steady(points: list[tuple[float, int]], span: float) -> bool:
    t0 = points[0][0]
    sums, counts = [0.0] * BUCKETS, [0] * BUCKETS
    for t, y in points:
        i = min(BUCKETS - 1, int((t - t0) / span * BUCKETS))
        sums[i] += y
        counts[i] += 1
    if 0 in counts:
        return False
    means = [s / c for s, c in zip(sums, counts, strict=True)]
    steps = [b - a for a, b in itertools.pairwise(means)]
    falls = -sum(s for s in steps if s < 0)
    rises = sum(s for s in steps if s > 0)
    return rises <= RISE_SHARE * falls


def forecast(points: list[tuple[float, int]], window: float, max_gap: float) -> Forecast | None:
    """The forecast for one volume from (epoch seconds, free bytes) points, or None when it is not clear."""
    if not points:
        return None
    points = _since_last_gap(points, max_gap)
    points = [p for p in points if p[0] >= points[-1][0] - window]
    if len(points) < MIN_POINTS:
        return None
    span = points[-1][0] - points[0][0]
    free = points[-1][1]
    if span < window * MIN_SPAN_SHARE or free <= 0:
        return None
    slope = _slope(points)
    if slope >= 0 or -slope * span < MIN_DROP_BYTES:
        return None
    middle = points[0][0] + span / 2
    first = [p for p in points if p[0] < middle]
    second = [p for p in points if p[0] >= middle]
    if len(first) < 3 or len(second) < 3:
        return None
    if any(-_slope(half) < HALF_SHARE * -slope for half in (first, second)):
        return None
    if not _steady(points, span):  # D-061
        return None
    rate = -slope * 3600
    return Forecast(hours=free / rate, free=free, bytes_per_hour=rate)


def hours_to_full(points: list[tuple[float, int]], window: float = 3600.0, max_gap: float = 90.0) -> float | None:
    found = forecast(points, window, max_gap)
    return None if found is None else found.hours


def friendly_duration(hours: float) -> str:
    """'about 20 min', 'about 3 h', 'about 2 days': one wording for the card, History and the Alerts tab."""
    minutes = hours * 60
    if minutes < 57.5:
        return f"about {max(5, round(minutes / 5) * 5)} min"
    if hours < 48:
        return f"about {max(1, round(hours))} h"
    days = round(hours / 24)
    if days > MAX_DAYS:
        return f"more than {MAX_DAYS} days"
    return f"about {days} days"


def _per_hour(bytes_per_hour: float) -> str:
    gb = bytes_per_hour / GB
    return f"{gb:.0f}" if gb >= 10 else f"{round(gb, 1):g}"


def message(label: str, found: Forecast) -> str:
    return (f"At this rate, {label} is full in {friendly_duration(found.hours)} "
            f"({found.free / GB:.1f} GB free, falling {_per_hour(found.bytes_per_hour)} GB/h)")


def forecasts_for(rows, labels: list[str], window: float, max_gap: float) -> dict[str, Forecast]:
    """One forecast per listed volume; a volume that shares its figures with an earlier one is the same one."""
    series: dict[str, list[tuple[float, int]]] = {}
    for r in rows:
        series.setdefault(r["label"], []).append((r["ts"], r["free_bytes"]))
    out: dict[str, Forecast] = {}
    seen: set[tuple[float, int]] = set()
    for label in labels:
        points = series.get(label)
        if not points:
            continue
        last = points[-1]
        if last in seen:
            continue
        seen.add(last)
        found = forecast(points, window, max_gap)
        if found is not None:
            out[label] = found
    return out
