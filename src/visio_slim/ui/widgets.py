"""Custom lightweight widgets and delegates for VisioSlim's modern desktop UI."""

from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionViewItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from visio_slim.core.models import InsightItem, SlimResult, StorageBreakdown
from visio_slim.core.opc import format_bytes
from visio_slim.ui.styles import COLORS
from visio_slim.ui.table_models import BADGE_TONE_ROLE

BADGE_PALETTE: dict[str, tuple[str, str, str]] = {
    "danger": (COLORS["danger_soft"], COLORS["danger"], "#FECACA"),
    "warning": (COLORS["warning_soft"], COLORS["warning"], "#FDE68A"),
    "success": (COLORS["success_soft"], COLORS["success"], "#BBF7D0"),
    "info": (COLORS["primary_soft"], COLORS["primary"], "#BFDBFE"),
    "neutral": (COLORS["bg_subtle"], COLORS["text_secondary"], COLORS["border_default"]),
}


class CheckBox(QCheckBox):
    """QCheckBox that paints a crisp antialiased white checkmark inside QSS-styled indicators."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return

        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        ind = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, self)
        if ind.isEmpty():
            return

        w = float(ind.width())
        h = float(ind.height())
        path = QPainterPath()
        path.moveTo(ind.left() + w * 0.22, ind.top() + h * 0.52)
        path.lineTo(ind.left() + w * 0.43, ind.top() + h * 0.72)
        path.lineTo(ind.left() + w * 0.78, ind.top() + h * 0.30)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor("#FFFFFF"), max(1.8, min(w, h) * 0.135))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
        painter.end()


class BadgeDelegate(QStyledItemDelegate):
    """Lightweight custom painter for pill status badges inside QTableView (zero setCellWidget)."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        tone = index.data(BADGE_TONE_ROLE)
        text = str(index.data(Qt.DisplayRole) or "")
        if not tone or not text:
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, QColor(COLORS["primary_soft"]))

        bg_hex, fg_hex, border_hex = BADGE_PALETTE.get(tone, BADGE_PALETTE["neutral"])
        font = QFont(option.font)
        font.setPointSizeF(max(8.5, font.pointSizeF() - 0.5))
        font.setBold(True)
        painter.setFont(font)

        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(text)
        pill_w = min(option.rect.width() - 10, text_w + 18)
        pill_h = min(option.rect.height() - 6, 22)
        x = option.rect.x() + (option.rect.width() - pill_w) / 2.0
        y = option.rect.y() + (option.rect.height() - pill_h) / 2.0
        rect = QRectF(x, y, pill_w, pill_h)

        painter.setBrush(QColor(bg_hex))
        painter.setPen(QPen(QColor(border_hex), 1.0))
        painter.drawRoundedRect(rect, pill_h / 2.0, pill_h / 2.0)

        painter.setPen(QColor(fg_hex))
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()


class _StackedBarCanvas(QWidget):
    """22px rounded horizontal stacked bar with interactive hover tooltips."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self._segments: list[tuple[str, int, str]] = []
        self._total = 0

    def set_segments(self, segments: list[tuple[str, int, str]]) -> None:
        self._segments = segments
        self._total = sum(v for _, v, _ in segments)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)

        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, 6.0, 6.0)
        painter.setClipPath(clip_path)

        painter.fillRect(rect, QColor(COLORS["bg_subtle"]))

        if self._total > 0:
            x = rect.left()
            width = rect.width()
            for _label, size_bytes, color_hex in self._segments:
                if size_bytes <= 0:
                    continue
                seg_w = max(2.0, (size_bytes / self._total) * width)
                painter.fillRect(QRectF(x, rect.top(), seg_w, rect.height()), QColor(color_hex))
                x += seg_w

        painter.setClipping(False)
        painter.setPen(QPen(QColor(COLORS["border_default"]), 1.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 6.0, 6.0)

    def mouseMoveEvent(self, event) -> None:
        if self._total <= 0 or self.width() <= 0:
            return
        pos_x = event.x()
        cursor_x = 0.0
        for label, size_bytes, _color in self._segments:
            if size_bytes <= 0:
                continue
            seg_w = max(2.0, (size_bytes / self._total) * self.width())
            if cursor_x <= pos_x <= cursor_x + seg_w:
                pct = (size_bytes / self._total) * 100.0
                QToolTip.showText(
                    event.globalPos(),
                    f"{label}：{format_bytes(size_bytes)}（{pct:.1f}%）",
                    self,
                )
                return
            cursor_x += seg_w


class StorageBarWidget(QFrame):
    """Package composition bar + compact single-line legend."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SurfaceCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)

        self._bar = _StackedBarCanvas(self)
        layout.addWidget(self._bar)

        self._legend_row = QHBoxLayout()
        self._legend_row.setSpacing(16)
        self._legend_labels: dict[str, QLabel] = {}

        specs = [
            ("media", "图片", COLORS["primary"]),
            ("masters", "母版与图案", COLORS["warning"]),
            ("pages", "页面", COLORS["teal"]),
            ("other", "其他", COLORS["text_muted"]),
        ]
        for key, title, color_hex in specs:
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {color_hex}; font-size: 11px;")
            lbl = QLabel(f"{title} -")
            lbl.setObjectName("MutedHint")
            pair = QHBoxLayout()
            pair.setSpacing(4)
            pair.addWidget(dot)
            pair.addWidget(lbl)
            self._legend_row.addLayout(pair)
            self._legend_labels[key] = lbl

        self._legend_row.addStretch(1)
        layout.addLayout(self._legend_row)

    def set_breakdown(self, breakdown: StorageBreakdown) -> None:
        total = max(1, breakdown.total_uncompressed)
        segments = [
            ("图片", breakdown.media_uncompressed, COLORS["primary"]),
            ("母版与图案", breakdown.masters_uncompressed, COLORS["warning"]),
            ("页面", breakdown.pages_uncompressed, COLORS["teal"]),
            ("其他", breakdown.other_uncompressed, COLORS["text_muted"]),
        ]
        self._bar.set_segments(segments)
        values = {
            "media": ("图片", breakdown.media_uncompressed),
            "masters": ("母版与图案", breakdown.masters_uncompressed),
            "pages": ("页面", breakdown.pages_uncompressed),
            "other": ("其他", breakdown.other_uncompressed),
        }
        for key, (title, size_b) in values.items():
            pct = (size_b / total) * 100.0
            self._legend_labels[key].setText(f"{title} {format_bytes(size_b)} ({pct:.1f}%)")


