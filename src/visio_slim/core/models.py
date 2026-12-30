"""Immutable data models for VisioSlim core diagnostics and optimization."""

from __future__ import annotations

from dataclasses import dataclass, field


class CancelledError(Exception):
    """Raised when an inspection or optimization job is cooperatively cancelled."""


@dataclass(frozen=True)
class MasterInfo:
    """Diagnostic metadata for a single Visio master or custom pattern master."""

    master_id: str
    name: str
    name_u: str
    master_type: str
    pattern_flags: int
    hidden: bool
    unique_id: str
    base_id: str
    part_path: str
    rels_path: str | None
    uncompressed_bytes: int
    compressed_bytes: int
    is_custom_pattern: bool
    is_system_protected: bool
    reachable: bool
    reach_reason: str
    removable: bool

    @property
    def display_name(self) -> str:
        return self.name or self.name_u or f"Master {self.master_id}"

    @property
    def category_label(self) -> str:
        if self.is_system_protected:
            return "系统母版"
        if self.is_custom_pattern:
            return "自定义图案"
        return "普通母版"

    @property
    def status_label(self) -> str:
        if self.is_system_protected:
            return "系统保留"
        if self.removable:
            return "可清理"
        if self.reachable:
            return "使用中"
        return "保留"


@dataclass(frozen=True)
class MediaInfo:
    """Diagnostic metadata for an embedded media asset under visio/media/."""

    part_path: str
    filename: str
    extension: str
    uncompressed_bytes: int
    compressed_bytes: int
    referenced_by: tuple[str, ...]
    page_names: tuple[str, ...]
    is_orphaned: bool
    is_bmp: bool
    bmp_convertible: bool
    bmp_skip_reason: str
    is_large_emf: bool
    foreign_types: tuple[str, ...]

    @property
    def status_label(self) -> str:
        if self.is_orphaned:
            return "孤立"
        if self.is_bmp and self.bmp_convertible:
            return "可转 PNG"
        if self.is_bmp and not self.bmp_convertible:
            return "BMP (跳过)"
        if self.is_large_emf:
            return "巨型 EMF"
        return "正常"


@dataclass(frozen=True)
class PolylineHotspot:
    """A high-vertex-count POLYLINE shape discovered on a page."""

    page_name: str
    page_part: str
    shape_id: str
    shape_name: str
    vertex_count: int
    formula_count: int


@dataclass(frozen=True)
class PageInfo:
    """Diagnostic metadata for a Visio page."""

    page_id: str
    name: str
    name_u: str
    part_path: str
    is_background: bool
    uncompressed_bytes: int
    compressed_bytes: int
    shape_count: int
    geometry_count: int
    row_count: int
    polyline_count: int
    polyline_vertices: int
    max_shape_vertices: int
    media_count: int
    media_uncompressed_bytes: int
    top_hotspots: tuple[PolylineHotspot, ...] = ()

    @property
    def display_name(self) -> str:
        base = self.name or self.name_u or f"Page {self.page_id}"
        return f"{base} (背景页)" if self.is_background else base

    @property
    def status_label(self) -> str:
        if self.polyline_vertices >= 20_000:
            return "超密折线"
        if self.media_uncompressed_bytes >= 20 * 1024 * 1024:
            return "含大图"
        return "正常"


@dataclass(frozen=True)
class InsightItem:
    """Prioritized root-cause insight surfaced on the overview dashboard."""

    severity: str  # "critical" | "warning" | "info"
    category: str  # "masters" | "media" | "pages"
    title: str
    detail: str
    target_tab: str  # "masters" | "media" | "pages"
    filter_key: str = ""
    impact_uncompressed_bytes: int = 0


@dataclass(frozen=True)
class StorageBreakdown:
    """Package size breakdown by logical OPC area."""

    media_uncompressed: int = 0
    media_compressed: int = 0
    masters_uncompressed: int = 0
    masters_compressed: int = 0
    pages_uncompressed: int = 0
    pages_compressed: int = 0
    other_uncompressed: int = 0
    other_compressed: int = 0

    @property
    def total_uncompressed(self) -> int:
        return (
            self.media_uncompressed
            + self.masters_uncompressed
            + self.pages_uncompressed
            + self.other_uncompressed
        )

    @property
    def total_compressed(self) -> int:
        return (
            self.media_compressed
            + self.masters_compressed
            + self.pages_compressed
            + self.other_compressed
        )


