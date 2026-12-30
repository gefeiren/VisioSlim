"""Unit tests for L2 conservative reachability GC and MasterType / fuse rules."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .conftest import REL_TYPE_IMAGE, MasterSpec, PageSpec

from visio_slim.core.models import SlimOptions
from visio_slim.core.pipeline import slim_vsdx
from visio_slim.core.reference_graph import analyze_master_reachability
from visio_slim.core.validator import validate_vsdx


def test_l2_reclaims_master_type_2_patterns_and_protects_system_masters(vsdx_factory) -> None:
    masters = [
        # Zero-ref custom pattern with MasterType="2" -> MUST be reclaimed
        MasterSpec(
            master_id="10",
            name="ZombiePat",
            name_u="ZombiePatU",
            master_type="2",
            pattern_flags=4100,
            rels=[("rId1", REL_TYPE_IMAGE, "../media/master_only.png")],
        ),
        # Zero-ref ordinary shape with MasterType="2" -> MUST be reclaimed
        MasterSpec(master_id="11", name="UnusedRect", master_type="2", pattern_flags=0),
        # System master MasterType="541" (Dynamic connector) -> MUST be protected even with 0 refs
        MasterSpec(master_id="12", name="Dynamic connector", master_type="541", pattern_flags=0),
        # System master MasterType="3" -> MUST be protected
        MasterSpec(master_id="13", name="ThemeMaster", master_type="3", pattern_flags=0),
    ]
    path: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=masters,
        media={"master_only.png": b"\x89PNG\r\n\x1a\n"},
    )

    result = slim_vsdx(path)
    assert result.validation.passed
    assert result.removed_pattern_masters == 1
    assert result.removed_ordinary_masters == 1
    assert result.after_masters_count == 2
    # Media referenced exclusively by deleted master1.xml should now be cleaned as orphaned
    assert result.removed_orphaned_media == 1

    with zipfile.ZipFile(result.output_path, "r") as zf:
        names = set(zf.namelist())
        assert "visio/masters/master1.xml" not in names
        assert "visio/masters/_rels/master1.xml.rels" not in names
        assert "visio/masters/master2.xml" not in names
        assert "visio/masters/master3.xml" in names  # MasterType=541 kept
        assert "visio/masters/master4.xml" in names  # MasterType=3 kept
        assert "visio/media/master_only.png" not in names


def test_l2_preserves_nameu_nested_formula_stylesheet_and_transitive_closure(vsdx_factory) -> None:
    masters = [
        # Referenced via USE("PatUniversal") matching NameU (Name is localized)
        MasterSpec(master_id="1", name="本地化图案名", name_u="PatUniversal", master_type="2", pattern_flags=4100),
        # Referenced inside conditional IF(..., USE("CondPat"), 1)
        MasterSpec(master_id="2", name="CondPat", master_type="2", pattern_flags=4100),
        # Referenced from document.xml <StyleSheet>
        MasterSpec(master_id="3", name="StylePat", master_type="2", pattern_flags=4100),
        # Master A directly used on page; internally references Master B (transitive closure)
        MasterSpec(
            master_id="4",
            name="MasterA",
            master_type="2",
            shapes_xml='<Shape ID="1" Master="5"/>',
        ),
        MasterSpec(master_id="5", name="MasterB", master_type="1"),
        # Truly unused pattern -> should be removed
        MasterSpec(master_id="6", name="DeadPat", master_type="2", pattern_flags=4100),
    ]

    page_shapes = (
        '<Shape ID="1" Master="4">'
        '<Cell N="FillPattern" V="254" F="USE(&quot;PatUniversal&quot;)"/>'
        '<Cell N="LinePattern" V="255" F="IF(1=1, USE(&quot;CondPat&quot;), 1)"/>'
        "</Shape>"
    )
    styles_xml = (
        '<StyleSheets><StyleSheet ID="1" Name="CustomStyle">'
        '<Cell N="ShdwPattern" V="254" F="USE(&quot;StylePat&quot;)"/>'
        "</StyleSheet></StyleSheets>"
    )

    path: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1", shapes_xml=page_shapes)],
        masters=masters,
        document_styles_xml=styles_xml,
    )

    with zipfile.ZipFile(path, "r") as zf:
        _, plan = analyze_master_reachability(zf)

    assert {"1", "2", "3", "4", "5"}.issubset(plan.reachable_master_ids)
    assert plan.removable_pattern_master_ids == frozenset({"6"})
    assert plan.removable_ordinary_master_ids == frozenset()


def test_l2_numeric_pattern_fuse_protects_custom_patterns_without_use_formula(vsdx_factory) -> None:
    masters = [
        MasterSpec(master_id="1", name="UnresolvedPat", master_type="2", pattern_flags=4100),
        MasterSpec(master_id="2", name="UnusedOrdinary", master_type="2", pattern_flags=0),
    ]
    # FillPattern V="254" with NO USE(...) formula must trip the conservative fuse
    page_shapes = '<Shape ID="1"><Cell N="FillPattern" V="254" F="Inh"/></Shape>'

    path: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1", shapes_xml=page_shapes)],
        masters=masters,
    )

    with zipfile.ZipFile(path, "r") as zf:
        _, plan = analyze_master_reachability(zf)

    assert "fill" in plan.protected_by_fuse_categories
    assert "1" not in plan.removable_pattern_master_ids
    assert "1" in plan.reachable_master_ids
    assert "2" in plan.removable_ordinary_master_ids
    assert any("保守保留" in w for w in plan.warnings)


def test_l2_emptying_all_masters_keeps_valid_empty_masters_root(vsdx_factory) -> None:
    masters = [
        MasterSpec(master_id="1", name="Dead1", master_type="2", pattern_flags=4100),
        MasterSpec(master_id="2", name="Dead2", master_type="1", pattern_flags=0),
    ]
    path: Path = vsdx_factory(pages=[PageSpec(page_id="0", name="Page-1")], masters=masters)

    result = slim_vsdx(path, options=SlimOptions())
    assert result.validation.passed
    assert result.after_masters_count == 0
    assert validate_vsdx(result.output_path).passed

    with zipfile.ZipFile(result.output_path, "r") as zf:
        names = set(zf.namelist())
        assert "visio/masters/masters.xml" in names
        assert "visio/masters/_rels/masters.xml.rels" in names
        assert "visio/masters/master1.xml" not in names
        assert "visio/masters/master2.xml" not in names
