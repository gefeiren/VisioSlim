"""OPC / Visio XML 8-invariant integrity validator."""

from __future__ import annotations

import posixpath
import zipfile
from pathlib import Path

from lxml import etree

from visio_slim.core.models import ValidationResult
from visio_slim.core.opc import (
    CONTENT_TYPES_PART,
    R_ID_ATTR,
    ROOT_RELS_PART,
    local_name,
    normalize_part_path,
    owner_part_for_rels,
    parse_rels_bytes,
    parse_xml_bytes,
    resolve_target_path,
)
from visio_slim.core.reference_graph import MASTERS_RELS_PART, MASTERS_XML_PART


def validate_vsdx(
    path: str | Path,
    modified_xml_parts: set[str] | None = None,
    converted_png_parts: set[str] | None = None,
) -> ValidationResult:
    """Validate an output .vsdx archive against all 8 OPC / Visio XML invariants."""
    errors: list[str] = []
    warnings: list[str] = []
    file_path = Path(path)

    if not file_path.is_file():
        return ValidationResult(passed=False, errors=(f"输出文件不存在：{file_path}",))

    try:
        zf = zipfile.ZipFile(file_path, "r")
    except zipfile.BadZipFile as exc:
        return ValidationResult(passed=False, errors=(f"无效的 ZIP/VSDX 文件：{exc}",))

    with zf:
        # Invariant 1: No duplicate entries, POSIX forward slashes only, no leading '/' or '..'
        seen_lower: set[str] = set()
        parts: dict[str, zipfile.ZipInfo] = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            raw_name = info.filename
            if "\\" in raw_name or raw_name.startswith("/"):
                errors.append(f"非法 ZIP 路径（含反斜杠或前导斜杠）：{raw_name!r}")
                continue
            try:
                norm = normalize_part_path(raw_name)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if norm != raw_name:
                errors.append(f"非规范 ZIP 路径：{raw_name!r} (应为 {norm!r})")
            key_lower = norm.lower()
            if key_lower in seen_lower:
                errors.append(f"存在重复 ZIP 条目：{raw_name!r}")
            seen_lower.add(key_lower)
            parts[norm] = info

        parts_lower = {k.lower(): k for k in parts}

        # Invariant 2: Core OPC files exist and are well-formed XML
        if CONTENT_TYPES_PART not in parts:
            errors.append(f"缺少核心文件：{CONTENT_TYPES_PART}")
        if ROOT_RELS_PART not in parts:
            errors.append(f"缺少核心文件：{ROOT_RELS_PART}")

        # Invariant 3: [Content_Types].xml alignment
        default_exts: set[str] = set()
        override_parts_lower: set[str] = set()
        if CONTENT_TYPES_PART in parts:
            try:
                ct_root = parse_xml_bytes(zf.read(parts[CONTENT_TYPES_PART]))
                for child in ct_root:
                    tag = local_name(child.tag)
                    if tag == "Default":
                        ext = (child.get("Extension") or "").strip().lower()
                        if ext:
                            default_exts.add(ext)
                    elif tag == "Override":
                        pname = (child.get("PartName") or "").strip()
                        try:
                            norm_override = normalize_part_path(pname)
                        except ValueError as exc:
                            errors.append(f"[Content_Types].xml 非法 Override：{exc}")
                            continue
                        if norm_override.lower() not in parts_lower:
                            errors.append(f"[Content_Types].xml 悬空 Override：{pname}")
                        else:
                            override_parts_lower.add(norm_override.lower())

                for part_name in parts:
                    if part_name == CONTENT_TYPES_PART:
                        continue
                    if part_name.lower() in override_parts_lower:
                        continue
                    basename = posixpath.basename(part_name)
                    if basename.lower() == ".rels":
                        ext = "rels"
                    else:
                        ext = posixpath.splitext(basename)[1].lower().lstrip(".")
                    if ext not in default_exts:
                        errors.append(f"[Content_Types].xml 缺少扩展名声明：.{ext} ({part_name})")
            except etree.XMLSyntaxError as exc:
                errors.append(f"[Content_Types].xml XML 损坏：{exc}")

        # Invariant 4 & 5: Companion .rels alignment, unique Relationship/@Id, valid Targets
        rels_targets_by_owner: dict[str, dict[str, str]] = {}
        for part_name, zinfo in parts.items():
            if not part_name.endswith(".rels"):
                continue
            owner = owner_part_for_rels(part_name)
            if owner is None:
                errors.append(f"非法 .rels 路径位置：{part_name}")
                continue
            if owner and owner.lower() not in parts_lower:
                errors.append(f"孤立伴生关系文件（宿主不存在）：{part_name} -> 缺少 {owner}")
                continue

            try:
                rels = parse_rels_bytes(zf.read(zinfo))
            except etree.XMLSyntaxError as exc:
                errors.append(f"关系文件 XML 损坏：{part_name} ({exc})")
                continue

            seen_rids: set[str] = set()
            owner_map = rels_targets_by_owner.setdefault(owner, {})
            for rel in rels:
                if not rel.rel_id:
                    errors.append(f"关系文件存在空 Id：{part_name}")
                elif rel.rel_id in seen_rids:
                    errors.append(f"关系文件存在重复 Id={rel.rel_id!r}：{part_name}")
                seen_rids.add(rel.rel_id)

                if rel.is_external:
                    continue
                if not rel.target:
                    errors.append(f"关系文件存在空 Target (Id={rel.rel_id})：{part_name}")
                    continue
                try:
                    resolved = resolve_target_path(part_name, rel.target)
                except ValueError as exc:
                    errors.append(f"关系 Target 非法 ({part_name}, Id={rel.rel_id}): {exc}")
                    continue
                if resolved.lower() not in parts_lower:
                    errors.append(
                        f"悬空关系 Target ({part_name}, Id={rel.rel_id}): {rel.target!r} -> {resolved!r} 不存在"
                    )
                else:
                    owner_map[rel.rel_id] = parts_lower[resolved.lower()]

        # Invariant 6: Modified & core XML well-formedness
        xml_to_parse: set[str] = {
            p
            for p in (
                "visio/document.xml",
                "visio/pages/pages.xml",
                MASTERS_XML_PART,
            )
            if p in parts
        }
        if modified_xml_parts:
            for mp in modified_xml_parts:
                norm_mp = normalize_part_path(mp)
                if norm_mp in parts and norm_mp.endswith(".xml"):
                    xml_to_parse.add(norm_mp)

        parsed_cache: dict[str, etree._Element] = {}
        for xp in sorted(xml_to_parse):
            try:
                parsed_cache[xp] = parse_xml_bytes(zf.read(parts[xp]))
            except etree.XMLSyntaxError as exc:
                errors.append(f"XML 良构性校验失败 ({xp})：{exc}")

        # Invariant 7: Three-way consistency of masters.xml, masters.xml.rels, and master*.xml
        disk_master_parts = {
            p
            for p in parts
            if p.startswith("visio/masters/")
            and p.endswith(".xml")
            and p != MASTERS_XML_PART
            and "/_rels/" not in p
        }
        if MASTERS_XML_PART in parts:
            masters_root = parsed_cache.get(MASTERS_XML_PART)
            if masters_root is not None:
                master_rids_in_xml: set[str] = set()
                for child in masters_root:
                    if local_name(child.tag) != "Master":
                        continue
                    rid = ""
                    for sub in child:
                        if local_name(sub.tag) == "Rel":
                            rid = (sub.get(R_ID_ATTR) or sub.get("id") or "").strip()
                            break
                    if not rid:
                        errors.append(f"masters.xml 中 Master ID={child.get('ID')} 缺少 Rel/@r:id")
                    else:
                        master_rids_in_xml.add(rid)

                rels_map = rels_targets_by_owner.get(MASTERS_XML_PART, {})
                rels_rids = set(rels_map.keys())
                rels_target_parts = set(rels_map.values())

                if master_rids_in_xml != rels_rids:
                    missing_in_rels = master_rids_in_xml - rels_rids
                    extra_in_rels = rels_rids - master_rids_in_xml
                    if missing_in_rels:
                        errors.append(f"masters.xml 引用了不存在的关系 Id：{sorted(missing_in_rels)[:5]}")
                    if extra_in_rels:
                        errors.append(f"masters.xml.rels 残留未被引用的关系 Id：{sorted(extra_in_rels)[:5]}")

                if rels_target_parts != disk_master_parts:
                    orphan_files = disk_master_parts - rels_target_parts
                    missing_files = rels_target_parts - disk_master_parts
                    if orphan_files:
                        errors.append(f"包内存在未在 masters.xml.rels 登记的母版文件：{sorted(orphan_files)[:5]}")
                    if missing_files:
                        errors.append(f"masters.xml.rels 指向不存在的母版文件：{sorted(missing_files)[:5]}")
        elif disk_master_parts:
            errors.append(f"缺少 {MASTERS_XML_PART} 但包内残留母版文件：{sorted(disk_master_parts)[:5]}")

        # Invariant 8: <ForeignData ForeignType="Bitmap"> protocol consistency for external PNG targets
        converted_png_lower = (
            {normalize_part_path(p).lower() for p in converted_png_parts}
            if converted_png_parts is not None
            else None
        )
        for owner_part, rid_map in rels_targets_by_owner.items():
            png_rids = {rid: target for rid, target in rid_map.items() if target.lower().endswith(".png")}
            if not png_rids or not owner_part.endswith(".xml") or owner_part not in parts:
                continue
            root = parsed_cache.get(owner_part)
            if root is None:
                try:
                    root = parse_xml_bytes(zf.read(parts[owner_part]))
                except etree.XMLSyntaxError as exc:
                    errors.append(f"校验 ForeignData 时 XML 解析失败 ({owner_part})：{exc}")
                    continue
            for elem in root.iter():
                if local_name(elem.tag) != "ForeignData":
                    continue
                if (elem.get("ForeignType") or "").strip().lower() != "bitmap":
                    continue
                for child in elem:
                    if local_name(child.tag) == "Rel":
                        rid = (child.get(R_ID_ATTR) or child.get("id") or "").strip()
                        if rid in png_rids:
                            comp = (elem.get("CompressionType") or "").strip().upper()
                            if comp != "PNG":
                                target_lower = png_rids[rid].lower()
                                msg = f"ForeignData 协议不一致 ({owner_part}, {rid})：目标为 PNG 但 CompressionType={comp!r}"
                                if converted_png_lower is None or target_lower in converted_png_lower:
                                    errors.append(msg)
                                else:
                                    warnings.append(msg)

    return ValidationResult(passed=len(errors) == 0, errors=tuple(errors), warnings=tuple(warnings))