@dataclass(frozen=True)
class SlimOptions:
    """User-configurable basic (lossless) and deep optimization switches."""

    # Basic (lossless) options
    remove_unused_ordinary_masters: bool = True
    remove_unused_pattern_masters: bool = True
    remove_orphaned_media: bool = True
    convert_bmp_to_png: bool = True

    # Deep slimming options (opt-in)
    optimize_png_lossless: bool = False
    downsample_images: bool = False
    max_image_dimension: int = 1600
    jpeg_quality: int = 82
    simplify_polylines: bool = False
    polyline_tolerance: float = 0.002
    recompress_zip_max: bool = False

    @classmethod
    def basic(cls) -> "SlimOptions":
        """Lossless preset: removes unused masters/patterns/media and converts BMP to PNG."""
        return cls()

    @classmethod
    def deep(cls) -> "SlimOptions":
        """Deep preset: basic cleanup + image downsampling/recompression + polyline simplification + max ZIP."""
        return cls(
            remove_unused_ordinary_masters=True,
            remove_unused_pattern_masters=True,
            remove_orphaned_media=True,
            convert_bmp_to_png=True,
            optimize_png_lossless=True,
            downsample_images=True,
            max_image_dimension=1600,
            jpeg_quality=82,
            simplify_polylines=True,
            polyline_tolerance=0.002,
            recompress_zip_max=True,
        )

    def any_enabled(self) -> bool:
        return (
            self.remove_unused_ordinary_masters
            or self.remove_unused_pattern_masters
            or self.remove_orphaned_media
            or self.convert_bmp_to_png
            or self.optimize_png_lossless
            or self.downsample_images
            or self.simplify_polylines
            or self.recompress_zip_max
        )


@dataclass(frozen=True)
class GcPlan:
    """Result of L2 conservative reachability analysis."""

    reachable_master_ids: frozenset[str]
    removable_ordinary_master_ids: frozenset[str]
    removable_pattern_master_ids: frozenset[str]
    protected_system_master_ids: frozenset[str]
    protected_by_fuse_categories: frozenset[str]
    reach_reasons: tuple[tuple[str, str], ...] = ()
    warnings: tuple[str, ...] = ()

    def reason_map(self) -> dict[str, str]:
        return dict(self.reach_reasons)


