"""Pure file-level diagnostic and lossless optimization engine for .vsdx files."""

from visio_slim.core.inspector import inspect_vsdx
from visio_slim.core.models import (
    CancelledError,
    GcPlan,
    InsightItem,
    InspectionReport,
    MasterInfo,
    MediaInfo,
    PageInfo,
    PolylineHotspot,
    SlimOptions,
    SlimResult,
    StorageBreakdown,
    ValidationResult,
)
from visio_slim.core.pipeline import resolve_default_output_path, slim_vsdx
from visio_slim.core.validator import validate_vsdx

__all__ = [
    "CancelledError",
    "GcPlan",
    "InsightItem",
    "InspectionReport",
    "MasterInfo",
    "MediaInfo",
    "PageInfo",
    "PolylineHotspot",
    "SlimOptions",
    "SlimResult",
    "StorageBreakdown",
    "ValidationResult",
    "inspect_vsdx",
    "resolve_default_output_path",
    "slim_vsdx",
    "validate_vsdx",
]
