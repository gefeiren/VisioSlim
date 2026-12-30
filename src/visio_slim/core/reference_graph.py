"""L2 conservative reachability analysis and master/pattern garbage collection."""

from __future__ import annotations

import re
import threading
import zipfile
from collections import deque
from dataclasses import dataclass

from lxml import etree

from visio_slim.core.models import CancelledError, GcPlan, SlimOptions
from visio_slim.core.opc import (
    R_ID_ATTR,
    local_name,
    normalize_part_path,
    parse_rels_bytes,
    parse_xml_bytes,
    rels_path_for_part,
    remove_content_type_overrides,
    resolve_target_path,
    serialize_xml,
)

# Verified on real Visio .vsdx files:
# Ordinary shapes and custom pattern masters (PatternFlags="4100") use MasterType "", "1", or "2".
# System-reserved masters (e.g., Dynamic connector = "541", themes/specials = "3"/"4"/"5"/"6") are protected.
RECLAIMABLE_MASTER_TYPES = frozenset({"", "1", "2"})

# Matches USE("PatternName") inside Visio ShapeSheet formulas, supporting escaped "" quotes.
USE_PATTERN_RE = re.compile(r'\bUSE\s*\(\s*"((?:""|[^"])*)"\s*\)', re.IGNORECASE)

# Built-in maximum pattern indices per Visio specification.
# Values strictly above these without a parseable USE("...") formula trigger the conservative fuse.
PATTERN_CELL_THRESHOLDS: dict[str, tuple[int, str]] = {
    "FillPattern": (40, "fill"),
    "ShdwPattern": (40, "fill"),
    "LinePattern": (23, "line"),
    "BeginArrow": (45, "line_end"),
    "EndArrow": (45, "line_end"),
}

MASTERS_XML_PART = "visio/masters/masters.xml"
MASTERS_RELS_PART = "visio/masters/_rels/masters.xml.rels"
DOCUMENT_XML_PART = "visio/document.xml"
PAGES_XML_PART = "visio/pages/pages.xml"


@dataclass(frozen=True)
class MasterRecord:
    """Lightweight master entry parsed from masters.xml and its .rels."""

    master_id: str
    name: str
    name_u: str
    master_type: str
    pattern_flags: int
    hidden: bool
    unique_id: str
    base_id: str
    rel_id: str
    part_path: str
    rels_path: str | None
    uncompressed_bytes: int
    compressed_bytes: int

    @property
    def is_custom_pattern(self) -> bool:
        return self.pattern_flags != 0

    @property
    def is_system_protected(self) -> bool:
        return self.master_type not in RECLAIMABLE_MASTER_TYPES


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("操作已取消")


def _safe_int(value: str | None, default: int = 0) -> int:
    if not value:
        return default
    try:
        return int(float(value.strip()))
    except (ValueError, TypeError):
        return default


def _extract_use_names(formula: str) -> list[str]:
    if not formula or "use" not in formula.lower():
        return []
    matches = USE_PATTERN_RE.findall(formula)
    return [m.replace('""', '"') for m in matches if m]


