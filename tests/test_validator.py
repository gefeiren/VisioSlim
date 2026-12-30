"""Unit tests for the 8-invariant OPC / Visio XML validator."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .conftest import REL_TYPE_IMAGE, MasterSpec, PageSpec

from visio_slim.core.opc import REL_NS
from visio_slim.core.validator import validate_vsdx


def _rewrite_zip(src: Path, dst: Path, mutate_fn) -> Path:
    with zipfile.ZipFile(src, "r") as zin:
        entries = [(info.filename, zin.read(info)) for info in zin.infolist() if not info.is_dir()]
    mutated = mutate_fn(entries)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in mutated:
            zout.writestr(name, data)
    return dst


def test_validator_passes_clean_package(vsdx_factory) -> None:
    path: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=[MasterSpec(master_id="1", name="Box", master_type="2")],
    )
    res = validate_vsdx(path)
    assert res.passed
    assert not res.errors


def test_validator_catches_orphan_companion_rels(vsdx_factory, tmp_path: Path) -> None:
    src: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=[
            MasterSpec(
                master_id="1",
                name="Box",
                rels=[("rId1", REL_TYPE_IMAGE, "../media/a.png")],
            )
        ],
        media={"a.png": b"\x89PNG\r\n\x1a\n"},
    )
    # Remove master1.xml while leaving its companion _rels/master1.xml.rels behind
    bad = _rewrite_zip(
        src,
        tmp_path / "orphan_rels.vsdx",
        lambda entries: [(n, d) for n, d in entries if n != "visio/masters/master1.xml"],
    )
    res = validate_vsdx(bad)
    assert not res.passed
    assert any("孤立伴生关系文件" in e for e in res.errors)


def test_validator_catches_duplicate_zip_entries_and_duplicate_rids(vsdx_factory, tmp_path: Path) -> None:
    src: Path = vsdx_factory(pages=[PageSpec(page_id="0", name="Page-1")])

    def _break(entries: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
        out = list(entries)
        out.append(("visio/pages/page1.xml", out[0][1]))  # duplicate ZIP entry
        dup_rels = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<Relationships xmlns="{REL_NS}">'
            '<Relationship Id="rId1" Type="t" Target="page1.xml"/>'
            '<Relationship Id="rId1" Type="t" Target="page1.xml"/>'
            "</Relationships>"
        ).encode("utf-8")
        out = [(n, dup_rels if n == "visio/pages/_rels/pages.xml.rels" else d) for n, d in out]
        return out

    bad = _rewrite_zip(src, tmp_path / "dup.vsdx", _break)
    res = validate_vsdx(bad)
    assert not res.passed
    assert any("重复 ZIP 条目" in e for e in res.errors)
    assert any("重复 Id" in e for e in res.errors)


def test_validator_catches_png_foreigndata_missing_compression_type(vsdx_factory) -> None:
    page = PageSpec(
        page_id="0",
        name="Page-1",
        shapes_xml=(
            '<Shape ID="1" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap"><Rel r:id="rId1"/></ForeignData></Shape>'
        ),
        rels=[("rId1", REL_TYPE_IMAGE, "../media/pic.png")],
    )
    path: Path = vsdx_factory(pages=[page], media={"pic.png": b"\x89PNG\r\n\x1a\n"})
    res = validate_vsdx(path)
    assert not res.passed
    assert any("ForeignData 协议不一致" in e for e in res.errors)
