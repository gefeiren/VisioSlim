"""L1 read-only streaming diagnostic inspector for Microsoft Visio (.vsdx) files."""

from __future__ import annotations

import posixpath
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

from lxml import etree

from visio_slim.core.media_optimizer import analyze_media_assets
from visio_slim.core.models import (
    CancelledError,
    InsightItem,
    InspectionReport,
    MasterInfo,
    PageInfo,
    PolylineHotspot,
    StorageBreakdown,
)
from visio_slim.core.opc import (
    R_ID_ATTR,
    format_bytes,
    local_name,
    normalize_part_path,
    parse_rels_bytes,
    parse_xml_bytes,
    rels_path_for_part,
    resolve_target_path,
)
from visio_slim.core.reference_graph import (
    PAGES_XML_PART,
    analyze_master_reachability,
    discover_page_parts,
    load_master_records,
)

POLYLINE_RE = re.compile(r"\bPOLYLINE\s*\(([^)]*)\)", re.IGNORECASE)
HIGH_DENSITY_POLYLINE_THRESHOLD = 20_000

ProgressCallback = Callable[[int, str], None]


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("体检已取消")


def _emit_progress(cb: ProgressCallback | None, percent: int, message: str) -> None:
    if cb is not None:
        cb(max(0, min(100, percent)), message)


def _compute_storage_breakdown(zf: zipfile.ZipFile) -> StorageBreakdown:
    media_u = media_c = 0
    masters_u = masters_c = 0
    pages_u = pages_c = 0
    other_u = other_c = 0

    for info in zf.infolist():
        if info.is_dir():
            continue
        norm = normalize_part_path(info.filename)
        u = info.file_size
        c = info.compress_size
        if norm.startswith("visio/media/"):
            media_u += u
            media_c += c
        elif norm.startswith("visio/masters/"):
            masters_u += u
            masters_c += c
        elif norm.startswith("visio/pages/"):
            pages_u += u
            pages_c += c
        else:
            other_u += u
            other_c += c

    return StorageBreakdown(
        media_uncompressed=media_u,
        media_compressed=media_c,
        masters_uncompressed=masters_u,
        masters_compressed=masters_c,
        pages_uncompressed=pages_u,
        pages_compressed=pages_c,
        other_uncompressed=other_u,
        other_compressed=other_c,
    )


def _load_page_metadata(zf: zipfile.ZipFile) -> dict[str, tuple[str, str, str, bool]]:
    """Map page part_path -> (page_id, name, name_u, is_background)."""
    info_by_part = {normalize_part_path(i.filename): i for i in zf.infolist() if not i.is_dir()}
    if PAGES_XML_PART not in info_by_part:
        return {}

    pages_rels = rels_path_for_part(PAGES_XML_PART)
    rid_to_part: dict[str, str] = {}
    if pages_rels in info_by_part:
        for rel in parse_rels_bytes(zf.read(info_by_part[pages_rels])):
            if not rel.is_external and rel.target:
                try:
                    rid_to_part[rel.rel_id] = resolve_target_path(pages_rels, rel.target)
                except ValueError:
                    continue

    result: dict[str, tuple[str, str, str, bool]] = {}
    try:
        root = parse_xml_bytes(zf.read(info_by_part[PAGES_XML_PART]))
    except etree.XMLSyntaxError:
        return result

    for elem in root:
        if local_name(elem.tag) != "Page":
            continue
        page_id = (elem.get("ID") or "").strip()
        name = (elem.get("Name") or "").strip()
        name_u = (elem.get("NameU") or "").strip()
        is_bg = (elem.get("Background") or "").strip() in ("1", "true", "True")
        rel_id = ""
        for child in elem:
            if local_name(child.tag) == "Rel":
                rel_id = (child.get(R_ID_ATTR) or child.get("id") or "").strip()
                break
        part_path = rid_to_part.get(rel_id, "")
        if part_path:
            result[part_path] = (page_id, name, name_u, is_bg)

    return result


def _count_polyline_vertices_in_formula(formula: str) -> tuple[int, int]:
    """Return (polyline_formula_count, total_vertices) for a formula string."""
    if not formula or "polyline" not in formula.lower():
        return 0, 0
    formulas = 0
    vertices = 0
    for match in POLYLINE_RE.finditer(formula):
        formulas += 1
        inner = match.group(1).strip()
        if not inner:
            continue
        # POLYLINE(xType, yType, x1, y1, ...) -> first 2 args are coordinate mode flags
        arg_count = inner.count(",") + 1
        if arg_count > 2:
            vertices += (arg_count - 2) // 2
    return formulas, vertices