def load_master_records(zf: zipfile.ZipFile) -> tuple[list[MasterRecord], set[str]]:
    """Parse visio/masters/masters.xml into lightweight MasterRecords and shortcut targets."""
    namelist_map = {normalize_part_path(info.filename): info for info in zf.infolist() if not info.is_dir()}
    if MASTERS_XML_PART not in namelist_map:
        return [], set()

    rel_target_by_id: dict[str, str] = {}
    if MASTERS_RELS_PART in namelist_map:
        for rel in parse_rels_bytes(zf.read(namelist_map[MASTERS_RELS_PART])):
            if not rel.is_external and rel.target:
                try:
                    rel_target_by_id[rel.rel_id] = resolve_target_path(MASTERS_RELS_PART, rel.target)
                except ValueError:
                    continue

    root = parse_xml_bytes(zf.read(namelist_map[MASTERS_XML_PART]))
    records: list[MasterRecord] = []
    shortcut_refs: set[str] = set()

    for elem in root:
        tag = local_name(elem.tag)
        if tag == "MasterShortcut":
            for attr in ("UniqueID", "BaseID", "Name", "NameU", "ID"):
                val = (elem.get(attr) or "").strip()
                if val:
                    shortcut_refs.add(val.lower())
            continue
        if tag != "Master":
            continue

        master_id = (elem.get("ID") or "").strip()
        name = (elem.get("Name") or "").strip()
        name_u = (elem.get("NameU") or "").strip()
        master_type = (elem.get("MasterType") or "").strip()
        pattern_flags = _safe_int(elem.get("PatternFlags"), 0)
        hidden = (elem.get("Hidden") or "").strip() in ("1", "true", "True")
        unique_id = (elem.get("UniqueID") or "").strip()
        base_id = (elem.get("BaseID") or "").strip()

        rel_id = ""
        for child in elem:
            if local_name(child.tag) == "Rel":
                rel_id = (child.get(R_ID_ATTR) or child.get("id") or "").strip()
                break

        part_path = rel_target_by_id.get(rel_id, "")
        part_info = namelist_map.get(part_path)
        uncompressed = part_info.file_size if part_info else 0
        compressed = part_info.compress_size if part_info else 0

        companion_rels = rels_path_for_part(part_path) if part_path else None
        if companion_rels and companion_rels in namelist_map:
            rels_info = namelist_map[companion_rels]
            uncompressed += rels_info.file_size
            compressed += rels_info.compress_size
        else:
            companion_rels = None

        records.append(
            MasterRecord(
                master_id=master_id,
                name=name,
                name_u=name_u,
                master_type=master_type,
                pattern_flags=pattern_flags,
                hidden=hidden,
                unique_id=unique_id,
                base_id=base_id,
                rel_id=rel_id,
                part_path=part_path,
                rels_path=companion_rels,
                uncompressed_bytes=uncompressed,
                compressed_bytes=compressed,
            )
        )

    return records, shortcut_refs


def discover_page_parts(zf: zipfile.ZipFile) -> list[str]:
    """Return all page XML part paths in the package."""
    namelist = {normalize_part_path(info.filename) for info in zf.infolist() if not info.is_dir()}
    discovered: list[str] = []
    seen: set[str] = set()

    pages_rels = rels_path_for_part(PAGES_XML_PART)
    if pages_rels in namelist:
        for rel in parse_rels_bytes(zf.read(pages_rels)):
            if rel.is_external or not rel.target:
                continue
            try:
                target = resolve_target_path(pages_rels, rel.target)
            except ValueError:
                continue
            if target in namelist and target not in seen:
                seen.add(target)
                discovered.append(target)

    # Fallback: include any visio/pages/page*.xml not listed in pages.xml.rels
    for name in sorted(namelist):
        if name.startswith("visio/pages/") and name.endswith(".xml") and name != PAGES_XML_PART:
            if name not in seen:
                seen.add(name)
                discovered.append(name)

    return discovered


def _scan_xml_for_references(
    xml_bytes: bytes,
    source_label: str,
    name_lookup: dict[str, set[str]],
    uid_lookup: dict[str, set[str]],
    self_master_id: str | None = None,
) -> tuple[dict[str, str], set[str], list[str]]:
    """Scan a single XML part and immediately discard its DOM.

    Returns:
        found_masters: dict[master_id, reason]
        tripped_fuses: set[category]
        warnings: list[str]
    """
    found_masters: dict[str, str] = {}
    tripped_fuses: set[str] = set()
    warnings: list[str] = []

    try:
        root = parse_xml_bytes(xml_bytes)
    except etree.XMLSyntaxError as exc:
        warnings.append(f"解析 {source_label} 失败，跳过该文件扫描：{exc}")
        return found_masters, tripped_fuses, warnings

    def _record(mid: str, reason: str) -> None:
        if mid and mid != self_master_id and mid not in found_masters:
            found_masters[mid] = reason

    for elem in root.iter():
        tag = local_name(elem.tag)

        # 1. Direct <Shape Master="ID"> or any element carrying Master="ID"
        master_attr = elem.get("Master")
        if master_attr:
            _record(master_attr.strip(), f"{source_label} 形状引用")

        # 2. Check all attributes for UniqueID / BaseID references (outside master definitions)
        if uid_lookup:
            for attr_val in elem.attrib.values():
                val_norm = attr_val.strip().lower()
                if val_norm in uid_lookup:
                    for mid in uid_lookup[val_norm]:
                        _record(mid, f"{source_label} UniqueID/BaseID 引用")

        # 3. Scan every <Cell> formula for USE("...") and check 5 pattern cells for numeric fuse
        if tag == "Cell":
            cell_name = elem.get("N") or ""
            formula = elem.get("F") or ""
            val_str = elem.get("V") or ""

            use_names = _extract_use_names(formula)
            if not use_names and val_str and "use(" in val_str.lower():
                use_names = _extract_use_names(val_str)

            matched_any_use = False
            for uname in use_names:
                mids = name_lookup.get(uname.lower())
                if mids:
                    matched_any_use = True
                    for mid in mids:
                        _record(mid, f'{source_label} USE("{uname}") 引用')

            if cell_name in PATTERN_CELL_THRESHOLDS:
                threshold, category = PATTERN_CELL_THRESHOLDS[cell_name]
                num_val = _safe_int(val_str, 0)
                if num_val > threshold and not matched_any_use:
                    if category not in tripped_fuses:
                        tripped_fuses.add(category)
                        warnings.append(
                            f"保守保留：{source_label} 中 {cell_name}={num_val} 无明确公式，已跳过自定义图案清理。"
                        )

    return found_masters, tripped_fuses, warnings


