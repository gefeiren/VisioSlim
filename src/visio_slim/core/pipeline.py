"""Orchestration pipeline for read-only inspection and atomic lossless .vsdx optimization."""

from __future__ import annotations

import os
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Callable

from visio_slim.core.inspector import inspect_vsdx
from visio_slim.core.media_optimizer import apply_media_optimization
from visio_slim.core.models import CancelledError, SlimOptions, SlimResult
from visio_slim.core.opc import (
    CONTENT_TYPES_PART,
    normalize_part_path,
    parse_xml_bytes,
    serialize_xml,
)
from visio_slim.core.polyline_optimizer import apply_polyline_simplification
from visio_slim.core.reference_graph import (
    analyze_master_reachability,
    apply_master_gc,
    load_master_records,
)
from visio_slim.core.validator import validate_vsdx

ProgressCallback = Callable[[int, str], None]


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("瘦身任务已取消")


def _emit_progress(cb: ProgressCallback | None, percent: int, message: str) -> None:
    if cb is not None:
        cb(max(0, min(100, percent)), message)


def resolve_default_output_path(
    source_path: str | Path,
    output_dir: str | Path | None = None,
) -> Path:
    """Return a non-colliding <stem>_slim.vsdx path (incrementing _slim_2, _slim_3, ...)."""
    src = Path(source_path)
    target_dir = Path(output_dir) if output_dir is not None else src.parent
    stem = src.stem
    suffix = src.suffix or ".vsdx"

    candidate = target_dir / f"{stem}_slim{suffix}"
    if not candidate.exists():
        return candidate

    index = 2
    while True:
        candidate = target_dir / f"{stem}_slim_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def slim_vsdx(
    source_path: str | Path,
    output_path: str | Path | None = None,
    options: SlimOptions | None = None,
    force_overwrite: bool = False,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> SlimResult:
    """Optimize a .vsdx file safely using temp-file + OPC validation + atomic rename."""
    t0 = time.perf_counter()
    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"源文件不存在：{src}")

    opts = options or SlimOptions()
    dst = Path(output_path) if output_path is not None else resolve_default_output_path(src)

    # Hard data-safety red line: never overwrite source in-place unless explicitly forced
    if src.resolve() == dst.resolve() and not force_overwrite:
        raise ValueError("不能覆盖原文件，请更换保存路径。")

    dst.parent.mkdir(parents=True, exist_ok=True)
    before_disk_bytes = src.stat().st_size

    _check_cancel(cancel_event)
    _emit_progress(progress_cb, 5, "分析母版引用...")

    deletions: set[str] = set()
    replacements: dict[str, bytes] = {}
    warnings: list[str] = []
    skipped_items: list[str] = []

    with zipfile.ZipFile(src, "r") as zf:
        infolist = [info for info in zf.infolist() if not info.is_dir()]
        before_uncompressed_bytes = sum(info.file_size for info in infolist)
        info_by_part = {normalize_part_path(info.filename): info for info in infolist}

        if CONTENT_TYPES_PART not in info_by_part:
            raise ValueError(f"源文件缺少 {CONTENT_TYPES_PART}，不是合法的 .vsdx 文档。")

        ct_root = parse_xml_bytes(zf.read(info_by_part[CONTENT_TYPES_PART]))

        # Stage 1: Master & Custom Pattern GC
        _emit_progress(progress_cb, 15, "分析母版引用...")
        records, shortcut_refs = load_master_records(zf)
        before_masters_count = len(records)
        records, gc_plan = analyze_master_reachability(
            zf,
            records=records,
            shortcut_refs=shortcut_refs,
            cancel_event=cancel_event,
        )
        warnings.extend(gc_plan.warnings)

        _emit_progress(progress_cb, 30, "清理未用母版...")
        removed_ordinary, removed_pattern = apply_master_gc(
            zf=zf,
            records=records,
            plan=gc_plan,
            options=opts,
            ct_root=ct_root,
            deletions=deletions,
            replacements=replacements,
        )

        # Stage 2: Orphaned Media, BMP/TIFF -> PNG, and optional deep bitmap compression
        _emit_progress(progress_cb, 45, "优化图片...")
        removed_orphaned, converted_bmp, optimized_images, media_warnings, media_skipped = (
            apply_media_optimization(
                zf=zf,
                options=opts,
                ct_root=ct_root,
                deletions=deletions,
                replacements=replacements,
                cancel_event=cancel_event,
            )
        )
        warnings.extend(media_warnings)
        skipped_items.extend(media_skipped)

        # Stage 2.5: Optional dense POLYLINE simplification
        simplified_vertices = 0
        if opts.simplify_polylines:
            _emit_progress(progress_cb, 58, "简化超密折线...")
            simplified_vertices = apply_polyline_simplification(
                zf=zf,
                options=opts,
                deletions=deletions,
                replacements=replacements,
                cancel_event=cancel_event,
            )

        # Update [Content_Types].xml if any mutation occurred
        if deletions or replacements:
            replacements[CONTENT_TYPES_PART] = serialize_xml(ct_root)

        # Stage 3: Stream-write to sibling temp file in target directory
        tmp_path = dst.parent / f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp"
        modified_xml_parts = {p for p in replacements if p.endswith(".xml")}
        zip_level = 9 if opts.recompress_zip_max else 6
        precompressed_exts = (".png", ".jpg", ".jpeg", ".webp", ".zip", ".gz")

        try:
            _emit_progress(progress_cb, 65, "打包文件...")
            total_entries = max(1, len(infolist))
            written_lower: set[str] = set()

            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=zip_level) as out_zf:
                for idx, info in enumerate(infolist):
                    _check_cancel(cancel_event)
                    if idx % 200 == 0:
                        pct = 65 + int((idx / total_entries) * 20)
                        _emit_progress(progress_cb, pct, f"打包文件 ({idx}/{len(infolist)})...")

                    norm = normalize_part_path(info.filename)
                    if norm in deletions:
                        continue
                    if norm.lower() in written_lower:
                        continue

                    if norm in replacements:
                        out_zf.writestr(norm, replacements[norm], compress_type=zipfile.ZIP_DEFLATED)
                    else:
                        if opts.recompress_zip_max and not norm.lower().endswith(precompressed_exts):
                            compress_type = zipfile.ZIP_DEFLATED
                        else:
                            compress_type = info.compress_type if info.compress_type in (
                                zipfile.ZIP_STORED,
                                zipfile.ZIP_DEFLATED,
                            ) else zipfile.ZIP_DEFLATED
                        out_zf.writestr(norm, zf.read(info), compress_type=compress_type)
                    written_lower.add(norm.lower())

                # Write newly added parts (e.g., new .png files from BMP/TIFF conversion)
                for new_part, payload in replacements.items():
                    _check_cancel(cancel_event)
                    norm_new = normalize_part_path(new_part)
                    if norm_new.lower() in written_lower:
                        continue
                    out_zf.writestr(norm_new, payload, compress_type=zipfile.ZIP_DEFLATED)
                    written_lower.add(norm_new.lower())

            # Stage 4: Mandatory OPC integrity validation before atomic rename
            _check_cancel(cancel_event)
            _emit_progress(progress_cb, 90, "校验文件...")
            converted_png_parts = {p for p in replacements if p.lower().endswith(".png")}
            validation = validate_vsdx(
                tmp_path,
                modified_xml_parts=modified_xml_parts,
                converted_png_parts=converted_png_parts,
            )
            if not validation.passed:
                detail = "；".join(validation.errors[:5])
                raise RuntimeError(f"文件校验未通过，已取消保存：{detail}")

            with zipfile.ZipFile(tmp_path, "r") as check_zf:
                after_uncompressed_bytes = sum(i.file_size for i in check_zf.infolist() if not i.is_dir())
            after_disk_bytes = tmp_path.stat().st_size

            # Stage 5: Atomic rename to final destination
            _check_cancel(cancel_event)
            _emit_progress(progress_cb, 98, "保存文件...")
            os.replace(tmp_path, dst)

        except BaseException:
            # Always clean up temporary file on cancellation or any failure
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    after_masters_count = max(0, before_masters_count - removed_ordinary - removed_pattern)
    _emit_progress(progress_cb, 100, "瘦身完成")
    elapsed = time.perf_counter() - t0

    return SlimResult(
        source_path=str(src),
        output_path=str(dst),
        elapsed_seconds=elapsed,
        before_disk_bytes=before_disk_bytes,
        after_disk_bytes=after_disk_bytes,
        before_uncompressed_bytes=before_uncompressed_bytes,
        after_uncompressed_bytes=after_uncompressed_bytes,
        before_masters_count=before_masters_count,
        after_masters_count=after_masters_count,
        removed_ordinary_masters=removed_ordinary,
        removed_pattern_masters=removed_pattern,
        removed_orphaned_media=removed_orphaned,
        converted_bmp_count=converted_bmp,
        validation=validation,
        warnings=tuple(warnings),
        skipped_items=tuple(skipped_items),
        optimized_image_count=optimized_images,
        simplified_polyline_vertices=simplified_vertices,
    )


__all__ = [
    "inspect_vsdx",
    "resolve_default_output_path",
    "slim_vsdx",
]