def _scan_page_geometry(
    xml_bytes: bytes,
    page_name: str,
    page_part: str,
) -> tuple[int, int, int, int, int, int, tuple[PolylineHotspot, ...], list[str]]:
    """Stream-scan one page XML for shapes, geometry, rows, and POLYLINE vertices."""
    warnings: list[str] = []
    try:
        root = parse_xml_bytes(xml_bytes)
    except etree.XMLSyntaxError as exc:
        warnings.append(f"页面 {page_name} ({page_part}) XML 解析失败：{exc}")
        return 0, 0, 0, 0, 0, 0, (), warnings

    shape_count = 0
    geometry_count = 0
    row_count = 0
    polyline_count = 0
    polyline_vertices = 0
    hotspots: list[PolylineHotspot] = []

    for elem in root.iter():
        tag = local_name(elem.tag)
        if tag == "Shape":
            shape_count += 1
            shape_id = (elem.get("ID") or "").strip()
            shape_name = (elem.get("Name") or elem.get("NameU") or f"Shape.{shape_id}").strip()
            shape_verts = 0
            shape_pl_count = 0

            # Inspect direct Section[@N='Geometry'] children of this Shape (avoid double-counting group subshapes)
            for child in elem:
                if local_name(child.tag) == "Section" and (child.get("N") or "") == "Geometry":
                    geometry_count += 1
                    for row in child:
                        if local_name(row.tag) != "Row":
                            continue
                        row_count += 1
                        for cell in row:
                            if local_name(cell.tag) != "Cell":
                                continue
                            formula = cell.get("F") or ""
                            if formula and "polyline" in formula.lower():
                                fc, vc = _count_polyline_vertices_in_formula(formula)
                                shape_pl_count += fc
                                shape_verts += vc

            if shape_pl_count > 0:
                polyline_count += shape_pl_count
                polyline_vertices += shape_verts
                if shape_verts >= 500:
                    hotspots.append(
                        PolylineHotspot(
                            page_name=page_name,
                            page_part=page_part,
                            shape_id=shape_id,
                            shape_name=shape_name,
                            vertex_count=shape_verts,
                            formula_count=shape_pl_count,
                        )
                    )

    hotspots.sort(key=lambda h: h.vertex_count, reverse=True)
    max_verts = hotspots[0].vertex_count if hotspots else 0
    return (
        shape_count,
        geometry_count,
        row_count,
        polyline_count,
        polyline_vertices,
        max_verts,
        tuple(hotspots[:5]),
        warnings,
    )


