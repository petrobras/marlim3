"""De-overlapping of fixed-size icons in screen space.

An icon is drawn where its object is unless it would overlap an icon already placed by more
than ``MAX_OVERLAP`` of a square's area. Only then is it pushed diagonally at 45° (right and up
on screen), and only as far as needed: to the smallest offset at which it overlaps every placed
icon by at most that share. Physical coordinates never change, only the drawn position.
"""

from __future__ import annotations

ICON_SIZE = 30.0
MAX_OVERLAP = 0.10
_ITERATIONS = 60  # bisection steps: far below a pixel for any icon size


def overlap_area(dx: float, dy: float, size: float = ICON_SIZE) -> float:
    return max(0.0, size - abs(dx)) * max(0.0, size - abs(dy))


def blocked(dx: float, dy: float, size: float = ICON_SIZE,
            limit: float = MAX_OVERLAP * ICON_SIZE * ICON_SIZE) -> tuple[float, float] | None:
    """The offsets ``d`` at which an icon at ``(dx, dy)`` from a placed one, pushed to ``(dx + d, dy - d)``,
    overlaps it by more than ``limit``: an open interval, or ``None``.

    Along the diagonal the overlap is a product of two tents, each concave and positive where the
    icons meet, so its logarithm is concave: one peak, and the offsets above ``limit`` are an interval.
    """
    def area(d: float) -> float:
        return overlap_area(dx + d, dy - d, size)

    lo, hi = max(-size - dx, dy - size), min(size - dx, dy + size)  # where the icons meet at all
    if lo >= hi:
        return None
    a, b = lo, hi  # the peak, by ternary search
    for _ in range(_ITERATIONS):
        m1, m2 = a + (b - a) / 3, b - (b - a) / 3
        if area(m1) < area(m2):
            a = m1
        else:
            b = m2
    peak = (a + b) / 2
    if area(peak) <= limit:
        return None

    def crossing(outside: float, inside: float) -> float:
        for _ in range(_ITERATIONS):
            mid = (outside + inside) / 2
            if area(mid) > limit:
                inside = mid
            else:
                outside = mid
        return outside  # the side where the overlap is allowed

    return crossing(lo, peak), crossing(hi, peak)


def layout(points: list[tuple[float, float]], size: float = ICON_SIZE,
           max_overlap: float = MAX_OVERLAP) -> list[tuple[float, float]]:
    """Return screen positions (pixel coordinates, y grows downward).

    ``points`` are icon centres in pixels, in drawing order.
    """
    limit = max_overlap * size * size
    placed: list[tuple[float, float]] = []
    for x, y in points:
        spans = [s for qx, qy in placed if (s := blocked(x - qx, y - qy, size, limit)) is not None]
        offset = 0.0
        moved = True
        while moved:  # past every blocked span that holds the offset; each is passed once
            moved = False
            for lo, hi in spans:
                if lo < offset < hi:
                    offset, moved = hi, True
        placed.append((x + offset, y - offset))
    return placed
