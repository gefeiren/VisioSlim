"""Unit tests for L1 streaming inspector (breakdown, large EMF, 200k-vertex POLYLINE)."""

from __future__ import annotations

from pathlib import Path

from .conftest import REL_TYPE_IMAGE, MasterSpec, PageSpec, make_bmp_bytes

from visio_slim.core.inspector import inspect_vsdx
from visio_slim.core.models import SlimOptions


def test_inspector_breakdown_and_large_emf_warning(vsdx_factory) -> None:
    # 11 MB uncompressed EMF (highly compressible zeros, fast in test)
    big_emf = b"\x00" * (11 * 1024 * 1024)
    bmp = make_bmp_bytes(128, 128, solid=True)

    page = PageSpec(
        page_id="0",
        name="页-8",
        shapes_xml=(
            '<Shape ID="10" Type="Foreign"><ForeignData ForeignType="Metafile"><Rel r:id="rId1"/></ForeignData></Shape>'
            '<Shape ID="11" Type="Foreign"><ForeignData ForeignType="Bitmap"><Rel r:id="rId2"/></ForeignData></Shape>'
        ),
        rels=[
            ("rId1", REL_TYPE_IMAGE, "../media/image77.emf"),
            ("rId2", REL_TYPE_IMAGE, "../media/photo.bmp"),
        ],
    )
    masters = [
        MasterSpec(master_id="1", name="ZombiePat1", master_type="2", pattern_flags=4100),
        MasterSpec(master_id="2", name="UnusedBox", master_type="2", pattern_flags=0),
    ]

    path: Path = vsdx_factory(
        pages=[page],
        masters=masters,
        media={"image77.emf": big_emf, "photo.bmp": bmp, "orphan.png": b"\x89PNG\r\n\x1a\n"},
    )

    report = inspect_vsdx(path)
    assert report.disk_bytes > 0
    assert report.uncompressed_bytes > 11 * 1024 * 1024
    assert report.breakdown.media_uncompressed >= 11 * 1024 * 1024
    assert len(report.removable_pattern_masters) == 1
    assert len(report.removable_ordinary_masters) == 1
    assert len(report.large_emfs) == 1
    assert report.large_emfs[0].filename == "image77.emf"
    assert report.large_emfs[0].page_names == ("页-8",)
    assert len(report.convertible_bmps) == 1
    assert len(report.orphaned_media) == 1

    # Verify uncompressed vs disk savings range separation
    opts = SlimOptions()
    assert report.estimated_uncompressed_savings(opts) > 0
    low, high = report.estimated_disk_savings_range(opts)
    assert 0 <= low <= high <= report.disk_bytes

    # Insights should flag large EMF and zombie pattern
    titles = " ".join(i.title for i in report.insights)
    assert "EMF" in titles
    assert "自定义图案" in titles


def test_inspector_handles_200k_vertex_polyline_with_huge_tree(vsdx_factory) -> None:
    # Build a single POLYLINE formula with 200,000 vertices (> 1.6 MB single attribute)
    vertex_count = 200_000
    coords = ",".join(["0,0"] * vertex_count)
    formula = f"POLYLINE(0,0,{coords})"
    shape_xml = (
        '<Shape ID="777" Name="DenseCurve">'
        '<Section N="Geometry" IX="0">'
        '<Row T="PolylineTo" IX="1">'
        f'<Cell N="A" F="{formula}"/>'
        "</Row>"
        "</Section>"
        "</Shape>"
    )

    path: Path = vsdx_factory(pages=[PageSpec(page_id="0", name="页-7", shapes_xml=shape_xml)])
    report = inspect_vsdx(path)

    assert len(report.pages) == 1
    page = report.pages[0]
    assert page.polyline_count == 1
    assert page.polyline_vertices == vertex_count
    assert page.max_shape_vertices == vertex_count
    assert page.top_hotspots[0].shape_id == "777"
    assert page.status_label == "超密折线"
    assert any(i.target_tab == "pages" and i.filter_key == "polyline" for i in report.insights)