def analyze_master_reachability(
    zf: zipfile.ZipFile,
    records: list[MasterRecord] | None = None,
    shortcut_refs: set[str] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[MasterRecord], GcPlan]:
    """Run L2 conservative reachability analysis across the entire .vsdx package."""
    _check_cancel(cancel_event)

    if records is None or shortcut_refs is None:
        records, shortcut_refs = load_master_records(zf)

    if not records:
        return [], GcPlan(
            reachable_master_ids=frozenset(),
            removable_ordinary_master_ids=frozenset(),
            removable_pattern_master_ids=frozenset(),
            protected_system_master_ids=frozenset(),
            protected_by_fuse_categories=frozenset(),
        )

    record_by_id = {r.master_id: r for r in records if r.master_id}
    name_lookup: dict[str, set[str]] = {}
    uid_lookup: dict[str, set[str]] = {}
    for rec in records:
        for key in (rec.name, rec.name_u):
            if key:
                name_lookup.setdefault(key.lower(), set()).add(rec.master_id)
        for uid in (rec.unique_id, rec.base_id):
            if uid:
                uid_lookup.setdefault(uid.lower(), set()).add(rec.master_id)

    reachable: dict[str, str] = {}
    protected_system: set[str] = set()
    tripped_fuses: set[str] = set()
    warnings: list[str] = []
    queue: deque[str] = deque()

    def _mark_reachable(mid: str, reason: str) -> None:
        if mid in record_by_id and mid not in reachable:
            reachable[mid] = reason
            queue.append(mid)

    # Seed 1: System-protected masters & MasterShortcut targets
    for rec in records:
        if rec.is_system_protected:
            protected_system.add(rec.master_id)
            _mark_reachable(rec.master_id, f"系统保留母版 (MasterType={rec.master_type})")
            continue
        for ref_key in (rec.unique_id, rec.base_id, rec.name, rec.name_u, rec.master_id):
            if ref_key and ref_key.lower() in shortcut_refs:
                _mark_reachable(rec.master_id, "MasterShortcut 引用")
                break

    namelist_map = {normalize_part_path(info.filename): info for info in zf.infolist() if not info.is_dir()}

    # Seed 2: GC Roots = visio/document.xml + all page*.xml
    root_parts: list[tuple[str, str]] = []
    if DOCUMENT_XML_PART in namelist_map:
        root_parts.append((DOCUMENT_XML_PART, "document.xml"))
    for page_part in discover_page_parts(zf):
        if page_part in namelist_map:
            root_parts.append((page_part, page_part.rsplit("/", 1)[-1]))

    for part_path, label in root_parts:
        _check_cancel(cancel_event)
        found, fuses, part_warnings = _scan_xml_for_references(
            zf.read(namelist_map[part_path]),
            source_label=label,
            name_lookup=name_lookup,
            uid_lookup=uid_lookup,
        )
        warnings.extend(part_warnings)
        tripped_fuses.update(fuses)
        for mid, reason in found.items():
            _mark_reachable(mid, reason)

    # Transitive closure BFS across reachable master*.xml files
    while queue:
        _check_cancel(cancel_event)
        current_id = queue.popleft()
        rec = record_by_id[current_id]
        if not rec.part_path or rec.part_path not in namelist_map:
            continue
        found, fuses, part_warnings = _scan_xml_for_references(
            zf.read(namelist_map[rec.part_path]),
            source_label=f"Master {rec.master_id}",
            name_lookup=name_lookup,
            uid_lookup=uid_lookup,
            self_master_id=rec.master_id,
        )
        warnings.extend(part_warnings)
        tripped_fuses.update(fuses)
        for mid, reason in found.items():
            _mark_reachable(mid, reason)

    # Apply conservative fuse: if any pattern numeric fuse tripped, protect all custom pattern masters
    if tripped_fuses:
        for rec in records:
            if rec.is_custom_pattern and rec.master_id not in reachable:
                reachable[rec.master_id] = f"数值熔断保护 ({','.join(sorted(tripped_fuses))})"

    removable_ordinary: set[str] = set()
    removable_pattern: set[str] = set()
    for rec in records:
        if rec.master_id in reachable or rec.is_system_protected:
            continue
        if rec.is_custom_pattern:
            removable_pattern.add(rec.master_id)
        else:
            removable_ordinary.add(rec.master_id)

    plan = GcPlan(
        reachable_master_ids=frozenset(reachable.keys()),
        removable_ordinary_master_ids=frozenset(removable_ordinary),
        removable_pattern_master_ids=frozenset(removable_pattern),
        protected_system_master_ids=frozenset(protected_system),
        protected_by_fuse_categories=frozenset(tripped_fuses),
        reach_reasons=tuple(sorted(reachable.items())),
        warnings=tuple(warnings),
    )
    return records, plan


