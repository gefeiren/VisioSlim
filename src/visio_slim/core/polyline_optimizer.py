"""Iterative Douglas-Peucker simplification for high-density Visio POLYLINE formulas."""

from __future__ import annotations

import math
import re
import threading
import zipfile

from lxml import etree

from visio_slim.core.models import CancelledError, SlimOptions
from visio_slim.core.opc import local_name, normalize_part_path, parse_xml_bytes, serialize_xml
from visio_slim.core.reference_graph import discover_page_parts

POLYLINE_RE = re.compile(r"\bPOLYLINE\s*\(([^)]*)\)", re.IGNORECASE)
MIN_VERTICES_TO_SIMPLIFY = 300


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("操作已取消")


def _perp_dist_sq(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx = bx - ax
    dy = by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-18:
        ex = px - ax
        ey = py - ay
        return ex * ex + ey * ey
    t = ((px - ax) * dx + (py - ay) * dy) / denom
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    ex = px - proj_x
    ey = py - proj_y
    return ex * ex + ey * ey


def douglas_peucker(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Iterative Douglas-Peucker polyline simplification (stack-safe for 200k+ vertices)."""
    n = len(points)
    if n <= 3 or tolerance <= 0.0:
        return points

    tol_sq = tolerance * tolerance
    keep = bytearray(n)
    keep[0] = 1
    keep[n - 1] = 1

    stack: list[tuple[int, int]] = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        ax, ay = points[start]
        bx, by = points[end]
        max_dist_sq = -1.0
        max_idx = -1
        for i in range(start + 1, end):
            px, py = points[i]
            d2 = _perp_dist_sq(px, py, ax, ay, bx, by)
            if d2 > max_dist_sq:
                max_dist_sq = d2
                max_idx = i
        if max_dist_sq > tol_sq and max_idx > start:
            keep[max_idx] = 1
            stack.append((start, max_idx))
            stack.append((max_idx, end))

    return [points[i] for i in range(n) if keep[i]]


def _format_coord(val: float) -> str:
    if abs(val) < 1e-9:
        return "0"
    text = f"{val:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def _simplify_polyline_formula(formula: str, tolerance: float) -> tuple[str, int]:
    """Simplify all dense POLYLINE(...) calls inside a formula string.

    Returns (new_formula, removed_vertex_count).
    """
    if not formula or "polyline" not in formula.lower():
        return formula, 0

    removed_total = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal removed_total
        inner = match.group(1).strip()
        if not inner:
            return match.group(0)
        parts = [p.strip() for p in inner.split(",")]
        if len(parts) < 2 + MIN_VERTICES_TO_SIMPLIFY * 2:
            return match.group(0)
        # Must have xType, yType + even number of numeric coordinates
        if (len(parts) - 2) % 2 != 0:
            return match.group(0)

        x_type = parts[0]
        y_type = parts[1]
        coords: list[tuple[float, float]] = []
        try:
            for i in range(2, len(parts), 2):
                x = float(parts[i])
                y = float(parts[i + 1])
                if not (math.isfinite(x) and math.isfinite(y)):
                    return match.group(0)
                coords.append((x, y))
        except ValueError:
            # Contains non-numeric sub-expressions; skip safely
            return match.group(0)

        if len(coords) < MIN_VERTICES_TO_SIMPLIFY:
            return match.group(0)

        # Preserve closed loops by splitting at midpoint if start == end
        is_closed = (
            abs(coords[0][0] - coords[-1][0]) < 1e-9
            and abs(coords[0][1] - coords[-1][1]) < 1e-9
        )
        if is_closed and len(coords) >= 4:
            mid = len(coords) // 2
            left = douglas_peucker(coords[: mid + 1], tolerance)
            right = douglas_peucker(coords[mid:], tolerance)
            simplified = left[:-1] + right
        else:
            simplified = douglas_peucker(coords, tolerance)

        if len(simplified) >= len(coords):
            return match.group(0)

        removed_total += len(coords) - len(simplified)
        flat = [x_type, y_type]
        for x, y in simplified:
            flat.append(_format_coord(x))
            flat.append(_format_coord(y))
        return f"POLYLINE({','.join(flat)})"

    new_formula = POLYLINE_RE.sub(_replace, formula)
    return new_formula, removed_total


def apply_polyline_simplification(
    zf: zipfile.ZipFile,
    options: SlimOptions,
    deletions: set[str],
    replacements: dict[str, bytes],
    cancel_event: threading.Event | None = None,
) -> int:
    """Simplify dense POLYLINE formulas across all Visio pages.

    Returns total number of removed vertices.
    """
    if not options.simplify_polylines:
        return 0

    info_by_part = {
        normalize_part_path(info.filename): info
        for info in zf.infolist()
        if not info.is_dir()
    }
    page_parts = discover_page_parts(zf)
    total_removed = 0

    for page_part in page_parts:
        _check_cancel(cancel_event)
        if page_part in deletions or page_part not in info_by_part:
            continue
        raw = replacements.get(page_part)
        if raw is None:
            raw = zf.read(info_by_part[page_part])
        if b"POLYLINE" not in raw and b"polyline" not in raw and b"Polyline" not in raw:
            continue

        try:
            root = parse_xml_bytes(raw)
        except etree.XMLSyntaxError:
            continue

        page_changed = False
        for elem in root.iter():
            if local_name(elem.tag) != "Cell":
                continue
            formula = elem.get("F")
            if not formula or "polyline" not in formula.lower():
                continue
            new_formula, removed = _simplify_polyline_formula(formula, options.polyline_tolerance)
            if removed > 0:
                elem.set("F", new_formula)
                total_removed += removed
                page_changed = True

        if page_changed:
            replacements[page_part] = serialize_xml(root)

    return total_removed
