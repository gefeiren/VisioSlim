"""Unit tests for pipeline safety red lines: zero source mutation, auto-increment, cancellation."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import pytest
from .conftest import MasterSpec, PageSpec

from visio_slim.core.models import CancelledError, ValidationResult
from visio_slim.core.pipeline import resolve_default_output_path, slim_vsdx


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pipeline_preserves_source_sha256_and_increments_output_name(vsdx_factory) -> None:
    src: Path = vsdx_factory(
        name="diagram.vsdx",
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=[MasterSpec(master_id="1", name="Dead", master_type="2", pattern_flags=4100)],
    )
    before_hash = _sha256(src)

    res1 = slim_vsdx(src)
    assert Path(res1.output_path).name == "diagram_slim.vsdx"
    assert _sha256(src) == before_hash

    res2 = slim_vsdx(src)
    assert Path(res2.output_path).name == "diagram_slim_2.vsdx"
    assert resolve_default_output_path(src).name == "diagram_slim_3.vsdx"
    assert _sha256(src) == before_hash


def test_pipeline_blocks_inplace_overwrite_by_default(vsdx_factory) -> None:
    src: Path = vsdx_factory(pages=[PageSpec(page_id="0", name="Page-1")])
    with pytest.raises(ValueError, match="不能覆盖原文件"):
        slim_vsdx(src, output_path=src)


def test_pipeline_cancellation_cleans_up_temp_files(vsdx_factory) -> None:
    src: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=[MasterSpec(master_id="1", name="Dead", master_type="2", pattern_flags=4100)],
    )
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(CancelledError):
        slim_vsdx(src, cancel_event=cancel)

    tmp_files = list(src.parent.glob("*.tmp"))
    assert not tmp_files
    assert not (src.parent / f"{src.stem}_slim.vsdx").exists()


def test_pipeline_validation_failure_removes_temp_file_and_writes_no_output(vsdx_factory, monkeypatch) -> None:
    src: Path = vsdx_factory(
        pages=[PageSpec(page_id="0", name="Page-1")],
        masters=[MasterSpec(master_id="1", name="Dead", master_type="2", pattern_flags=4100)],
    )
    monkeypatch.setattr(
        "visio_slim.core.pipeline.validate_vsdx",
        lambda *_args, **_kwargs: ValidationResult(passed=False, errors=("mock failure",)),
    )

    with pytest.raises(RuntimeError, match="文件校验未通过"):
        slim_vsdx(src)

    assert not list(src.parent.glob("*.tmp"))
    assert not (src.parent / f"{src.stem}_slim.vsdx").exists()