@dataclass(frozen=True)
class ValidationResult:
    """Result of OPC / Visio XML integrity validation."""

    passed: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class InspectionReport:
    """Complete read-only diagnostic report for a .vsdx file."""

    source_path: str
    filename: str
    disk_bytes: int
    uncompressed_bytes: int
    elapsed_seconds: float
    breakdown: StorageBreakdown
    masters: tuple[MasterInfo, ...]
    media: tuple[MediaInfo, ...]
    pages: tuple[PageInfo, ...]
    insights: tuple[InsightItem, ...]
    warnings: tuple[str, ...] = ()

    @property
    def removable_ordinary_masters(self) -> tuple[MasterInfo, ...]:
        return tuple(m for m in self.masters if m.removable and not m.is_custom_pattern)

    @property
    def removable_pattern_masters(self) -> tuple[MasterInfo, ...]:
        return tuple(m for m in self.masters if m.removable and m.is_custom_pattern)

    @property
    def removable_masters_count(self) -> int:
        return len(self.removable_ordinary_masters) + len(self.removable_pattern_masters)

    @property
    def removable_ordinary_uncompressed_bytes(self) -> int:
        return sum(m.uncompressed_bytes for m in self.removable_ordinary_masters)

    @property
    def removable_pattern_uncompressed_bytes(self) -> int:
        return sum(m.uncompressed_bytes for m in self.removable_pattern_masters)

    @property
    def removable_masters_uncompressed_bytes(self) -> int:
        return self.removable_ordinary_uncompressed_bytes + self.removable_pattern_uncompressed_bytes

    @property
    def orphaned_media(self) -> tuple[MediaInfo, ...]:
        return tuple(m for m in self.media if m.is_orphaned)

    @property
    def orphaned_media_uncompressed_bytes(self) -> int:
        return sum(m.uncompressed_bytes for m in self.orphaned_media)

    @property
    def convertible_bmps(self) -> tuple[MediaInfo, ...]:
        return tuple(m for m in self.media if m.is_bmp and m.bmp_convertible and not m.is_orphaned)

    @property
    def convertible_bmp_uncompressed_bytes(self) -> int:
        return sum(m.uncompressed_bytes for m in self.convertible_bmps)

    @property
    def large_emfs(self) -> tuple[MediaInfo, ...]:
        return tuple(m for m in self.media if m.is_large_emf)

    @property
    def total_polyline_vertices(self) -> int:
        return sum(p.polyline_vertices for p in self.pages)

    @property
    def high_density_polyline_pages(self) -> tuple[PageInfo, ...]:
        return tuple(p for p in self.pages if p.polyline_vertices >= 20_000)

    def estimated_uncompressed_savings(self, options: SlimOptions) -> int:
        """Exact uncompressed bytes removable for masters/orphaned media plus conservative BMP estimate."""
        total = 0
        if options.remove_unused_ordinary_masters:
            total += sum(m.uncompressed_bytes for m in self.removable_ordinary_masters)
        if options.remove_unused_pattern_masters:
            total += sum(m.uncompressed_bytes for m in self.removable_pattern_masters)
        if options.remove_orphaned_media:
            total += sum(m.uncompressed_bytes for m in self.orphaned_media)
        if options.convert_bmp_to_png:
            # Conservative uncompressed reduction estimate for BMP -> PNG (typically 60%-85%)
            total += int(sum(m.uncompressed_bytes for m in self.convertible_bmps) * 0.65)
        return total

    def estimated_disk_savings_range(self, options: SlimOptions) -> tuple[int, int]:
        """Conservative (min_bytes, max_bytes) disk savings estimate based on ZIP compressed_size."""
        low = 0
        high = 0
        if options.remove_unused_ordinary_masters:
            c = sum(m.compressed_bytes for m in self.removable_ordinary_masters)
            low += c
            high += c
        if options.remove_unused_pattern_masters:
            c = sum(m.compressed_bytes for m in self.removable_pattern_masters)
            low += c
            high += c
        if options.remove_orphaned_media:
            c = sum(m.compressed_bytes for m in self.orphaned_media)
            low += c
            high += c
        if options.convert_bmp_to_png:
            c = sum(m.compressed_bytes for m in self.convertible_bmps)
            low += int(c * 0.25)
            high += int(c * 0.65)
        return (min(low, self.disk_bytes), min(high, self.disk_bytes))


@dataclass(frozen=True)
class SlimResult:
    """Summary of a completed optimization run."""

    source_path: str
    output_path: str
    elapsed_seconds: float
    before_disk_bytes: int
    after_disk_bytes: int
    before_uncompressed_bytes: int
    after_uncompressed_bytes: int
    before_masters_count: int
    after_masters_count: int
    removed_ordinary_masters: int
    removed_pattern_masters: int
    removed_orphaned_media: int
    converted_bmp_count: int
    validation: ValidationResult
    warnings: tuple[str, ...] = ()
    skipped_items: tuple[str, ...] = ()
    optimized_image_count: int = 0
    simplified_polyline_vertices: int = 0

    @property
    def disk_saved_bytes(self) -> int:
        return self.before_disk_bytes - self.after_disk_bytes

    @property
    def disk_saved_ratio(self) -> float:
        if self.before_disk_bytes <= 0:
            return 0.0
        return self.disk_saved_bytes / self.before_disk_bytes

    @property
    def uncompressed_saved_bytes(self) -> int:
        return self.before_uncompressed_bytes - self.after_uncompressed_bytes

    @property
    def uncompressed_saved_ratio(self) -> float:
        if self.before_uncompressed_bytes <= 0:
            return 0.0
        return self.uncompressed_saved_bytes / self.before_uncompressed_bytes
