"""What the card draws, worked out from Home Assistant's answers: no I/O here, so the tests can check it all."""

import math
from datetime import datetime

MAX_POINTS = 240  # points in the curve at most: the mirror draws a path, not a chart library
MAX_HISTORY_S = 24 * 3600  # a session's curve goes back a day at most
GAUGE_R = 80  # the gauge's radius in its viewBox (0 0 200 110), centre (100, 100)
CHART_W, CHART_H = 300, 100  # the curve's viewBox


def number(state) -> float | None:
    """A sensor's state as a number; None for "unavailable", "unknown" or anything else that isn't one."""
    try:
        value = float(state)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def parse_time(text) -> float | None:
    """Home Assistant's ISO time (last_changed) as a Unix time; None when there is none."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def series(history, start: float) -> list[tuple[float, float]]:
    """The power's history (/api/history/period's answer: a list per entity) as (time, kW) from start on,
    averaged down to MAX_POINTS."""
    rows = history[0] if isinstance(history, list) and history and isinstance(history[0], list) else []
    points = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        t = parse_time(row.get("last_changed") or row.get("last_updated"))
        v = number(row.get("state"))
        if t is not None and v is not None:
            points.append((max(t, start), v))  # the state that held at the start counts from the start
    points.sort()
    if len(points) <= MAX_POINTS:
        return points
    size = math.ceil(len(points) / MAX_POINTS)
    return [(chunk[-1][0], sum(v for _, v in chunk) / len(chunk))
            for chunk in (points[i:i + size] for i in range(0, len(points), size))]


def gauge_arc(power: float, max_kw: float) -> tuple[float, str]:
    """The share of the gauge that is filled (0 to 1) and the SVG path of that part of the half circle, from
    the left end clockwise over the top; "" when nothing is drawn."""
    frac = max(0.0, min(power / max_kw, 1.0)) if max_kw > 0 else 0.0
    if frac <= 0:
        return 0.0, ""
    angle = math.pi * (1 - frac)  # pi at the left end, 0 at the right
    x = 100 + GAUGE_R * math.cos(angle)
    y = 100 - GAUGE_R * math.sin(angle)
    return frac, f"M {100 - GAUGE_R} 100 A {GAUGE_R} {GAUGE_R} 0 0 1 {x:.2f} {y:.2f}"


def chart_paths(points, start: float, now: float, max_kw: float) -> tuple[str, str]:
    """The curve as a step line (a power holds until the next value) and the area under it, in a viewBox of
    CHART_W x CHART_H; ("", "") without points."""
    if not points or max_kw <= 0:
        return "", ""
    end = max(now, start + 60)

    def x(t):
        return (min(max(t, start), end) - start) / (end - start) * CHART_W

    def y(v):
        return CHART_H - min(max(v, 0), max_kw) / max_kw * CHART_H

    pts = [*points, (end, points[-1][1])]
    line = [f"M {x(pts[0][0]):.1f} {y(pts[0][1]):.1f}"]
    for (_, before), (t, v) in zip(pts, pts[1:]):
        line.append(f"L {x(t):.1f} {y(before):.1f} L {x(t):.1f} {y(v):.1f}")
    line = " ".join(line)
    area = f"{line} L {x(end):.1f} {CHART_H} L {x(pts[0][0]):.1f} {CHART_H} Z"
    return line, area


def decimal(value: float, digits: int = 1, comma: bool = True) -> str:
    """A number as the mirror's language writes it: 7,4 in Swedish."""
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if comma else text
