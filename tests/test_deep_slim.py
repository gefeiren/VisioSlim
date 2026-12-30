"""Unit tests for deep slimming mode (image downsampling, TIFF->PNG, POLYLINE simplification, ZIP level 9)."""

from __future__ import annotations

import io
import math
import random
import zipfile
from pathlib import Path

from PIL import Image

from .conftest import REL_TYPE_IMAGE, PageSpec

from visio_slim.core.models import SlimOptions
from visio_slim.core.pipeline import slim_vsdx
from visio_slim.core.validator import validate_vsdx


def _make_noisy_image_bytes(width: int, height: int, fmt: str) -> bytes:
    """Create a deterministic high-entropy image so downsampling reduces size reliably."""
    rng = random.Random(42)
    img = Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))
    buf = io.BytesIO()
    if fmt.upper() == "JPEG":
        img.save(buf, format="JPEG", quality=98)
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def _make_structured_tiff_bytes(width: int, height: int) -> bytes:
    """Create an uncompressed TIFF with structured regions so lossless PNG is much smaller."""
    img = Image.new("RGB", (width, height), (246, 248, 250))
    pixels = img.load()
    for y in range(60, height - 60):
        for x in range(80, width - 80):
            pixels[x, y] = (37, 99, 235) if ((x // 40 + y // 40) % 2 == 0) else (255, 255, 255)
    buf = io.BytesIO()
    img.save(buf, format="TIFF")
    return buf.getvalue()


def test_deep_slim_downsamples_oversized_png_and_converts_tiff(vsdx_factory) -> None:
    big_png = _make_noisy_image_bytes(2200, 1200, "PNG")
    big_tiff = _make_structured_tiff_bytes(800, 600)

    page = PageSpec(
        page_id="0",
        name="Page-1",
        shapes_xml=(
            '<Shape ID="1" Type="Foreign"><ForeignData ForeignType="Bitmap" CompressionType="PNG">'
            '<Rel r:id="rId1"/></ForeignData></Shape>'
            '<Shape ID="2" Type="Foreign"><ForeignData ForeignType="Bitmap">'
            '<Rel r:id="rId2"/></ForeignData></Shape>'
        ),
        rels=[
            ("rId1", REL_TYPE_IMAGE, "../media/plot.png"),
            ("rId2", REL_TYPE_IMAGE, "../media/scan.tif"),
        ],
    )
    path: Path = vsdx_factory(
        pages=[page],
        media={"plot.png": big_png, "scan.tif": big_tiff},
    )

    result = slim_vsdx(path, options=SlimOptions.deep())
    assert result.validation.passed
    assert result.optimized_image_count == 2
    assert result.after_disk_bytes < result.before_disk_bytes
    assert validate_vsdx(result.output_path).passed

    with zipfile.ZipFile(result.output_path, "r") as zf:
        names = set(zf.namelist())
        assert "visio/media/plot.png" in names
        assert "visio/media/scan.tif" not in names
        assert "visio/media/scan.png" in names

        with Image.open(io.BytesIO(zf.read("visio/media/plot.png"))) as resized:
            assert max(resized.size) == 1600


def test_deep_slim_simplifies_dense_polyline_and_keeps_valid_xml(vsdx_factory) -> None:
    # 2,000-point smooth sine wave in [0, 1] relative coordinates
    n = 2000
    pts: list[str] = []
    for i in range(n):
        x = i / (n - 1)
        y = 0.5 + 0.1 * math.sin(2.0 * math.pi * x)
        pts.append(f"{x:.6f},{y:.6f}")
    formula = f"POLYLINE(0,0,{','.join(pts)})"

    shape_xml = (
        '<Shape ID="55" Name="SineCurve">'
        '<Section N="Geometry" IX="0">'
        '<Row T="PolylineTo" IX="1">'
        f'<Cell N="A" F="{formula}"/>'
        "</Row>"
        "</Section>"
        "</Shape>"
    )
    path: Path = vsdx_factory(pages=[PageSpec(page_id="0", name="Page-1", shapes_xml=shape_xml)])

    basic_res = slim_vsdx(path, options=SlimOptions.basic())
    assert basic_res.simplified_polyline_vertices == 0

    deep_out = path.with_name("deep_out.vsdx")
    deep_res = slim_vsdx(path, output_path=deep_out, options=SlimOptions.deep())
    assert deep_res.validation.passed
    assert deep_res.simplified_polyline_vertices > 1500
    assert deep_res.after_uncompressed_bytes < basic_res.after_uncompressed_bytes
    assert validate_vsdx(deep_res.output_path).passed
