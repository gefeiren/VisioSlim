"""Unit tests for L3 orphaned media removal and lossless BMP -> PNG synchronization."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .conftest import REL_TYPE_IMAGE, MasterSpec, PageSpec, make_bmp_bytes
from PIL import Image

from visio_slim.core.opc import parse_xml_bytes
from visio_slim.core.pipeline import slim_vsdx
from visio_slim.core.validator import validate_vsdx


def test_l3_shared_bmp_converts_losslessly_and_syncs_all_owners(vsdx_factory) -> None:
    bmp_bytes = make_bmp_bytes(160, 120, solid=True)
    orig_img = Image.open(io.BytesIO(bmp_bytes))
    orig_pixels = (orig_img.mode, orig_img.size, orig_img.tobytes())

    page1 = PageSpec(
        page_id="0",
        name="Page-1",
        shapes_xml=(
            '<Shape ID="1" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap" CompressionLevel="0.9">'
            '<Rel r:id="rId1"/>'
            "</ForeignData></Shape>"
        ),
        rels=[("rId1", REL_TYPE_IMAGE, "../media/shared.bmp")],
    )
    page2 = PageSpec(
        page_id="1",
        name="Page-2",
        shapes_xml=(
            '<Shape ID="2" Master="1"/>'
            '<Shape ID="3" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap"><Rel r:id="rId9"/></ForeignData></Shape>'
        ),
        rels=[("rId9", REL_TYPE_IMAGE, "../media/shared.bmp")],
    )
    master = MasterSpec(
        master_id="1",
        name="ImgMaster",
        master_type="2",
        shapes_xml=(
            '<Shape ID="5" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap"><Rel r:id="rId1"/></ForeignData></Shape>'
        ),
        rels=[("rId1", REL_TYPE_IMAGE, "../media/shared.bmp")],
    )

    path: Path = vsdx_factory(
        pages=[page1, page2],
        masters=[master],
        media={"shared.bmp": bmp_bytes},
    )

    result = slim_vsdx(path)
    assert result.validation.passed
    assert result.converted_bmp_count == 1
    assert validate_vsdx(result.output_path).passed

    with zipfile.ZipFile(result.output_path, "r") as zf:
        names = set(zf.namelist())
        assert "visio/media/shared.bmp" not in names
        assert "visio/media/shared.png" in names

        # Pixel-for-pixel lossless verification
        converted_img = Image.open(io.BytesIO(zf.read("visio/media/shared.png")))
        assert converted_img.format == "PNG"
        assert (converted_img.mode, converted_img.size, converted_img.tobytes()) == orig_pixels

        # Verify ALL three owners updated CompressionType="PNG" and dropped CompressionLevel
        for owner_xml in ("visio/pages/page1.xml", "visio/pages/page2.xml", "visio/masters/master1.xml"):
            root = parse_xml_bytes(zf.read(owner_xml))
            fds = [e for e in root.iter() if e.tag.endswith("ForeignData")]
            assert len(fds) == 1
            assert fds[0].get("CompressionType") == "PNG"
            assert "CompressionLevel" not in fds[0].attrib

        # Verify [Content_Types].xml declares png
        ct_text = zf.read("[Content_Types].xml").decode("utf-8")
        assert 'Extension="png"' in ct_text


def test_l3_skips_ole_object_and_incompressible_tiny_bmp(vsdx_factory) -> None:
    ole_bmp = make_bmp_bytes(128, 128, solid=True)
    # 2x2 high-entropy BMP where PNG header overhead makes PNG larger than BMP
    tiny_bmp = make_bmp_bytes(2, 2, solid=False)

    page = PageSpec(
        page_id="0",
        name="Page-1",
        shapes_xml=(
            '<Shape ID="1" Type="Foreign">'
            '<ForeignData ForeignType="Object"><Rel r:id="rId1"/></ForeignData></Shape>'
            '<Shape ID="2" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap"><Rel r:id="rId2"/></ForeignData></Shape>'
            '<Shape ID="3" Type="Foreign">'
            '<ForeignData ForeignType="Bitmap">Qk1GAAAAAAAAADYAAAAoAAAA</ForeignData></Shape>'
        ),
        rels=[
            ("rId1", REL_TYPE_IMAGE, "../media/ole_preview.bmp"),
            ("rId2", REL_TYPE_IMAGE, "../media/tiny.bmp"),
        ],
    )

    path: Path = vsdx_factory(pages=[page], media={"ole_preview.bmp": ole_bmp, "tiny.bmp": tiny_bmp})
    result = slim_vsdx(path)

    assert result.validation.passed
    assert result.converted_bmp_count == 0
    assert any("ole_preview.bmp" in s for s in result.skipped_items)
    assert any("tiny.bmp" in s for s in result.skipped_items)

    with zipfile.ZipFile(result.output_path, "r") as zf:
        names = set(zf.namelist())
        assert "visio/media/ole_preview.bmp" in names
        assert "visio/media/tiny.bmp" in names
