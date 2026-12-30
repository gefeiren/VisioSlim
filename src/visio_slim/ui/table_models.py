"""Virtualized Qt table models and sort/filter proxies for 5,500+ row responsiveness."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PyQt5.QtGui import QFont, QFontDatabase

from visio_slim.core.models import InspectionReport, MasterInfo, MediaInfo, PageInfo
from visio_slim.core.opc import format_bytes
from visio_slim.ui.styles import MONO_FONT_FAMILIES

SORT_ROLE = Qt.UserRole + 1
BADGE_TONE_ROLE = Qt.UserRole + 2
COPY_LOCATOR_ROLE = Qt.UserRole + 3
FILTER_TAGS_ROLE = Qt.UserRole + 4


def _mono_font() -> QFont:
    """Monospace font for numeric columns with Microsoft YaHei UI fallback for CJK."""
    available = set(QFontDatabase().families())
    chosen = next((name for name in MONO_FONT_FAMILIES if name in available), "Consolas")
    font = QFont(chosen, 9)
    if hasattr(font, "setFamilies"):
        font.setFamilies(list(MONO_FONT_FAMILIES))
    font.setStyleStrategy(QFont.PreferAntialias)
    return font


class MastersTableModel(QAbstractTableModel):
    """Virtualized model for all document masters and custom pattern masters."""

    HEADERS = ("ID", "名称", "类别", "解压体积", "状态", "说明")

    def __init__(self, masters: tuple[MasterInfo, ...] = (), parent=None) -> None:
        super().__init__(parent)
        self._items: tuple[MasterInfo, ...] = masters
        self._mono = _mono_font()

    def set_items(self, masters: tuple[MasterInfo, ...]) -> None:
        self.beginResetModel()
        self._items = masters
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                return item.master_id
            if col == 1:
                return item.display_name
            if col == 2:
                return item.category_label
            if col == 3:
                return format_bytes(item.uncompressed_bytes)
            if col == 4:
                return item.status_label
            if col == 5:
                return item.reach_reason or ("未引用，可清理" if item.removable else "")

        if role == SORT_ROLE:
            if col == 0:
                return int(item.master_id) if item.master_id.isdigit() else item.master_id
            if col == 1:
                return item.display_name.lower()
            if col == 2:
                return item.category_label
            if col == 3:
                return item.uncompressed_bytes
            if col == 4:
                return item.status_label
            if col == 5:
                return item.reach_reason

        if role == Qt.TextAlignmentRole:
            if col in (0, 3):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col in (2, 4):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.FontRole and col in (0, 3):
            return self._mono

        if role == BADGE_TONE_ROLE and col == 4:
            if item.is_system_protected:
                return "info"
            if item.removable:
                return "warning" if item.is_custom_pattern else "success"
            return "neutral"

        if role == COPY_LOCATOR_ROLE:
            return (
                f"Master ID={item.master_id} | Name={item.display_name} | "
                f"Type={item.master_type or '1'} | PatternFlags={item.pattern_flags} | {item.part_path}"
            )

        if role == FILTER_TAGS_ROLE:
            tags = {"all"}
            if item.removable:
                tags.add("removable")
                tags.add("removable_pattern" if item.is_custom_pattern else "removable_ordinary")
            if item.is_system_protected:
                tags.add("protected")
            if item.reachable:
                tags.add("reachable")
            return tags

        return None


class MediaTableModel(QAbstractTableModel):
    """Virtualized model for embedded media assets."""

    HEADERS = ("文件名", "格式", "解压体积", "位置", "状态", "说明")

    def __init__(self, media: tuple[MediaInfo, ...] = (), parent=None) -> None:
        super().__init__(parent)
        self._items: tuple[MediaInfo, ...] = media
        self._mono = _mono_font()

    def set_items(self, media: tuple[MediaInfo, ...]) -> None:
        self.beginResetModel()
        self._items = media
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                return item.filename
            if col == 1:
                return item.extension.upper() or "-"
            if col == 2:
                return format_bytes(item.uncompressed_bytes)
            if col == 3:
                if item.page_names:
                    return "、".join(item.page_names)
                if item.referenced_by:
                    return "、".join(item.referenced_by[:2])
                return "无引用"
            if col == 4:
                return item.status_label
            if col == 5:
                if item.bmp_skip_reason:
                    return item.bmp_skip_reason
                if item.is_large_emf:
                    return "建议在 Visio 中手动替换"
                if item.is_bmp and item.bmp_convertible:
                    return "可无损转为 PNG"
                if item.is_orphaned:
                    return "未引用，可清理"
                return ""

        if role == SORT_ROLE:
            if col == 0:
                return item.filename.lower()
            if col == 1:
                return item.extension
            if col == 2:
                return item.uncompressed_bytes
            if col == 3:
                return "、".join(item.page_names or item.referenced_by)
            if col == 4:
                return item.status_label
            if col == 5:
                return item.bmp_skip_reason

        if role == Qt.TextAlignmentRole:
            if col == 2:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col in (1, 4):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.FontRole and col == 2:
            return self._mono

        if role == BADGE_TONE_ROLE and col == 4:
            if item.is_large_emf:
                return "danger"
            if item.is_bmp and item.bmp_convertible:
                return "success"
            if item.is_orphaned:
                return "warning"
            if item.is_bmp:
                return "info"
            return "neutral"

        if role == COPY_LOCATOR_ROLE:
            loc = "、".join(item.page_names) if item.page_names else "、".join(item.referenced_by)
            return f"{item.filename} | {item.part_path} | {format_bytes(item.uncompressed_bytes)} | {loc or '孤立'}"

        if role == FILTER_TAGS_ROLE:
            tags = {"all"}
            if item.is_orphaned:
                tags.add("orphaned")
            if item.is_bmp:
                tags.add("bmp")
            if item.is_large_emf:
                tags.add("large_emf")
            return tags

        return None


class PagesTableModel(QAbstractTableModel):
    """Virtualized model for pages and geometry / POLYLINE diagnostics."""

    HEADERS = ("页面", "XML 体积", "形状数", "折线顶点", "关联图片", "状态", "最密形状")

    def __init__(self, pages: tuple[PageInfo, ...] = (), parent=None) -> None:
        super().__init__(parent)
        self._items: tuple[PageInfo, ...] = pages
        self._mono = _mono_font()

    def set_items(self, pages: tuple[PageInfo, ...]) -> None:
        self.beginResetModel()
        self._items = pages
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                return item.display_name
            if col == 1:
                return format_bytes(item.uncompressed_bytes)
            if col == 2:
                return f"{item.shape_count:,}"
            if col == 3:
                return f"{item.polyline_vertices:,}"
            if col == 4:
                return format_bytes(item.media_uncompressed_bytes) if item.media_count else "-"
            if col == 5:
                return item.status_label
            if col == 6:
                if item.top_hotspots:
                    h = item.top_hotspots[0]
                    return f"Shape {h.shape_id} ({h.vertex_count:,} 点)"
                return "-"

        if role == SORT_ROLE:
            if col == 0:
                return item.display_name.lower()
            if col == 1:
                return item.uncompressed_bytes
            if col == 2:
                return item.shape_count
            if col == 3:
                return item.polyline_vertices
            if col == 4:
                return item.media_uncompressed_bytes
            if col == 5:
                return item.status_label
            if col == 6:
                return item.max_shape_vertices

        if role == Qt.TextAlignmentRole:
            if col in (1, 2, 3, 4):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col == 5:
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.FontRole and col in (1, 2, 3, 4):
            return self._mono

        if role == BADGE_TONE_ROLE and col == 5:
            if item.polyline_vertices >= 20_000:
                return "danger"
            if item.media_uncompressed_bytes >= 20 * 1024 * 1024:
                return "warning"
            return "neutral"

        if role == COPY_LOCATOR_ROLE:
            hotspot = ""
            if item.top_hotspots:
                h = item.top_hotspots[0]
                hotspot = f" | Shape {h.shape_id} ({h.shape_name}, {h.vertex_count:,} 点)"
            return f"{item.display_name} | {item.part_path} | 折线点={item.polyline_vertices:,}{hotspot}"

        if role == FILTER_TAGS_ROLE:
            tags = {"all"}
            if item.polyline_vertices >= 20_000:
                tags.add("polyline")
            if item.media_uncompressed_bytes >= 20 * 1024 * 1024:
                tags.add("heavy_media")
            return tags

        return None


@dataclass(frozen=True)
class TopObjectRow:
    name: str
    category: str
    location: str
    size_bytes: int
    status: str
    tone: str
    locator: str


class TopObjectsTableModel(QAbstractTableModel):
    """Compact Top-10 heaviest objects table for the Overview tab."""

    HEADERS = ("对象", "类别", "位置 / 说明", "解压体积", "状态")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[TopObjectRow] = []
        self._mono = _mono_font()

    def set_report(self, report: InspectionReport | None) -> None:
        self.beginResetModel()
        self._rows = []
        if report is not None:
            candidates: list[TopObjectRow] = []
            for m in report.media:
                loc = "、".join(m.page_names) if m.page_names else ("、".join(m.referenced_by) or "孤立")
                tone = "danger" if m.is_large_emf else ("success" if (m.is_bmp and m.bmp_convertible) else "neutral")
                candidates.append(
                    TopObjectRow(
                        name=m.filename,
                        category=m.extension.upper() or "图片",
                        location=loc,
                        size_bytes=m.uncompressed_bytes,
                        status=m.status_label,
                        tone=tone,
                        locator=f"{m.filename} | {m.part_path} | {loc}",
                    )
                )
            for p in report.pages:
                if p.uncompressed_bytes >= 256 * 1024 or p.polyline_vertices >= 5_000:
                    loc = f"{p.shape_count:,} 形状，{p.polyline_vertices:,} 折线点"
                    tone = "danger" if p.polyline_vertices >= 20_000 else "neutral"
                    candidates.append(
                        TopObjectRow(
                            name=p.display_name,
                            category="页面",
                            location=loc,
                            size_bytes=p.uncompressed_bytes,
                            status=p.status_label,
                            tone=tone,
                            locator=f"{p.display_name} | {p.part_path} | {loc}",
                        )
                    )
            if report.removable_pattern_masters:
                total_pat = report.removable_pattern_uncompressed_bytes
                candidates.append(
                    TopObjectRow(
                        name=f"{len(report.removable_pattern_masters):,} 个未用自定义图案",
                        category="母版",
                        location="visio/masters/",
                        size_bytes=total_pat,
                        status="可清理",
                        tone="warning",
                        locator=f"未用自定义图案: {len(report.removable_pattern_masters):,} 个 ({format_bytes(total_pat)})",
                    )
                )
            candidates.sort(key=lambda r: r.size_bytes, reverse=True)
            self._rows = candidates[:10]
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                return row.name
            if col == 1:
                return row.category
            if col == 2:
                return row.location
            if col == 3:
                return format_bytes(row.size_bytes)
            if col == 4:
                return row.status

        if role == SORT_ROLE:
            if col == 3:
                return row.size_bytes
            return self.data(index, Qt.DisplayRole) or ""

        if role == Qt.TextAlignmentRole:
            if col == 3:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if col in (1, 4):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.FontRole and col == 3:
            return self._mono

        if role == BADGE_TONE_ROLE and col == 4:
            return row.tone

        if role == COPY_LOCATOR_ROLE:
            return row.locator

        return None


class FilterableSortProxyModel(QSortFilterProxyModel):
    """Sort/filter proxy supporting text query, preset tag filter, and numeric SORT_ROLE."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._query = ""
        self._filter_key = "all"
        self.setSortRole(SORT_ROLE)
        self.setDynamicSortFilter(True)

    def set_search_query(self, text: str) -> None:
        self._query = text.strip().lower()
        self.invalidateFilter()

    def set_filter_key(self, key: str) -> None:
        self._filter_key = key or "all"
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return True

        first_idx = model.index(source_row, 0, source_parent)
        if self._filter_key != "all":
            tags = model.data(first_idx, FILTER_TAGS_ROLE)
            if not tags or self._filter_key not in tags:
                return False

        if not self._query:
            return True

        for col in range(model.columnCount(source_parent)):
            idx = model.index(source_row, col, source_parent)
            val = model.data(idx, Qt.DisplayRole)
            if val is not None and self._query in str(val).lower():
                return True
        return False
