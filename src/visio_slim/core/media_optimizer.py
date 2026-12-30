"""L3 orphaned media cleanup and lossless BMP -> PNG optimization with full OPC sync."""

from __future__ import annotations

import io
import posixpath
import threading
import zipfile
from dataclasses import dataclass

from lxml import etree
from PIL import Image

from visio_slim.core.models import CancelledError, MediaInfo, SlimOptions
from visio_slim.core.opc import (
    R_ID_ATTR,
    ensure_content_type_default,
    local_name,
    make_relative_target,
    normalize_part_path,
    owner_part_for_rels,
    parse_rels_bytes,
    parse_xml_bytes,
    rename_content_type_override,
    remove_content_type_overrides,
    resolve_target_path,
    serialize_xml,
)

LARGE_EMF_THRESHOLD_BYTES = 10 * 1024 * 1024  # 10 MB uncompressed
SUPPORTED_LOSSLESS_BMP_MODES = frozenset({"1", "L", "P", "RGB", "RGBA"})


@dataclass(frozen=True)
class MediaReference:
    """A single relationship reference from an owner XML part to a media part."""

    owner_part: str
    rels_path: str
    rel_id: str
    rel_type: str
    target: str


@dataclass(frozen=True)
class MediaAnalysis:
    """Detailed media reverse-index record for both inspection and L3 optimization."""

    info: MediaInfo
    references: tuple[MediaReference, ...]


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("操作已取消")


def _inspect_owner_foreign_data(
    xml_bytes: bytes,
    target_rel_ids: set[str],
) -> tuple[dict[str, list[str]], list[str]]:
    """Inspect how target_rel_ids are referenced inside an owner XML part.

    Returns:
        rel_foreign_types: mapping rel_id -> list of ForeignType values found on <ForeignData>
        inline_notes: any non-standard reference anomalies found
    """
    rel_foreign_types: dict[str, list[str]] = {rid: [] for rid in target_rel_ids}
    anomalies: list[str] = []

    try:
        root = parse_xml_bytes(xml_bytes)
    except etree.XMLSyntaxError as exc:
        anomalies.append(f"XML 解析失败：{exc}")
        return rel_foreign_types, anomalies

    for elem in root.iter():
        if local_name(elem.tag) != "ForeignData":
            continue
        foreign_type = (elem.get("ForeignType") or "").strip()
        for child in elem:
            if local_name(child.tag) == "Rel":
                rid = (child.get(R_ID_ATTR) or child.get("id") or "").strip()
                if rid in rel_foreign_types:
                    rel_foreign_types[rid].append(foreign_type or "Unknown")

    return rel_foreign_types, anomalies


