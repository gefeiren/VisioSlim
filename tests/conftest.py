"""Shared fixtures and synthetic minimal .vsdx builders for VisioSlim tests."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from PIL import Image

from visio_slim.core.opc import CT_NS, DOC_REL_NS, REL_NS, VISIO_NS

REL_TYPE_DOCUMENT = "http://schemas.microsoft.com/visio/2010/relationships/document"
REL_TYPE_PAGES = "http://schemas.microsoft.com/visio/2010/relationships/pages"
REL_TYPE_PAGE = "http://schemas.microsoft.com/visio/2010/relationships/page"
REL_TYPE_MASTERS = "http://schemas.microsoft.com/visio/2010/relationships/masters"
REL_TYPE_MASTER = "http://schemas.microsoft.com/visio/2010/relationships/master"
REL_TYPE_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


@dataclass
class MasterSpec:
    master_id: str
    name: str
    name_u: str = ""
    master_type: str = "2"
    pattern_flags: int = 0
    unique_id: str = ""
    base_id: str = ""
    shapes_xml: str = ""
    rels: list[tuple[str, str, str]] = field(default_factory=list)  # (rId, type, target)


@dataclass
class PageSpec:
    page_id: str
    name: str
    shapes_xml: str = ""
    is_background: bool = False
    rels: list[tuple[str, str, str]] = field(default_factory=list)


def make_bmp_bytes(width: int = 128, height: int = 128, solid: bool = True) -> bytes:
    """Create a real uncompressed BMP image (compressible when solid=True)."""
    img = Image.new("RGB", (width, height), (37, 99, 235))
    if not solid:
        # High-entropy tiny noise pattern
        px = img.load()
        for y in range(height):
            for x in range(width):
                px[x, y] = ((x * 73 + y * 31) % 256, (x * 19 + y * 97) % 256, (x * 53 + y * 11) % 256)
    buf = io.BytesIO()
    img.save(buf, format="BMP")
    return buf.getvalue()


def build_vsdx(
    target_path: Path,
    *,
    pages: list[PageSpec] | None = None,
    masters: list[MasterSpec] | None = None,
    media: dict[str, bytes] | None = None,
    document_styles_xml: str = "",
    document_sheet_xml: str = "",
    extra_files: dict[str, bytes] | None = None,
) -> Path:
    """Construct a minimal, OPC-compliant .vsdx archive for testing."""
    pages = pages or [PageSpec(page_id="0", name="Page-1")]
    masters = masters or []
    media = media or {}
    extra_files = extra_files or {}

    files: dict[str, bytes] = {}
    overrides: list[tuple[str, str]] = [
        ("/visio/document.xml", "application/vnd.ms-visio.drawing.main+xml"),
        ("/visio/pages/pages.xml", "application/vnd.ms-visio.pages+xml"),
    ]

    # _rels/.rels
    files["_rels/.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{REL_NS}">'
        f'<Relationship Id="rId1" Type="{REL_TYPE_DOCUMENT}" Target="visio/document.xml"/>'
        f"</Relationships>"
    ).encode("utf-8")

    # visio/document.xml & rels
    doc_rels = [f'<Relationship Id="rId1" Type="{REL_TYPE_PAGES}" Target="pages/pages.xml"/>']
    if masters:
        doc_rels.append(f'<Relationship Id="rId2" Type="{REL_TYPE_MASTERS}" Target="masters/masters.xml"/>')
        overrides.append(("/visio/masters/masters.xml", "application/vnd.ms-visio.masters+xml"))

    files["visio/document.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<VisioDocument xmlns="{VISIO_NS}" xmlns:r="{DOC_REL_NS}">'
        f"{document_styles_xml}"
        f"{document_sheet_xml}"
        f"</VisioDocument>"
    ).encode("utf-8")
    files["visio/_rels/document.xml.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{REL_NS}">{"".join(doc_rels)}</Relationships>'
    ).encode("utf-8")

    # Pages
    pages_xml_entries: list[str] = []
    pages_rels_entries: list[str] = []
    for idx, page in enumerate(pages, start=1):
        rid = f"rId{idx}"
        part_name = f"page{idx}.xml"
        bg_attr = ' Background="1"' if page.is_background else ""
        pages_xml_entries.append(
            f'<Page ID="{page.page_id}" Name="{page.name}" NameU="{page.name}"{bg_attr}>'
            f'<Rel r:id="{rid}"/></Page>'
        )
        pages_rels_entries.append(f'<Relationship Id="{rid}" Type="{REL_TYPE_PAGE}" Target="{part_name}"/>')
        overrides.append((f"/visio/pages/{part_name}", "application/vnd.ms-visio.page+xml"))

        files[f"visio/pages/{part_name}"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<PageContents xmlns="{VISIO_NS}" xmlns:r="{DOC_REL_NS}">'
            f"<Shapes>{page.shapes_xml}</Shapes>"
            f"</PageContents>"
        ).encode("utf-8")

        if page.rels:
            rel_tags = "".join(
                f'<Relationship Id="{r_id}" Type="{r_type}" Target="{r_tgt}"/>'
                for r_id, r_type, r_tgt in page.rels
            )
            files[f"visio/pages/_rels/{part_name}.rels"] = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{REL_NS}">{rel_tags}</Relationships>'
            ).encode("utf-8")

    files["visio/pages/pages.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Pages xmlns="{VISIO_NS}" xmlns:r="{DOC_REL_NS}">{"".join(pages_xml_entries)}</Pages>'
    ).encode("utf-8")
    files["visio/pages/_rels/pages.xml.rels"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{REL_NS}">{"".join(pages_rels_entries)}</Relationships>'
    ).encode("utf-8")

    # Masters
    if masters:
        m_entries: list[str] = []
        m_rels: list[str] = []
        for idx, master in enumerate(masters, start=1):
            rid = f"rId{idx}"
            part_name = f"master{idx}.xml"
            name_u = master.name_u or master.name
            uid_attr = f' UniqueID="{master.unique_id}"' if master.unique_id else ""
            bid_attr = f' BaseID="{master.base_id}"' if master.base_id else ""
            mtype_attr = f' MasterType="{master.master_type}"' if master.master_type != "" else ""
            m_entries.append(
                f'<Master ID="{master.master_id}" Name="{master.name}" NameU="{name_u}"'
                f'{mtype_attr} PatternFlags="{master.pattern_flags}"{uid_attr}{bid_attr}>'
                f'<Rel r:id="{rid}"/></Master>'
            )
            m_rels.append(f'<Relationship Id="{rid}" Type="{REL_TYPE_MASTER}" Target="{part_name}"/>')
            overrides.append((f"/visio/masters/{part_name}", "application/vnd.ms-visio.master+xml"))

            files[f"visio/masters/{part_name}"] = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<MasterContents xmlns="{VISIO_NS}" xmlns:r="{DOC_REL_NS}">'
                f"<Shapes>{master.shapes_xml}</Shapes>"
                f"</MasterContents>"
            ).encode("utf-8")

            if master.rels:
                rel_tags = "".join(
                    f'<Relationship Id="{r_id}" Type="{r_type}" Target="{r_tgt}"/>'
                    for r_id, r_type, r_tgt in master.rels
                )
                files[f"visio/masters/_rels/{part_name}.rels"] = (
                    f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<Relationships xmlns="{REL_NS}">{rel_tags}</Relationships>'
                ).encode("utf-8")

        files["visio/masters/masters.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Masters xmlns="{VISIO_NS}" xmlns:r="{DOC_REL_NS}">{"".join(m_entries)}</Masters>'
        ).encode("utf-8")
        files["visio/masters/_rels/masters.xml.rels"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL_NS}">{"".join(m_rels)}</Relationships>'
        ).encode("utf-8")

    # Media
    defaults = {
        "rels": "application/vnd.openxmlformats-package.relationships+xml",
        "xml": "application/xml",
    }
    ext_mime = {
        "bmp": "image/bmp",
        "png": "image/png",
        "emf": "image/x-emf",
        "wmf": "image/x-wmf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
    }
    for media_name, payload in media.items():
        part = media_name if media_name.startswith("visio/media/") else f"visio/media/{media_name}"
        files[part] = payload
        ext = part.rsplit(".", 1)[-1].lower()
        defaults[ext] = ext_mime.get(ext, "application/octet-stream")

    files.update(extra_files)

    # [Content_Types].xml
    default_tags = "".join(
        f'<Default Extension="{ext}" ContentType="{ctype}"/>' for ext, ctype in sorted(defaults.items())
    )
    override_tags = "".join(
        f'<Override PartName="{pname}" ContentType="{ctype}"/>' for pname, ctype in overrides
    )
    files["[Content_Types].xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT_NS}">{default_tags}{override_tags}</Types>'
    ).encode("utf-8")

    with zipfile.ZipFile(target_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for part_name, payload in files.items():
            zf.writestr(part_name, payload)

    return target_path


@pytest.fixture
def vsdx_factory(tmp_path: Path):
    """Fixture returning a helper that builds synthetic .vsdx files inside tmp_path."""
    counter = {"n": 0}

    def _create(name: str | None = None, **kwargs) -> Path:
        counter["n"] += 1
        fname = name or f"sample_{counter['n']}.vsdx"
        return build_vsdx(tmp_path / fname, **kwargs)

    return _create