def _build_insights(
    masters: tuple[MasterInfo, ...],
    media: tuple,
    pages: tuple[PageInfo, ...],
) -> tuple[InsightItem, ...]:
    insights: list[InsightItem] = []

    removable_patterns = [m for m in masters if m.removable and m.is_custom_pattern]
    if removable_patterns:
        total_u = sum(m.uncompressed_bytes for m in removable_patterns)
        severity = "critical" if (len(removable_patterns) >= 50 or total_u >= 5 * 1024 * 1024) else "warning"
        insights.append(
            InsightItem(
                severity=severity,
                category="masters",
                title=f"{len(removable_patterns):,} 个未用自定义图案（{format_bytes(total_u)}）",
                detail="零引用自定义图案，可直接清理",
                target_tab="masters",
                filter_key="removable_pattern",
                impact_uncompressed_bytes=total_u,
            )
        )

    removable_ordinary = [m for m in masters if m.removable and not m.is_custom_pattern]
    if removable_ordinary:
        total_u = sum(m.uncompressed_bytes for m in removable_ordinary)
        insights.append(
            InsightItem(
                severity="warning" if total_u >= 2 * 1024 * 1024 else "info",
                category="masters",
                title=f"{len(removable_ordinary):,} 个未用母版（{format_bytes(total_u)}）",
                detail="页面未引用，可直接清理",
                target_tab="masters",
                filter_key="removable_ordinary",
                impact_uncompressed_bytes=total_u,
            )
        )

    large_emfs = [m for m in media if m.is_large_emf]
    if large_emfs:
        total_u = sum(m.uncompressed_bytes for m in large_emfs)
        top = max(large_emfs, key=lambda m: m.uncompressed_bytes)
        loc = "、".join(top.page_names) if top.page_names else (top.referenced_by[0] if top.referenced_by else "")
        loc_part = f"，{loc}" if loc else ""
        insights.append(
            InsightItem(
                severity="critical",
                category="media",
                title=f"{len(large_emfs)} 个巨型 EMF（共 {format_bytes(total_u)}）",
                detail=f"最大 {top.filename}（{format_bytes(top.uncompressed_bytes)}{loc_part}），建议在 Visio 中手动替换",
                target_tab="media",
                filter_key="large_emf",
                impact_uncompressed_bytes=total_u,
            )
        )

    convertible_bmps = [m for m in media if m.is_bmp and m.bmp_convertible and not m.is_orphaned]
    if convertible_bmps:
        total_u = sum(m.uncompressed_bytes for m in convertible_bmps)
        insights.append(
            InsightItem(
                severity="warning" if total_u >= 5 * 1024 * 1024 else "info",
                category="media",
                title=f"{len(convertible_bmps)} 张未压缩 BMP（{format_bytes(total_u)}）",
                detail="可无损转为 PNG",
                target_tab="media",
                filter_key="bmp",
                impact_uncompressed_bytes=total_u,
            )
        )

    orphaned_media = [m for m in media if m.is_orphaned]
    if orphaned_media:
        total_u = sum(m.uncompressed_bytes for m in orphaned_media)
        insights.append(
            InsightItem(
                severity="warning" if total_u >= 1024 * 1024 else "info",
                category="media",
                title=f"{len(orphaned_media)} 个孤立图片（{format_bytes(total_u)}）",
                detail="未被页面引用，可直接清理",
                target_tab="media",
                filter_key="orphaned",
                impact_uncompressed_bytes=total_u,
            )
        )

    dense_pages = [p for p in pages if p.polyline_vertices >= HIGH_DENSITY_POLYLINE_THRESHOLD]
    if dense_pages:
        dense_pages.sort(key=lambda p: p.polyline_vertices, reverse=True)
        top_page = dense_pages[0]
        hotspot_hint = f" Shape {top_page.top_hotspots[0].shape_id}" if top_page.top_hotspots else ""
        insights.append(
            InsightItem(
                severity="warning",
                category="pages",
                title=f"{len(dense_pages)} 页含超密折线（最高 {top_page.polyline_vertices:,} 点）",
                detail=f"{top_page.display_name}{hotspot_hint}，建议降采样后重贴",
                target_tab="pages",
                filter_key="polyline",
                impact_uncompressed_bytes=top_page.uncompressed_bytes,
            )
        )

    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    insights.sort(key=lambda item: (severity_rank.get(item.severity, 3), -item.impact_uncompressed_bytes))
    return tuple(insights)


