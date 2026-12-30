"""Unified OPC / ZIP path normalization, XML parsing, .rels and Content_Types helpers."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from urllib.parse import unquote

from lxml import etree

VISIO_NS = "http://schemas.microsoft.com/office/visio/2012/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

R_ID_ATTR = f"{{{DOC_REL_NS}}}id"
CONTENT_TYPES_PART = "[Content_Types].xml"
ROOT_RELS_PART = "_rels/.rels"


def make_xml_parser() -> etree.XMLParser:
    """Create a hardened lxml parser that supports huge Visio XML trees."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        huge_tree=True,
        remove_blank_text=False,
    )


def parse_xml_bytes(data: bytes) -> etree._Element:
    """Parse XML bytes safely with huge_tree enabled."""
    return etree.fromstring(data, parser=make_xml_parser())


def serialize_xml(root: etree._Element) -> bytes:
    """Serialize an lxml element back to UTF-8 bytes with an XML declaration."""
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


def local_name(tag: object) -> str:
    """Return the local tag name without XML namespace braces."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def normalize_part_path(path: str) -> str:
    """Normalize an OPC part path to a POSIX relative path without leading slash."""
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("/"):
        cleaned = cleaned[1:]
    norm = posixpath.normpath(cleaned)
    if norm == ".":
        return ""
    if norm == ".." or norm.startswith("../"):
        raise ValueError(f"Illegal OPC path escaping package root: {path!r}")
    return norm


def rels_path_for_part(part_path: str) -> str:
    """Return the companion .rels path for a given OPC part path."""
    norm = normalize_part_path(part_path)
    if not norm:
        return ROOT_RELS_PART
    directory, filename = posixpath.split(norm)
    if directory:
        return f"{directory}/_rels/{filename}.rels"
    return f"_rels/{filename}.rels"


def owner_part_for_rels(rels_path: str) -> str | None:
    """Return the host OPC part path for a .rels file ('' for root _rels/.rels)."""
    norm = normalize_part_path(rels_path)
    if norm == ROOT_RELS_PART:
        return ""
    if not norm.endswith(".rels"):
        return None
    directory, filename = posixpath.split(norm)
    parent_dir, rels_dir = posixpath.split(directory)
    if rels_dir != "_rels":
        return None
    host_name = filename[:-5]  # strip ".rels"
    if not host_name:
        return None
    return posixpath.join(parent_dir, host_name) if parent_dir else host_name


def resolve_target_path(rels_path: str, target: str) -> str:
    """Resolve a Relationship/@Target relative to the owner part of rels_path."""
    raw = unquote(target.replace("\\", "/").strip())
    if raw.startswith("/"):
        return normalize_part_path(raw)
    owner = owner_part_for_rels(rels_path)
    if owner is None:
        raise ValueError(f"Not a valid .rels path: {rels_path!r}")
    base_dir = posixpath.dirname(owner)
    joined = posixpath.join(base_dir, raw) if base_dir else raw
    return normalize_part_path(joined)


def make_relative_target(rels_path: str, target_part: str) -> str:
    """Compute a relative POSIX target path from rels_path's owner directory to target_part."""
    owner = owner_part_for_rels(rels_path)
    if owner is None:
        raise ValueError(f"Not a valid .rels path: {rels_path!r}")
    base_dir = posixpath.dirname(owner)
    norm_target = normalize_part_path(target_part)
    if not base_dir:
        return norm_target
    return posixpath.relpath(norm_target, start=base_dir)


@dataclass(frozen=True)
class Relationship:
    """Parsed OPC relationship entry."""

    rel_id: str
    rel_type: str
    target: str
    target_mode: str = ""

    @property
    def is_external(self) -> bool:
        return self.target_mode.lower() == "external"


def parse_rels_bytes(data: bytes) -> list[Relationship]:
    """Parse an OPC .rels XML document into Relationship records."""
    root = parse_xml_bytes(data)
    rels: list[Relationship] = []
    for elem in root:
        if local_name(elem.tag) != "Relationship":
            continue
        rels.append(
            Relationship(
                rel_id=elem.get("Id", ""),
                rel_type=elem.get("Type", ""),
                target=elem.get("Target", ""),
                target_mode=elem.get("TargetMode", ""),
            )
        )
    return rels


def ensure_content_type_default(ct_root: etree._Element, extension: str, content_type: str) -> bool:
    """Ensure [Content_Types].xml declares a <Default> for extension. Returns True if modified."""
    ext_lower = extension.lstrip(".").lower()
    for child in ct_root:
        if local_name(child.tag) == "Default" and (child.get("Extension") or "").lower() == ext_lower:
            return False
    elem = etree.Element(f"{{{CT_NS}}}Default")
    elem.set("Extension", ext_lower)
    elem.set("ContentType", content_type)
    # Insert before the first Override to keep standard OPC ordering
    insert_idx = 0
    for idx, child in enumerate(ct_root):
        if local_name(child.tag) == "Default":
            insert_idx = idx + 1
    ct_root.insert(insert_idx, elem)
    return True


def remove_content_type_overrides(ct_root: etree._Element, removed_parts: set[str]) -> int:
    """Remove <Override> entries whose normalized PartName is in removed_parts."""
    norm_removed = {normalize_part_path(p).lower() for p in removed_parts}
    removed_count = 0
    for child in list(ct_root):
        if local_name(child.tag) != "Override":
            continue
        part_name = child.get("PartName") or ""
        try:
            norm = normalize_part_path(part_name).lower()
        except ValueError:
            continue
        if norm in norm_removed:
            ct_root.remove(child)
            removed_count += 1
    return removed_count


def rename_content_type_override(
    ct_root: etree._Element,
    old_part: str,
    new_part: str,
    new_content_type: str,
) -> bool:
    """Rename an <Override> entry if present, updating PartName and ContentType."""
    old_norm = normalize_part_path(old_part).lower()
    new_norm = "/" + normalize_part_path(new_part)
    changed = False
    for child in ct_root:
        if local_name(child.tag) != "Override":
            continue
        part_name = child.get("PartName") or ""
        try:
            norm = normalize_part_path(part_name).lower()
        except ValueError:
            continue
        if norm == old_norm:
            child.set("PartName", new_norm)
            child.set("ContentType", new_content_type)
            changed = True
    return changed


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    sign = "-" if num_bytes < 0 else ""
    value = float(abs(num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{sign}{int(value)} B"
            return f"{sign}{value:.2f} {unit}" if value < 100 else f"{sign}{value:.1f} {unit}"
        value /= 1024.0
    return f"{sign}{value:.1f} GB"