def apply_master_gc(
    zf: zipfile.ZipFile,
    records: list[MasterRecord],
    plan: GcPlan,
    options: SlimOptions,
    ct_root: etree._Element,
    deletions: set[str],
    replacements: dict[str, bytes],
) -> tuple[int, int]:
    """Apply L2 master & custom pattern deletion to masters.xml, masters.xml.rels, and Content_Types.

    Returns:
        (removed_ordinary_count, removed_pattern_count)
    """
    ids_to_remove: set[str] = set()
    if options.remove_unused_ordinary_masters:
        ids_to_remove.update(plan.removable_ordinary_master_ids)
    if options.remove_unused_pattern_masters:
        ids_to_remove.update(plan.removable_pattern_master_ids)

    if not ids_to_remove:
        return 0, 0

    namelist_map = {normalize_part_path(info.filename): info for info in zf.infolist() if not info.is_dir()}
    if MASTERS_XML_PART not in namelist_map:
        return 0, 0

    removed_records = [r for r in records if r.master_id in ids_to_remove]
    removed_rel_ids = {r.rel_id for r in removed_records if r.rel_id}
    removed_parts: set[str] = set()

    for rec in removed_records:
        if rec.part_path:
            removed_parts.add(rec.part_path)
            deletions.add(rec.part_path)
        if rec.rels_path:
            removed_parts.add(rec.rels_path)
            deletions.add(rec.rels_path)

    # 1. Rewrite visio/masters/masters.xml (always keep valid root <Masters/> even if empty)
    masters_root = parse_xml_bytes(zf.read(namelist_map[MASTERS_XML_PART]))
    for elem in list(masters_root):
        if local_name(elem.tag) == "Master" and (elem.get("ID") or "").strip() in ids_to_remove:
            masters_root.remove(elem)
    replacements[MASTERS_XML_PART] = serialize_xml(masters_root)

    # 2. Rewrite visio/masters/_rels/masters.xml.rels (keep valid root <Relationships/> even if empty)
    if MASTERS_RELS_PART in namelist_map:
        rels_root = parse_xml_bytes(zf.read(namelist_map[MASTERS_RELS_PART]))
        for elem in list(rels_root):
            if local_name(elem.tag) == "Relationship" and (elem.get("Id") or "").strip() in removed_rel_ids:
                rels_root.remove(elem)
        replacements[MASTERS_RELS_PART] = serialize_xml(rels_root)

    # 3. Clean up [Content_Types].xml Overrides for deleted master parts
    remove_content_type_overrides(ct_root, removed_parts)

    removed_ordinary = sum(1 for r in removed_records if not r.is_custom_pattern)
    removed_pattern = sum(1 for r in removed_records if r.is_custom_pattern)
    return removed_ordinary, removed_pattern