def inspect_vsdx(
    source_path: str | Path,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> InspectionReport:
    """Perform a complete read-only streaming inspection of a .vsdx file."""
    t0 = time.perf_counter()
    path = Path(source_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")

    _check_cancel(cancel_event)
    _emit_progress(progress_cb, 5, "1/3 读取包结构...")

    disk_bytes = path.stat().st_size
    all_warnings: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        _check_cancel(cancel_event)
        breakdown = _compute_storage_breakdown(zf)
        uncompressed_bytes = breakdown.total_uncompressed
        page_meta = _load_page_metadata(zf)
        page_parts = discover_page_parts(zf)
        page_name_by_part = {
            part: (page_meta[part][1] or page_meta[part][2] or posixpath.basename(part))
            if part in page_meta
            else posixpath.basename(part)
            for part in page_parts
        }

        _emit_progress(progress_cb, 25, "2/3 分析母版引用...")
        records, shortcut_refs = load_master_records(zf)
        records, gc_plan = analyze_master_reachability(
            zf,
            records=records,
            shortcut_refs=shortcut_refs,
            cancel_event=cancel_event,
        )
        all_warnings.extend(gc_plan.warnings)
        reason_map = gc_plan.reason_map()

        masters_list: list[MasterInfo] = []
        for rec in records:
            reachable = rec.master_id in gc_plan.reachable_master_ids
            removable = (
                rec.master_id in gc_plan.removable_ordinary_master_ids
                or rec.master_id in gc_plan.removable_pattern_master_ids
            )
            masters_list.append(
                MasterInfo(
                    master_id=rec.master_id,
                    name=rec.name,
                    name_u=rec.name_u,
                    master_type=rec.master_type,
                    pattern_flags=rec.pattern_flags,
                    hidden=rec.hidden,
                    unique_id=rec.unique_id,
                    base_id=rec.base_id,
                    part_path=rec.part_path,
                    rels_path=rec.rels_path,
                    uncompressed_bytes=rec.uncompressed_bytes,
                    compressed_bytes=rec.compressed_bytes,
                    is_custom_pattern=rec.is_custom_pattern,
                    is_system_protected=rec.is_system_protected,
                    reachable=reachable,
                    reach_reason=reason_map.get(rec.master_id, ""),
                    removable=removable,
                )
            )
        masters_list.sort(key=lambda m: (not m.removable, -m.uncompressed_bytes, m.master_id))
        masters_tuple = tuple(masters_list)

        _emit_progress(progress_cb, 60, "3/3 扫描图片与页面...")
        media_analyses = analyze_media_assets(
            zf,
            page_name_by_part=page_name_by_part,
            cancel_event=cancel_event,
        )
        media_list = sorted((a.info for a in media_analyses), key=lambda m: (-m.uncompressed_bytes, m.filename))
        media_tuple = tuple(media_list)

        # Map page_part -> (media_count, media_uncompressed_bytes)
        media_by_page: dict[str, list[int]] = {}
        for analysis in media_analyses:
            seen_pages: set[str] = set()
            for ref in analysis.references:
                if ref.owner_part in page_name_by_part and ref.owner_part not in seen_pages:
                    seen_pages.add(ref.owner_part)
                    media_by_page.setdefault(ref.owner_part, []).append(analysis.info.uncompressed_bytes)

        info_by_part = {normalize_part_path(i.filename): i for i in zf.infolist() if not i.is_dir()}
        pages_list: list[PageInfo] = []
        total_pages = max(1, len(page_parts))
        for idx, p_part in enumerate(page_parts):
            _check_cancel(cancel_event)
            pct = 65 + int((idx / total_pages) * 30)
            _emit_progress(progress_cb, pct, f"3/3 扫描页面 ({idx + 1}/{len(page_parts)})...")

            pid, pname, pname_u, is_bg = page_meta.get(
                p_part, (str(idx + 1), posixpath.basename(p_part), "", False)
            )
            display = pname or pname_u or posixpath.basename(p_part)
            zinfo = info_by_part[p_part]
            (
                shape_cnt,
                geom_cnt,
                row_cnt,
                pl_cnt,
                pl_verts,
                max_verts,
                hotspots,
                p_warnings,
            ) = _scan_page_geometry(zf.read(zinfo), display, p_part)
            all_warnings.extend(p_warnings)

            page_media_sizes = media_by_page.get(p_part, [])
            pages_list.append(
                PageInfo(
                    page_id=pid,
                    name=pname,
                    name_u=pname_u,
                    part_path=p_part,
                    is_background=is_bg,
                    uncompressed_bytes=zinfo.file_size,
                    compressed_bytes=zinfo.compress_size,
                    shape_count=shape_cnt,
                    geometry_count=geom_cnt,
                    row_count=row_cnt,
                    polyline_count=pl_cnt,
                    polyline_vertices=pl_verts,
                    max_shape_vertices=max_verts,
                    media_count=len(page_media_sizes),
                    media_uncompressed_bytes=sum(page_media_sizes),
                    top_hotspots=hotspots,
                )
            )

        pages_tuple = tuple(pages_list)
        insights = _build_insights(masters_tuple, media_tuple, pages_tuple)

    _emit_progress(progress_cb, 100, "分析完成")
    elapsed = time.perf_counter() - t0
    return InspectionReport(
        source_path=str(path),
        filename=path.name,
        disk_bytes=disk_bytes,
        uncompressed_bytes=uncompressed_bytes,
        elapsed_seconds=elapsed,
        breakdown=breakdown,
        masters=masters_tuple,
        media=media_tuple,
        pages=pages_tuple,
        insights=insights,
        warnings=tuple(all_warnings),
    )