class KpiCard(QFrame):
    """High-signal KPI summary card."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("KpiCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumHeight(88)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)

        self._title_lbl = QLabel(title)
        self._title_lbl.setObjectName("KpiTitle")
        self._value_lbl = QLabel("-")
        self._value_lbl.setObjectName("KpiValue")
        self._sub_lbl = QLabel("")
        self._sub_lbl.setObjectName("KpiSub")

        layout.addWidget(self._title_lbl)
        layout.addWidget(self._value_lbl)
        layout.addWidget(self._sub_lbl)

    def set_metrics(self, value: str, subtitle: str, accent_color: str | None = None) -> None:
        self._value_lbl.setText(value)
        self._sub_lbl.setText(subtitle)
        color = accent_color or COLORS["text_primary"]
        self._value_lbl.setStyleSheet(f"color: {color}; font-size: 15pt; font-weight: 700;")


class InsightCard(QFrame):
    """Prioritized root-cause card with semantic accent bar and one-click jump."""

    navigate_requested = pyqtSignal(str, str)  # (target_tab, filter_key)

    def __init__(self, item: InsightItem, parent=None) -> None:
        super().__init__(parent)
        self._item = item
        accent_map = {
            "critical": (COLORS["danger"], COLORS["danger_soft"], "高"),
            "warning": (COLORS["warning"], COLORS["warning_soft"], "中"),
            "info": (COLORS["primary"], COLORS["primary_soft"], "提示"),
        }
        accent, soft_bg, tag_text = accent_map.get(item.severity, accent_map["info"])
        self.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border_default']}; "
            f"border-left: 4px solid {accent}; border-radius: 8px; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        badge = QLabel(tag_text)
        badge.setStyleSheet(
            f"background-color: {soft_bg}; color: {accent}; border: none; "
            "border-radius: 8px; padding: 1px 8px; font-size: 11px; font-weight: 700;"
        )
        title_lbl = QLabel(item.title)
        title_lbl.setStyleSheet(f"border: none; font-weight: 600; color: {COLORS['text_primary']};")
        title_lbl.setWordWrap(True)
        top_row.addWidget(badge, 0)
        top_row.addWidget(title_lbl, 1)

        detail_lbl = QLabel(item.detail)
        detail_lbl.setStyleSheet(f"border: none; color: {COLORS['text_secondary']}; font-size: 12px;")
        detail_lbl.setWordWrap(True)

        text_col.addLayout(top_row)
        text_col.addWidget(detail_lbl)
        layout.addLayout(text_col, 1)

        jump_btn = QPushButton("查看 →")
        jump_btn.setProperty("variant", "ghost")
        jump_btn.setCursor(Qt.PointingHandCursor)
        jump_btn.clicked.connect(
            lambda: self.navigate_requested.emit(self._item.target_tab, self._item.filter_key)
        )
        layout.addWidget(jump_btn, 0, Qt.AlignVCenter)


class AlertBanner(QFrame):
    """Inline recoverable alert banner for locked files, errors, or notifications."""

    retry_clicked = pyqtSignal()
    change_output_clicked = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setVisible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(10)

        self._msg_lbl = QLabel("")
        self._msg_lbl.setWordWrap(True)
        layout.addWidget(self._msg_lbl, 1)

        self._retry_btn = QPushButton("重试")
        self._retry_btn.clicked.connect(self.retry_clicked.emit)
        layout.addWidget(self._retry_btn)

        self._change_out_btn = QPushButton("更换路径")
        self._change_out_btn.clicked.connect(self.change_output_clicked.emit)
        layout.addWidget(self._change_out_btn)

        self._close_btn = QPushButton("关闭")
        self._close_btn.clicked.connect(lambda: self.setVisible(False))
        layout.addWidget(self._close_btn)

    def show_message(
        self,
        message: str,
        tone: str = "danger",
        show_retry: bool = False,
        show_change_output: bool = False,
    ) -> None:
        bg, fg, border = BADGE_PALETTE.get(tone, BADGE_PALETTE["danger"])
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 8px; }}"
        )
        self._msg_lbl.setStyleSheet(f"border: none; color: {fg}; font-weight: 600;")
        self._msg_lbl.setText(message)
        self._retry_btn.setVisible(show_retry)
        self._change_out_btn.setVisible(show_change_output)
        self.setVisible(True)


class CompletionBanner(QFrame):
    """Post-slim comparison card with validation badge and direct Windows actions."""

    open_folder_clicked = pyqtSignal(str)
    open_visio_clicked = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("CompletionBanner")
        self.setVisible(False)
        self._output_path = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        self._title_lbl = QLabel("瘦身完成")
        self._title_lbl.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {COLORS['text_primary']};")
        self._opc_badge = QLabel("校验通过")
        self._opc_badge.setObjectName("SafetyPill")

        self._open_folder_btn = QPushButton("打开所在文件夹")
        self._open_folder_btn.clicked.connect(lambda: self.open_folder_clicked.emit(self._output_path))
        self._open_visio_btn = QPushButton("用 Visio 打开")
        self._open_visio_btn.setProperty("variant", "success")
        self._open_visio_btn.clicked.connect(lambda: self.open_visio_clicked.emit(self._output_path))
        close_btn = QPushButton("收起")
        close_btn.clicked.connect(lambda: self.setVisible(False))

        header.addWidget(self._title_lbl)
        header.addWidget(self._opc_badge)
        header.addStretch(1)
        header.addWidget(self._open_folder_btn)
        header.addWidget(self._open_visio_btn)
        header.addWidget(close_btn)
        root.addLayout(header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(4)
        self._disk_lbl = QLabel("-")
        self._uncomp_lbl = QLabel("-")
        self._masters_lbl = QLabel("-")
        self._media_lbl = QLabel("-")
        for idx, (k, lbl) in enumerate(
            [
                ("磁盘体积", self._disk_lbl),
                ("解压体积", self._uncomp_lbl),
                ("母版与图案", self._masters_lbl),
                ("图片与耗时", self._media_lbl),
            ]
        ):
            k_lbl = QLabel(k)
            k_lbl.setObjectName("MutedHint")
            lbl.setStyleSheet(f"font-weight: 600; color: {COLORS['text_primary']};")
            grid.addWidget(k_lbl, 0, idx)
            grid.addWidget(lbl, 1, idx)
        root.addLayout(grid)

        self._path_lbl = QLabel("")
        self._path_lbl.setObjectName("MutedHint")
        self._path_lbl.setWordWrap(True)
        root.addWidget(self._path_lbl)

        self._notes_lbl = QLabel("")
        self._notes_lbl.setStyleSheet(
            f"background-color: {COLORS['warning_soft']}; color: {COLORS['warning']}; "
            "border: 1px solid #FDE68A; border-radius: 6px; padding: 6px 10px; font-size: 12px;"
        )
        self._notes_lbl.setWordWrap(True)
        self._notes_lbl.setVisible(False)
        root.addWidget(self._notes_lbl)

    def show_result(self, result: SlimResult) -> None:
        self._output_path = result.output_path
        disk_pct = result.disk_saved_ratio * 100.0
        uncomp_pct = result.uncompressed_saved_ratio * 100.0
        self._disk_lbl.setText(
            f"{format_bytes(result.before_disk_bytes)} → {format_bytes(result.after_disk_bytes)} (-{disk_pct:.1f}%)"
        )
        self._uncomp_lbl.setText(
            f"{format_bytes(result.before_uncompressed_bytes)} → {format_bytes(result.after_uncompressed_bytes)} (-{uncomp_pct:.1f}%)"
        )
        self._masters_lbl.setText(
            f"清理 {result.removed_ordinary_masters + result.removed_pattern_masters:,} 个（剩 {result.after_masters_count:,}）"
        )
        media_parts = [f"孤立 -{result.removed_orphaned_media}", f"BMP转PNG {result.converted_bmp_count}"]
        if result.optimized_image_count:
            media_parts.append(f"图片压缩 {result.optimized_image_count}")
        if result.simplified_polyline_vertices:
            media_parts.append(f"折线减点 {result.simplified_polyline_vertices:,}")
        self._media_lbl.setText(f"{' / '.join(media_parts)}（{result.elapsed_seconds:.2f}s）")
        self._path_lbl.setText(f"已保存：{result.output_path}")

        notes = list(dict.fromkeys([*result.warnings, *result.skipped_items]))
        if notes:
            preview = "\n".join(f"• {n}" for n in notes[:6])
            if len(notes) > 6:
                preview += f"\n• 另有 {len(notes) - 6} 项已跳过"
            self._notes_lbl.setText(f"已跳过：\n{preview}")
            self._notes_lbl.setVisible(True)
        else:
            self._notes_lbl.setVisible(False)

        self.setVisible(True)


class DropZoneWidget(QFrame):
    """Empty-state centered dropzone with recent files list."""

    file_selected = pyqtSignal(str)
    browse_clicked = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("DropZoneCard")
        card.setMinimumWidth(480)
        card.setMaximumWidth(560)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        card_layout.setSpacing(16)

        self._inner = QFrame()
        self._inner.setObjectName("DropZoneInner")
        inner_layout = QVBoxLayout(self._inner)
        inner_layout.setContentsMargins(32, 44, 32, 40)
        inner_layout.setSpacing(14)
        inner_layout.setAlignment(Qt.AlignCenter)

        title = QLabel("拖入 .vsdx 文件")
        title.setStyleSheet(f"font-size: 14pt; font-weight: 700; color: {COLORS['text_primary']};")
        title.setAlignment(Qt.AlignCenter)

        choose_btn = QPushButton("选择文件")
        choose_btn.setProperty("variant", "primary")
        choose_btn.setMinimumSize(160, 38)
        choose_btn.setCursor(Qt.PointingHandCursor)
        choose_btn.clicked.connect(self.browse_clicked.emit)

        safety = QLabel("不修改原文件")
        safety.setObjectName("MutedHint")
        safety.setAlignment(Qt.AlignCenter)

        inner_layout.addWidget(title)
        inner_layout.addSpacing(4)
        inner_layout.addWidget(choose_btn, 0, Qt.AlignCenter)
        inner_layout.addWidget(safety, 0, Qt.AlignCenter)

        card_layout.addWidget(self._inner)

        self._recent_box = QVBoxLayout()
        self._recent_box.setSpacing(4)
        self._recent_title = QLabel("最近打开")
        self._recent_title.setObjectName("SectionHeading")
        self._recent_box.addWidget(self._recent_title)
        self._recent_items_layout = QVBoxLayout()
        self._recent_items_layout.setSpacing(4)
        self._recent_box.addLayout(self._recent_items_layout)
        card_layout.addLayout(self._recent_box)

        outer.addWidget(card, 0, Qt.AlignHCenter)
        outer.addStretch(1)
        self.set_recent_files([])

    def set_recent_files(self, paths: list[str]) -> None:
        while self._recent_items_layout.count():
            child = self._recent_items_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        valid = [p for p in paths if p][:5]
        self._recent_title.setVisible(bool(valid))
        for path_str in valid:
            p = Path(path_str)
            btn = QPushButton(f"{p.name}   ({p.parent})")
            btn.setProperty("variant", "ghost")
            btn.setStyleSheet(
                f"text-align: left; color: {COLORS['text_secondary']}; padding: 5px 8px; font-weight: 500;"
            )
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, target=path_str: self.file_selected.emit(target))
            self._recent_items_layout.addWidget(btn)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if any(u.lower().endswith(".vsdx") for u in urls):
                self._inner.setProperty("dragActive", True)
                self._inner.style().unpolish(self._inner)
                self._inner.style().polish(self._inner)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self._inner.setProperty("dragActive", False)
        self._inner.style().unpolish(self._inner)
        self._inner.style().polish(self._inner)

    def dropEvent(self, event: QDropEvent) -> None:
        self._inner.setProperty("dragActive", False)
        self._inner.style().unpolish(self._inner)
        self._inner.style().polish(self._inner)
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        vsdx_files = [u for u in urls if u.lower().endswith(".vsdx")]
        if vsdx_files:
            event.acceptProposedAction()
            self.file_selected.emit(vsdx_files[0])
        else:
            event.ignore()