def analyze_media_assets(
    zf: zipfile.ZipFile,
    page_name_by_part: dict[str, str] | None = None,
    excluded_parts: set[str] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[MediaAnalysis]:
    """Build a package-wide reverse index for all media assets under visio/media/."""
    _check_cancel(cancel_event)
    excluded = {normalize_part_path(p) for p in (excluded_parts or set())}
    page_names = page_name_by_part or {}

    info_by_part = {
        normalize_part_path(info.filename): info
        for info in zf.infolist()
        if not info.is_dir()
    }

    media_parts = sorted(
        p for p in info_by_part if p.startswith("visio/media/") and "/_rels/" not in p and p not in excluded
    )
    if not media_parts:
        return []

    media_set = set(media_parts)
    refs_by_media: dict[str, list[MediaReference]] = {p: [] for p in media_parts}

    # Scan all active .rels files to build reverse references
    for part_path, info in info_by_part.items():
        if part_path in excluded or not part_path.endswith(".rels"):
            continue
        owner = owner_part_for_rels(part_path)
        if owner is None or (owner and owner in excluded):
            continue
        _check_cancel(cancel_event)
        try:
            rels = parse_rels_bytes(zf.read(info))
        except etree.XMLSyntaxError:
            continue
        for rel in rels:
            if rel.is_external or not rel.target:
                continue
            try:
                resolved = resolve_target_path(part_path, rel.target)
            except ValueError:
                continue
            if resolved in media_set:
                refs_by_media[resolved].append(
                    MediaReference(
                        owner_part=owner,
                        rels_path=part_path,
                        rel_id=rel.rel_id,
                        rel_type=rel.rel_type,
                        target=rel.target,
                    )
                )

    # Group BMP references by owner XML so each XML is parsed at most once
    owner_to_bmp_rids: dict[str, set[str]] = {}
    for mp in media_parts:
        if mp.lower().endswith(".bmp"):
            for ref in refs_by_media[mp]:
                if ref.owner_part and ref.owner_part in info_by_part:
                    owner_to_bmp_rids.setdefault(ref.owner_part, set()).add(ref.rel_id)

    owner_foreign_map: dict[str, dict[str, list[str]]] = {}
    owner_anomalies: dict[str, list[str]] = {}
    for owner_part, rids in owner_to_bmp_rids.items():
        _check_cancel(cancel_event)
        fmap, anomalies = _inspect_owner_foreign_data(zf.read(info_by_part[owner_part]), rids)
        owner_foreign_map[owner_part] = fmap
        if anomalies:
            owner_anomalies[owner_part] = anomalies

    results: list[MediaAnalysis] = []
    for mp in media_parts:
        _check_cancel(cancel_event)
        zinfo = info_by_part[mp]
        filename = posixpath.basename(mp)
        ext = posixpath.splitext(filename)[1].lower().lstrip(".")
        refs = tuple(refs_by_media[mp])
        is_orphaned = len(refs) == 0
        is_bmp = ext == "bmp"
        is_large_emf = ext in ("emf", "wmf") and zinfo.file_size >= LARGE_EMF_THRESHOLD_BYTES

        referenced_owners = tuple(sorted({r.owner_part or "(package)" for r in refs}))
        matched_pages = tuple(
            sorted({page_names[r.owner_part] for r in refs if r.owner_part in page_names})
        )

        foreign_types_collected: list[str] = []
        bmp_convertible = False
        bmp_skip_reason = ""

        if is_bmp and not is_orphaned:
            all_bitmap = True
            reasons: list[str] = []
            for ref in refs:
                if ref.owner_part in owner_anomalies:
                    all_bitmap = False
                    reasons.append(f"{ref.owner_part} 解析异常")
                    continue
                ftypes = owner_foreign_map.get(ref.owner_part, {}).get(ref.rel_id, [])
                if not ftypes:
                    all_bitmap = False
                    reasons.append(f"{ref.owner_part} 存在非 ForeignData 关系引用 ({ref.rel_id})")
                    continue
                for ft in ftypes:
                    foreign_types_collected.append(ft)
                    if ft.lower() != "bitmap":
                        all_bitmap = False
                        reasons.append(f"包含非 Bitmap 引用 (ForeignType={ft})")
            bmp_convertible = all_bitmap
            if not all_bitmap:
                bmp_skip_reason = "；".join(dict.fromkeys(reasons))

        info = MediaInfo(
            part_path=mp,
            filename=filename,
            extension=ext,
            uncompressed_bytes=zinfo.file_size,
            compressed_bytes=zinfo.compress_size,
            referenced_by=referenced_owners,
            page_names=matched_pages,
            is_orphaned=is_orphaned,
            is_bmp=is_bmp,
            bmp_convertible=bmp_convertible,
            bmp_skip_reason=bmp_skip_reason,
            is_large_emf=is_large_emf,
            foreign_types=tuple(sorted(set(foreign_types_collected))),
        )
        results.append(MediaAnalysis(info=info, references=refs))

    return results


def _allocate_png_part_path(old_bmp_part: str, occupied_parts: set[str]) -> str:
    """Allocate a collision-free .png part path in the same directory."""
    base, _ = posixpath.splitext(old_bmp_part)
    candidate = f"{base}.png"
    occupied_lower = {p.lower() for p in occupied_parts}
    if candidate.lower() not in occupied_lower:
        return candidate
    idx = 1
    while True:
        suffix = "_slim" if idx == 1 else f"_slim_{idx}"
        candidate = f"{base}{suffix}.png"
        if candidate.lower() not in occupied_lower:
            return candidate
        idx += 1


def _transcode_bmp_to_png_lossless(bmp_bytes: bytes) -> tuple[bytes | None, str]:
    """Convert BMP bytes to lossless PNG. Returns (png_bytes or None, skip_reason)."""
    try:
        with Image.open(io.BytesIO(bmp_bytes)) as img:
            img.load()
            if img.mode not in SUPPORTED_LOSSLESS_BMP_MODES:
                return None, f"不支持的色彩模式 ({img.mode})"
            out = io.BytesIO()
            img.save(out, format="PNG", optimize=True)
            png_bytes = out.getvalue()
    except Exception as exc:  # noqa: BLE001
        return None, f"读取失败：{exc}"

    if len(png_bytes) >= len(bmp_bytes):
        return None, "转 PNG 后未变小"
    return png_bytes, ""


def _optimize_existing_bitmap(
    raw_bytes: bytes,
    ext: str,
    *,
    downsample: bool,
    max_dim: int,
    jpeg_quality: int,
    optimize_png: bool,
) -> tuple[bytes | None, str]:
    """Optimize an existing PNG/JPEG bitmap in place (same format, strictly smaller only)."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            w, h = img.size
            resized = False
            work = img
            if downsample and max_dim > 0 and max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                new_w = max(1, int(round(w * scale)))
                new_h = max(1, int(round(h * scale)))
                work = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                resized = True

            out = io.BytesIO()
            if ext == "png":
                if not resized and not optimize_png:
                    return None, ""
                work.save(out, format="PNG", optimize=True, compress_level=9)
            elif ext in ("jpg", "jpeg"):
                if not downsample:
                    return None, ""
                if work.mode not in ("RGB", "L"):
                    work = work.convert("RGB")
                work.save(out, format="JPEG", quality=jpeg_quality, optimize=True)
            else:
                return None, ""
            new_bytes = out.getvalue()
    except Exception as exc:  # noqa: BLE001
        return None, f"读取失败：{exc}"

    if len(new_bytes) >= len(raw_bytes):
        return None, ""
    return new_bytes, ""


def _transcode_tiff_to_png(
    tiff_bytes: bytes,
    *,
    downsample: bool,
    max_dim: int,
) -> tuple[bytes | None, str]:
    """Convert TIFF bytes to PNG (optionally downsampled). Strictly smaller only."""
    try:
        with Image.open(io.BytesIO(tiff_bytes)) as img:
            img.load()
            if img.mode not in SUPPORTED_LOSSLESS_BMP_MODES:
                work = img.convert("RGBA" if "A" in img.mode else "RGB")
            else:
                work = img
            w, h = work.size
            if downsample and max_dim > 0 and max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                work = work.resize(
                    (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                    Image.Resampling.LANCZOS,
                )
            out = io.BytesIO()
            work.save(out, format="PNG", optimize=True, compress_level=9)
            png_bytes = out.getvalue()
    except Exception as exc:  # noqa: BLE001
        return None, f"读取失败：{exc}"

    if len(png_bytes) >= len(tiff_bytes):
        return None, "转 PNG 后未变小"
    return png_bytes, ""


def _is_pure_bitmap_media(
    zf: zipfile.ZipFile,
    info_by_part: dict[str, zipfile.ZipInfo],
    references: tuple[MediaReference, ...],
) -> bool:
    """Return True iff every reference to this media is an external ForeignType='Bitmap' <Rel>."""
    if not references:
        return False
    owner_rids: dict[str, set[str]] = {}
    for ref in references:
        if not ref.owner_part or ref.owner_part not in info_by_part:
            return False
        owner_rids.setdefault(ref.owner_part, set()).add(ref.rel_id)

    for owner_part, rids in owner_rids.items():
        fmap, anomalies = _inspect_owner_foreign_data(zf.read(info_by_part[owner_part]), rids)
        if anomalies:
            return False
        for rid in rids:
            ftypes = fmap.get(rid, [])
            if not ftypes or any(ft.lower() != "bitmap" for ft in ftypes):
                return False
    return True


def apply_media_optimization(
    zf: zipfile.ZipFile,
    options: SlimOptions,
    ct_root: etree._Element,
    deletions: set[str],
    replacements: dict[str, bytes],
    cancel_event: threading.Event | None = None,
) -> tuple[int, int, int, list[str], list[str]]:
    """Apply L3 orphaned media removal, BMP/TIFF -> PNG transcoding, and optional deep bitmap compression.

    Must be called AFTER L2 master GC populates `deletions` so media exclusively referenced by
    deleted masters is accurately identified as orphaned.

    Returns:
        (removed_orphaned_count, converted_bmp_count, optimized_image_count, warnings, skipped_items)
    """
    _check_cancel(cancel_event)
    need_deep_media = options.optimize_png_lossless or options.downsample_images
    if not options.remove_orphaned_media and not options.convert_bmp_to_png and not need_deep_media:
        return 0, 0, 0, [], []

    info_by_part = {
        normalize_part_path(info.filename): info
        for info in zf.infolist()
        if not info.is_dir()
    }

    analyses = analyze_media_assets(
        zf,
        excluded_parts=deletions,
        cancel_event=cancel_event,
    )

    removed_orphaned = 0
    converted_bmp = 0
    optimized_images = 0
    warnings: list[str] = []
    skipped_items: list[str] = []

    # 1. Remove orphaned media
    if options.remove_orphaned_media:
        orphaned_parts: set[str] = set()
        for item in analyses:
            if item.info.is_orphaned:
                orphaned_parts.add(item.info.part_path)
                deletions.add(item.info.part_path)
                removed_orphaned += 1
        if orphaned_parts:
            remove_content_type_overrides(ct_root, orphaned_parts)

    occupied_parts = (set(info_by_part.keys()) - deletions) | set(replacements.keys())
    rels_updates: dict[str, dict[str, str]] = {}  # rels_path -> {rel_id: new_target}
    owner_foreign_updates: dict[str, set[str]] = {}  # owner_part -> {rel_id}

    # 2. Lossless BMP -> PNG conversion with four-way atomic sync
    if options.convert_bmp_to_png:
        for item in analyses:
            _check_cancel(cancel_event)
            if not item.info.is_bmp or item.info.is_orphaned:
                continue
            if not item.info.bmp_convertible:
                msg = f"跳过 {item.info.filename}：{item.info.bmp_skip_reason}"
                skipped_items.append(msg)
                warnings.append(msg)
                continue

            old_part = item.info.part_path
            bmp_bytes = zf.read(info_by_part[old_part])
            png_bytes, skip_reason = _transcode_bmp_to_png_lossless(bmp_bytes)
            if png_bytes is None:
                skipped_items.append(f"跳过 {item.info.filename}：{skip_reason}")
                continue

            if options.downsample_images:
                down_bytes, _ = _optimize_existing_bitmap(
                    png_bytes,
                    "png",
                    downsample=True,
                    max_dim=options.max_image_dimension,
                    jpeg_quality=options.jpeg_quality,
                    optimize_png=True,
                )
                if down_bytes is not None:
                    png_bytes = down_bytes

            new_part = _allocate_png_part_path(old_part, occupied_parts)
            occupied_parts.discard(old_part)
            occupied_parts.add(new_part)

            deletions.add(old_part)
            replacements[new_part] = png_bytes

            for ref in item.references:
                new_target = make_relative_target(ref.rels_path, new_part)
                rels_updates.setdefault(ref.rels_path, {})[ref.rel_id] = new_target
                if ref.owner_part:
                    owner_foreign_updates.setdefault(ref.owner_part, set()).add(ref.rel_id)

            ensure_content_type_default(ct_root, "png", "image/png")
            rename_content_type_override(ct_root, old_part, new_part, "image/png")
            converted_bmp += 1

    # 3. Deep media optimization: TIFF -> PNG and PNG/JPEG downsampling / recompression
    if need_deep_media:
        for item in analyses:
            _check_cancel(cancel_event)
            if item.info.is_orphaned or item.info.part_path in deletions:
                continue
            ext = item.info.extension
            if ext in ("tif", "tiff"):
                if not _is_pure_bitmap_media(zf, info_by_part, item.references):
                    continue
                old_part = item.info.part_path
                raw = zf.read(info_by_part[old_part])
                png_bytes, _ = _transcode_tiff_to_png(
                    raw,
                    downsample=options.downsample_images,
                    max_dim=options.max_image_dimension,
                )
                if png_bytes is None:
                    continue
                new_part = _allocate_png_part_path(old_part, occupied_parts)
                occupied_parts.discard(old_part)
                occupied_parts.add(new_part)

                deletions.add(old_part)
                replacements[new_part] = png_bytes

                for ref in item.references:
                    new_target = make_relative_target(ref.rels_path, new_part)
                    rels_updates.setdefault(ref.rels_path, {})[ref.rel_id] = new_target
                    if ref.owner_part:
                        owner_foreign_updates.setdefault(ref.owner_part, set()).add(ref.rel_id)

                ensure_content_type_default(ct_root, "png", "image/png")
                rename_content_type_override(ct_root, old_part, new_part, "image/png")
                optimized_images += 1

            elif ext in ("png", "jpg", "jpeg"):
                if not _is_pure_bitmap_media(zf, info_by_part, item.references):
                    continue
                old_part = item.info.part_path
                raw = zf.read(info_by_part[old_part])
                new_bytes, _ = _optimize_existing_bitmap(
                    raw,
                    ext,
                    downsample=options.downsample_images,
                    max_dim=options.max_image_dimension,
                    jpeg_quality=options.jpeg_quality,
                    optimize_png=options.optimize_png_lossless,
                )
                if new_bytes is not None:
                    replacements[old_part] = new_bytes
                    optimized_images += 1

    # Apply batched .rels rewrites
    for rels_path, rid_to_target in rels_updates.items():
        raw = replacements.get(rels_path)
        if raw is None:
            raw = zf.read(info_by_part[rels_path])
        rels_root = parse_xml_bytes(raw)
        for child in rels_root:
            if local_name(child.tag) == "Relationship":
                rid = (child.get("Id") or "").strip()
                if rid in rid_to_target:
                    child.set("Target", rid_to_target[rid])
        replacements[rels_path] = serialize_xml(rels_root)

    # Apply batched <ForeignData CompressionType="PNG"/> rewrites
    for owner_part, rids in owner_foreign_updates.items():
        raw = replacements.get(owner_part)
        if raw is None:
            raw = zf.read(info_by_part[owner_part])
        owner_root = parse_xml_bytes(raw)
        for elem in owner_root.iter():
            if local_name(elem.tag) != "ForeignData":
                continue
            matched = False
            for child in elem:
                if local_name(child.tag) == "Rel":
                    rid = (child.get(R_ID_ATTR) or child.get("id") or "").strip()
                    if rid in rids:
                        matched = True
                        break
            if matched:
                elem.set("CompressionType", "PNG")
                if "CompressionLevel" in elem.attrib:
                    del elem.attrib["CompressionLevel"]
        replacements[owner_part] = serialize_xml(owner_root)

    return removed_orphaned, converted_bmp, optimized_images, warnings, skipped_items
