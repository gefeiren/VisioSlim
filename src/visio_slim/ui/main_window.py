"""Main PyQt5 desktop window implementing VisioSlim's 6-state diagnostic & slimming flow."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt5.QtCore import QSettings, Qt, QThread
from PyQt5.QtGui import QDragEnterEvent, QDropEvent, QFontMetrics
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStatusBar,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from visio_slim.core.models import InspectionReport, SlimOptions, SlimResult
from visio_slim.core.opc import format_bytes
from visio_slim.core.pipeline import resolve_default_output_path
from visio_slim.shortcut import install_start_menu_shortcut
from visio_slim.ui.styles import COLORS
from visio_slim.ui.table_models import (
    COPY_LOCATOR_ROLE,
    FilterableSortProxyModel,
    MastersTableModel,
    MediaTableModel,
    PagesTableModel,
    TopObjectsTableModel,
)
from visio_slim.ui.widgets import (
    AlertBanner,
    BadgeDelegate,
    CheckBox,
    CompletionBanner,
    DropZoneWidget,
    InsightCard,
    KpiCard,
    StorageBarWidget,
)
from visio_slim.ui.workers import InspectWorker, SlimWorker


class MainWindow(QMainWindow):
    """VisioSlim primary desktop window."""

    STATE_EMPTY = 0
    STATE_ANALYZING = 1
    STATE_DASHBOARD = 2

    def __init__(self, initial_file: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle("VisioSlim")
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            init_w = min(1160, max(880, avail.width() - 48))
            init_h = min(760, max(580, avail.height() - 60))
            self.resize(init_w, init_h)
        else:
            self.resize(1160, 760)
        self.setMinimumSize(860, 560)
        self.setAcceptDrops(True)

        self._settings = QSettings("VisioSlim", "VisioSlim")
        self._current_file: str | None = None
        self._report: InspectionReport | None = None
        self._last_failed_action: str = ""
        self._last_slim_mode: str = "basic"

        self._inspect_thread: QThread | None = None
        self._inspect_worker: InspectWorker | None = None
        self._inspect_cancel: threading.Event | None = None

        self._slim_thread: QThread | None = None
        self._slim_worker: SlimWorker | None = None
        self._slim_cancel: threading.Event | None = None

        self._build_ui()
        self._load_recent_files()

        if initial_file:
            self.load_file(initial_file)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootCanvas")
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Top Header Bar (52px)
        header = QFrame()
        header.setObjectName("TopHeader")
        header.setMinimumHeight(54)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 0, 16, 0)
        h_layout.setSpacing(12)

        brand = QLabel("VisioSlim")
        brand.setObjectName("BrandTitle")
        h_layout.addWidget(brand)

        sep = QLabel("|")
        sep.setStyleSheet(f"color: {COLORS['border_strong']};")
        h_layout.addWidget(sep)

        self._header_file_lbl = QLabel("未选择文件")
        self._header_file_lbl.setObjectName("HeaderFileLabel")
        h_layout.addWidget(self._header_file_lbl, 1)

        self._header_size_pill = QLabel("")
        self._header_size_pill.setObjectName("HeaderMetaPill")
        self._header_size_pill.setVisible(False)
        h_layout.addWidget(self._header_size_pill, 0, Qt.AlignVCenter)

        self._switch_btn = QPushButton("打开文件")
        self._switch_btn.clicked.connect(self._browse_source_file)
        self._rescan_btn = QPushButton("重新扫描")
        self._rescan_btn.setEnabled(False)
        self._rescan_btn.clicked.connect(self._rescan_current_file)
        self._pin_btn = QPushButton("添加到开始菜单")
        self._pin_btn.setProperty("variant", "ghost")
        self._pin_btn.setToolTip("在开始菜单创建 VisioSlim 快捷方式")
        self._pin_btn.clicked.connect(self._register_start_menu_shortcut)

        h_layout.addWidget(self._switch_btn)
        h_layout.addWidget(self._rescan_btn)
        h_layout.addWidget(self._pin_btn)
        main_layout.addWidget(header)

        # 2. Inline Recoverable Alert Banner
        banner_wrap = QWidget()
        banner_layout = QVBoxLayout(banner_wrap)
        banner_layout.setContentsMargins(16, 10, 16, 0)
        banner_layout.setSpacing(8)
        self._alert_banner = AlertBanner(self)
        self._alert_banner.retry_clicked.connect(self._retry_last_action)
        self._alert_banner.change_output_clicked.connect(self._browse_output_path)
        banner_layout.addWidget(self._alert_banner)
        main_layout.addWidget(banner_wrap)

        # 3. Stacked Central Views (0: Empty, 1: Analyzing, 2: Dashboard)
        self._stack = QStackedWidget()
        main_layout.addWidget(self._stack, 1)

        self._drop_zone = DropZoneWidget(self)
        self._drop_zone.file_selected.connect(self.load_file)
        self._drop_zone.browse_clicked.connect(self._browse_source_file)
        self._stack.addWidget(self._drop_zone)

        self._analyzing_page = self._build_analyzing_view()
        self._stack.addWidget(self._analyzing_page)

        self._dashboard_page = self._build_dashboard_view()
        self._stack.addWidget(self._dashboard_page)

        # 4. Status Bar
        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        self._status_lbl = QLabel("就绪")
        status_bar.addWidget(self._status_lbl, 1)

    def _build_analyzing_view(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch(1)

        card = QFrame()
        card.setObjectName("SurfaceCard")
        card.setFixedWidth(480)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(28, 28, 28, 28)
        c_layout.setSpacing(12)

        self._analyze_title_lbl = QLabel("正在分析...")
        self._analyze_title_lbl.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {COLORS['text_primary']};")
        self._analyze_stage_lbl = QLabel("1/3 读取包结构...")
        self._analyze_stage_lbl.setObjectName("MutedHint")

        self._analyze_progress = QProgressBar()
        self._analyze_progress.setRange(0, 100)

        cancel_btn = QPushButton("取消")
        cancel_btn.setProperty("variant", "danger")
        cancel_btn.setFixedWidth(100)
        cancel_btn.clicked.connect(self._cancel_inspection)

        c_layout.addWidget(self._analyze_title_lbl)
        c_layout.addWidget(self._analyze_stage_lbl)
        c_layout.addWidget(self._analyze_progress)
        c_layout.addSpacing(4)
        c_layout.addWidget(cancel_btn, 0, Qt.AlignRight)

        layout.addWidget(card, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        return page

    def _build_dashboard_view(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        self._completion_banner = CompletionBanner(self)
        self._completion_banner.open_folder_clicked.connect(self._open_in_explorer)
        self._completion_banner.open_visio_clicked.connect(self._open_with_default_app)
        layout.addWidget(self._completion_banner)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_size = KpiCard("文件体积")
        self._kpi_masters = KpiCard("未用母版与图案")
        self._kpi_media = KpiCard("图片与大图")
        self._kpi_savings = KpiCard("预计可释放")
        for card in (self._kpi_size, self._kpi_masters, self._kpi_media, self._kpi_savings):
            kpi_row.addWidget(card)
        layout.addLayout(kpi_row)

        self._storage_bar = StorageBarWidget(self)
        layout.addWidget(self._storage_bar)

        body = QHBoxLayout()
        body.setSpacing(12)

        self._tabs = QTabWidget()
        self._badge_delegate = BadgeDelegate(self)
        self._tabs.addTab(self._build_overview_tab(), "概览")
        self._tabs.addTab(self._build_masters_tab(), "母版与图案")
        self._tabs.addTab(self._build_media_tab(), "图片")
        self._tabs.addTab(self._build_pages_tab(), "页面")
        body.addWidget(self._tabs, 1)

        self._config_panel = self._build_config_panel()
        body.addWidget(self._config_panel, 0)

        layout.addLayout(body, 1)
        return page

    def _build_overview_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        lbl_insights = QLabel("主要问题")
        lbl_insights.setObjectName("SectionHeading")
        layout.addWidget(lbl_insights)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(76)
        scroll.setMaximumHeight(165)
        self._insights_container = QWidget()
        self._insights_layout = QVBoxLayout(self._insights_container)
        self._insights_layout.setContentsMargins(0, 0, 4, 0)
        self._insights_layout.setSpacing(8)
        scroll.setWidget(self._insights_container)
        layout.addWidget(scroll)

        lbl_top = QLabel("体积 Top 10")
        lbl_top.setObjectName("SectionHeading")
        layout.addWidget(lbl_top)

        self._top_model = TopObjectsTableModel(self)
        self._top_table = self._configure_table_view(self._top_model, badge_col=4)
        layout.addWidget(self._top_table, 1)
        return tab

    def _build_masters_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        tools = QHBoxLayout()
        self._masters_search = QLineEdit()
        self._masters_search.setPlaceholderText("搜索 ID、名称...")
        self._masters_filter = QComboBox()
        self._masters_filter.addItem("全部", "all")
        self._masters_filter.addItem("可清理", "removable")
        self._masters_filter.addItem("未用自定义图案", "removable_pattern")
        self._masters_filter.addItem("未用母版", "removable_ordinary")
        self._masters_filter.addItem("系统保留", "protected")
        tools.addWidget(self._masters_search, 1)
        tools.addWidget(self._masters_filter)
        layout.addLayout(tools)

        self._masters_model = MastersTableModel((), self)
        self._masters_proxy = FilterableSortProxyModel(self)
        self._masters_proxy.setSourceModel(self._masters_model)
        self._masters_search.textChanged.connect(self._masters_proxy.set_search_query)
        self._masters_filter.currentIndexChanged.connect(
            lambda: self._masters_proxy.set_filter_key(self._masters_filter.currentData())
        )

        self._masters_table = self._configure_table_view(self._masters_proxy, badge_col=4)
        layout.addWidget(self._masters_table, 1)
        return tab

    def _build_media_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        tools = QHBoxLayout()
        self._media_search = QLineEdit()
        self._media_search.setPlaceholderText("搜索文件名、页面、格式...")
        self._media_filter = QComboBox()
        self._media_filter.addItem("全部", "all")
        self._media_filter.addItem("巨型 EMF", "large_emf")
        self._media_filter.addItem("BMP", "bmp")
        self._media_filter.addItem("孤立", "orphaned")
        tools.addWidget(self._media_search, 1)
        tools.addWidget(self._media_filter)
        layout.addLayout(tools)

        self._media_model = MediaTableModel((), self)
        self._media_proxy = FilterableSortProxyModel(self)
        self._media_proxy.setSourceModel(self._media_model)
        self._media_search.textChanged.connect(self._media_proxy.set_search_query)
        self._media_filter.currentIndexChanged.connect(
            lambda: self._media_proxy.set_filter_key(self._media_filter.currentData())
        )

        self._media_table = self._configure_table_view(self._media_proxy, badge_col=4)
        layout.addWidget(self._media_table, 1)
        return tab

    def _build_pages_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        tools = QHBoxLayout()
        self._pages_search = QLineEdit()
        self._pages_search.setPlaceholderText("搜索页面名、Shape ID...")
        self._pages_filter = QComboBox()
        self._pages_filter.addItem("全部", "all")
        self._pages_filter.addItem("超密折线", "polyline")
        self._pages_filter.addItem("含大图", "heavy_media")
        tools.addWidget(self._pages_search, 1)
        tools.addWidget(self._pages_filter)
        layout.addLayout(tools)

        self._pages_model = PagesTableModel((), self)
        self._pages_proxy = FilterableSortProxyModel(self)
        self._pages_proxy.setSourceModel(self._pages_model)
        self._pages_search.textChanged.connect(self._pages_proxy.set_search_query)
        self._pages_filter.currentIndexChanged.connect(
            lambda: self._pages_proxy.set_filter_key(self._pages_filter.currentData())
        )

        self._pages_table = self._configure_table_view(self._pages_proxy, badge_col=5)
        layout.addWidget(self._pages_table, 1)
        return tab

    def _configure_table_view(self, model, badge_col: int) -> QTableView:
        table = QTableView()
        table.setModel(model)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableView.SelectRows)
        table.setSelectionMode(QTableView.SingleSelection)
        table.setSortingEnabled(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(32)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.setItemDelegateForColumn(badge_col, self._badge_delegate)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(
            lambda pos, tv=table: self._show_table_context_menu(tv, pos)
        )
        return table

    def _build_config_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("ConfigPanel")
        panel.setMinimumWidth(300)
        panel.setMaximumWidth(350)

        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        heading = QLabel("清理选项")
        heading.setObjectName("SectionHeading")
        layout.addWidget(heading)

        self._chk_ordinary = CheckBox("未用母版")
        self._chk_ordinary.setChecked(True)
        self._lbl_ordinary_est = QLabel("")
        self._lbl_ordinary_est.setObjectName("MutedHint")

        self._chk_patterns = CheckBox("未用自定义图案")
        self._chk_patterns.setChecked(True)
        self._lbl_patterns_est = QLabel("")
        self._lbl_patterns_est.setObjectName("MutedHint")

        self._chk_orphaned = CheckBox("孤立图片")
        self._chk_orphaned.setChecked(True)
        self._lbl_orphaned_est = QLabel("")
        self._lbl_orphaned_est.setObjectName("MutedHint")

        self._chk_bmp = CheckBox("BMP 转 PNG")
        self._chk_bmp.setChecked(True)
        self._lbl_bmp_est = QLabel("")
        self._lbl_bmp_est.setObjectName("MutedHint")

        for chk, est in (
            (self._chk_ordinary, self._lbl_ordinary_est),
            (self._chk_patterns, self._lbl_patterns_est),
            (self._chk_orphaned, self._lbl_orphaned_est),
            (self._chk_bmp, self._lbl_bmp_est),
        ):
            chk.stateChanged.connect(self._update_estimated_summary)
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(chk, 0)
            row.addStretch(1)
            est.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(est, 0)
            layout.addLayout(row)

        self._risk_card = QFrame()
        self._risk_card.setObjectName("RiskNoticeCard")
        self._risk_card.setMinimumHeight(34)
        r_layout = QHBoxLayout(self._risk_card)
        r_layout.setContentsMargins(10, 7, 10, 7)
        r_layout.setSpacing(6)
        r_title = QLabel("提示")
        r_title.setStyleSheet(f"border: none; font-weight: 700; font-size: 8.5pt; color: {COLORS['warning']};")
        self._risk_detail_lbl = QLabel("")
        self._risk_detail_lbl.setStyleSheet(f"border: none; font-size: 8.5pt; color: {COLORS['text_secondary']};")
        self._risk_detail_lbl.setWordWrap(True)
        r_layout.addWidget(r_title, 0, Qt.AlignTop)
        r_layout.addWidget(self._risk_detail_lbl, 1)
        self._risk_card.setVisible(False)
        layout.addWidget(self._risk_card)

        layout.addStretch(1)

        out_lbl = QLabel("另存为")
        out_lbl.setObjectName("SectionHeading")
        layout.addWidget(out_lbl)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText("<文件名>_slim.vsdx")
        self._browse_out_btn = QPushButton("浏览")
        self._browse_out_btn.clicked.connect(self._browse_output_path)
        out_row.addWidget(self._output_edit, 1)
        out_row.addWidget(self._browse_out_btn)
        layout.addLayout(out_row)

        self._est_summary_lbl = QLabel("预计释放：-")
        self._est_summary_lbl.setObjectName("MutedHint")
        layout.addWidget(self._est_summary_lbl)

        self._action_btns_box = QWidget()
        act_layout = QHBoxLayout(self._action_btns_box)
        act_layout.setContentsMargins(0, 2, 0, 0)
        act_layout.setSpacing(8)

        basic_col = QVBoxLayout()
        basic_col.setSpacing(4)
        self._basic_slim_btn = QPushButton("初级清理")
        self._basic_slim_btn.setProperty("variant", "primary")
        self._basic_slim_btn.setMinimumHeight(36)
        self._basic_slim_btn.setToolTip("无损清理：未用母版、自定义图案、孤立图片与 BMP 转 PNG")
        self._basic_slim_btn.setCursor(Qt.PointingHandCursor)
        self._basic_slim_btn.clicked.connect(lambda: self._start_slimming(mode="basic"))
        basic_desc = QLabel("无损，不改画质")
        basic_desc.setObjectName("MutedHint")
        basic_desc.setAlignment(Qt.AlignCenter)
        basic_col.addWidget(self._basic_slim_btn)
        basic_col.addWidget(basic_desc)

        deep_col = QVBoxLayout()
        deep_col.setSpacing(4)
        self._deep_slim_btn = QPushButton("深度清理")
        self._deep_slim_btn.setProperty("variant", "deep")
        self._deep_slim_btn.setMinimumHeight(36)
        self._deep_slim_btn.setToolTip("在初级清理基础上：大图长边限 1600px / JPEG 82 / TIFF 转 PNG / 折线抽稀 / ZIP 最高压缩")
        self._deep_slim_btn.setCursor(Qt.PointingHandCursor)
        self._deep_slim_btn.clicked.connect(lambda: self._start_slimming(mode="deep"))
        deep_desc = QLabel("压缩大图与折线")
        deep_desc.setObjectName("MutedHint")
        deep_desc.setAlignment(Qt.AlignCenter)
        deep_col.addWidget(self._deep_slim_btn)
        deep_col.addWidget(deep_desc)

        act_layout.addLayout(basic_col, 1)
        act_layout.addLayout(deep_col, 1)
        layout.addWidget(self._action_btns_box)

        self._opt_progress_box = QWidget()
        opt_layout = QVBoxLayout(self._opt_progress_box)
        opt_layout.setContentsMargins(0, 0, 0, 0)
        opt_layout.setSpacing(6)
        self._opt_stage_lbl = QLabel("正在处理...")
        self._opt_stage_lbl.setObjectName("MutedHint")
        self._opt_progress = QProgressBar()
        self._opt_progress.setRange(0, 100)
        self._opt_cancel_btn = QPushButton("取消")
        self._opt_cancel_btn.setProperty("variant", "danger")
        self._opt_cancel_btn.clicked.connect(self._cancel_slimming)
        opt_layout.addWidget(self._opt_stage_lbl)
        opt_layout.addWidget(self._opt_progress)
        opt_layout.addWidget(self._opt_cancel_btn)
        self._opt_progress_box.setVisible(False)
        layout.addWidget(self._opt_progress_box)

        scroll.setWidget(inner)
        outer.addWidget(scroll)
        return panel

    # ------------------------------------------------------------------
    # Drag & Drop on entire window
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._slim_thread is not None:
            event.ignore()
            return
        if event.mimeData().hasUrls():
            urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if any(u.lower().endswith(".vsdx") for u in urls):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if self._slim_thread is not None:
            event.ignore()
            return
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        vsdx_files = [u for u in urls if u.lower().endswith(".vsdx")]
        if vsdx_files:
            event.acceptProposedAction()
            if len(vsdx_files) > 1:
                self._status_lbl.setText("已打开第一个 .vsdx 文件")
            self.load_file(vsdx_files[0])
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # Inspection Workflow
    # ------------------------------------------------------------------
    def _browse_source_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 .vsdx 文件",
            str(Path(self._current_file).parent) if self._current_file else "",
            "Visio 文件 (*.vsdx)",
        )
        if path:
            self.load_file(path)

    def _rescan_current_file(self) -> None:
        if self._current_file:
            self.load_file(self._current_file)

    def load_file(self, file_path: str) -> None:
        if self._slim_thread is not None:
            return
        self._cancel_inspection()

        path = Path(file_path)
        self._current_file = str(path)
        self._alert_banner.setVisible(False)
        self._completion_banner.setVisible(False)
        self._update_header_filename(path)

        self._analyze_title_lbl.setText(f"正在分析：{path.name}")
        self._analyze_stage_lbl.setText("1/3 读取包结构...")
        self._analyze_progress.setValue(0)
        self._stack.setCurrentIndex(self.STATE_ANALYZING)
        self._switch_btn.setEnabled(False)
        self._rescan_btn.setEnabled(False)
        self._status_lbl.setText(f"正在分析 {path.name}...")

        self._inspect_cancel = threading.Event()
        thread = QThread(self)
        worker = InspectWorker(str(path), self._inspect_cancel)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.progress.connect(self._on_inspect_progress)
        worker.finished.connect(self._on_inspect_finished)
        worker.failed.connect(self._on_inspect_failed)
        worker.cancelled.connect(self._on_inspect_cancelled)

        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(self._cleanup_inspect_thread)

        self._inspect_thread = thread
        self._inspect_worker = worker
        thread.start()

    def _cancel_inspection(self) -> None:
        if self._inspect_cancel is not None:
            self._inspect_cancel.set()

    def _on_inspect_progress(self, pct: int, msg: str) -> None:
        self._analyze_progress.setValue(pct)
        self._analyze_stage_lbl.setText(msg)

    def _on_inspect_finished(self, report: InspectionReport) -> None:
        self._report = report
        self._remember_recent_file(report.source_path)
        self._populate_dashboard(report)
        self._stack.setCurrentIndex(self.STATE_DASHBOARD)
        self._switch_btn.setEnabled(True)
        self._rescan_btn.setEnabled(True)
        self._status_lbl.setText(f"分析完成（{report.elapsed_seconds:.2f}s）")

    def _on_inspect_failed(self, error_kind: str, message: str) -> None:
        self._last_failed_action = "inspect"
        self._switch_btn.setEnabled(True)
        self._rescan_btn.setEnabled(bool(self._current_file))
        self._stack.setCurrentIndex(self.STATE_DASHBOARD if self._report else self.STATE_EMPTY)
        self._alert_banner.show_message(
            message,
            tone="danger",
            show_retry=(error_kind == "locked"),
            show_change_output=False,
        )
        self._status_lbl.setText("分析失败")

    def _on_inspect_cancelled(self) -> None:
        self._switch_btn.setEnabled(True)
        self._rescan_btn.setEnabled(bool(self._current_file))
        self._stack.setCurrentIndex(self.STATE_DASHBOARD if self._report else self.STATE_EMPTY)
        self._status_lbl.setText("已取消")

    def _cleanup_inspect_thread(self) -> None:
        if self._inspect_worker is not None:
            self._inspect_worker.deleteLater()
        if self._inspect_thread is not None:
            self._inspect_thread.deleteLater()
        self._inspect_worker = None
        self._inspect_thread = None
        self._inspect_cancel = None

    # ------------------------------------------------------------------
    # Dashboard Population
    # ------------------------------------------------------------------
    def _populate_dashboard(self, report: InspectionReport) -> None:
        self._header_size_pill.setText(format_bytes(report.disk_bytes))
        self._header_size_pill.setVisible(True)

        self._kpi_size.set_metrics(
            format_bytes(report.disk_bytes),
            f"解压 {format_bytes(report.uncompressed_bytes)}",
        )

        rem_cnt = report.removable_masters_count
        self._kpi_masters.set_metrics(
            f"{rem_cnt:,} 个",
            f"解压 {format_bytes(report.removable_masters_uncompressed_bytes)}（共 {len(report.masters):,}）",
            accent_color=COLORS["warning"] if rem_cnt > 0 else COLORS["success"],
        )

        bmp_cnt = len(report.convertible_bmps)
        emf_cnt = len(report.large_emfs)
        sub_media = f"巨型 EMF {emf_cnt} 个" if emf_cnt else f"共 {len(report.media)} 张图片"
        self._kpi_media.set_metrics(
            f"{bmp_cnt} 张 BMP" if bmp_cnt else f"{len(report.orphaned_media)} 个孤立",
            sub_media,
            accent_color=COLORS["danger"] if emf_cnt else (COLORS["primary"] if bmp_cnt else None),
        )

        self._storage_bar.set_breakdown(report.breakdown)

        self._tabs.setTabText(1, f"母版与图案 ({len(report.masters):,})")
        self._tabs.setTabText(2, f"图片 ({len(report.media)})")
        self._tabs.setTabText(3, f"页面 ({len(report.pages)})")

        while self._insights_layout.count():
            child = self._insights_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        if report.insights:
            for item in report.insights:
                card = InsightCard(item, self)
                card.navigate_requested.connect(self._jump_to_tab_filter)
                self._insights_layout.addWidget(card)
        else:
            ok_lbl = QLabel("未发现明显冗余")
            ok_lbl.setObjectName("SafetyPill")
            self._insights_layout.addWidget(ok_lbl, 0, Qt.AlignLeft)
        self._insights_layout.addStretch(1)

        self._top_model.set_report(report)
        self._masters_model.set_items(report.masters)
        self._media_model.set_items(report.media)
        self._pages_model.set_items(report.pages)
        self._masters_table.resizeColumnsToContents()
        self._media_table.resizeColumnsToContents()
        self._pages_table.resizeColumnsToContents()
        self._top_table.resizeColumnsToContents()

        self._lbl_ordinary_est.setText(
            f"{len(report.removable_ordinary_masters):,} 个 · {format_bytes(report.removable_ordinary_uncompressed_bytes)}"
        )
        self._lbl_patterns_est.setText(
            f"{len(report.removable_pattern_masters):,} 个 · {format_bytes(report.removable_pattern_uncompressed_bytes)}"
        )
        self._lbl_orphaned_est.setText(
            f"{len(report.orphaned_media):,} 个 · {format_bytes(report.orphaned_media_uncompressed_bytes)}"
        )
        self._lbl_bmp_est.setText(
            f"{len(report.convertible_bmps):,} 张 · {format_bytes(report.convertible_bmp_uncompressed_bytes)}"
        )

        risk_parts: list[str] = []
        if report.large_emfs:
            risk_parts.append(f"{len(report.large_emfs)} 个巨型 EMF")
        if report.high_density_polyline_pages:
            risk_parts.append(f"{len(report.high_density_polyline_pages)} 页超密折线")
        if risk_parts:
            self._risk_detail_lbl.setText(" · ".join(risk_parts))
            self._risk_card.setVisible(True)
        else:
            self._risk_card.setVisible(False)

        default_out = resolve_default_output_path(report.source_path)
        self._output_edit.setText(str(default_out))

        self._update_estimated_summary()

    def _current_options(self, mode: str = "basic") -> SlimOptions:
        if mode == "deep":
            base = SlimOptions.deep()
            return SlimOptions(
                remove_unused_ordinary_masters=self._chk_ordinary.isChecked(),
                remove_unused_pattern_masters=self._chk_patterns.isChecked(),
                remove_orphaned_media=self._chk_orphaned.isChecked(),
                convert_bmp_to_png=self._chk_bmp.isChecked(),
                optimize_png_lossless=base.optimize_png_lossless,
                downsample_images=base.downsample_images,
                max_image_dimension=base.max_image_dimension,
                jpeg_quality=base.jpeg_quality,
                simplify_polylines=base.simplify_polylines,
                polyline_tolerance=base.polyline_tolerance,
                recompress_zip_max=base.recompress_zip_max,
            )
        return SlimOptions(
            remove_unused_ordinary_masters=self._chk_ordinary.isChecked(),
            remove_unused_pattern_masters=self._chk_patterns.isChecked(),
            remove_orphaned_media=self._chk_orphaned.isChecked(),
            convert_bmp_to_png=self._chk_bmp.isChecked(),
        )

    def _update_estimated_summary(self) -> None:
        if self._report is None:
            return
        opts = self._current_options("basic")
        uncomp_save = self._report.estimated_uncompressed_savings(opts)
        disk_low, disk_high = self._report.estimated_disk_savings_range(opts)

        if disk_low == disk_high:
            disk_text = f"磁盘约减 {format_bytes(disk_low)}"
        else:
            disk_text = f"磁盘约减 {format_bytes(disk_low)} ~ {format_bytes(disk_high)}"

        self._kpi_savings.set_metrics(
            f"-{format_bytes(uncomp_save)}" if uncomp_save > 0 else "0 B",
            f"解压体积 | {disk_text}",
            accent_color=COLORS["success"] if uncomp_save > 0 else None,
        )
        self._est_summary_lbl.setText(f"预计释放：{format_bytes(uncomp_save)}")
        self._basic_slim_btn.setEnabled(opts.any_enabled())
        self._deep_slim_btn.setEnabled(True)

    def _jump_to_tab_filter(self, target_tab: str, filter_key: str) -> None:
        tab_index = {"masters": 1, "media": 2, "pages": 3}.get(target_tab, 0)
        self._tabs.setCurrentIndex(tab_index)
        combo_map = {
            "masters": self._masters_filter,
            "media": self._media_filter,
            "pages": self._pages_filter,
        }
        combo = combo_map.get(target_tab)
        if combo is not None and filter_key:
            idx = combo.findData(filter_key)
            if idx >= 0:
                combo.setCurrentIndex(idx)

    # ------------------------------------------------------------------
    # Slimming Workflow
    # ------------------------------------------------------------------
    def _browse_output_path(self) -> None:
        initial = self._output_edit.text().strip() or (
            str(resolve_default_output_path(self._current_file)) if self._current_file else ""
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "另存为",
            initial,
            "Visio 文件 (*.vsdx)",
        )
        if path:
            if not path.lower().endswith(".vsdx"):
                path += ".vsdx"
            self._output_edit.setText(path)
            self._alert_banner.setVisible(False)

    def _set_optimizing_ui(self, active: bool) -> None:
        for widget in (
            self._chk_ordinary,
            self._chk_patterns,
            self._chk_orphaned,
            self._chk_bmp,
            self._output_edit,
            self._browse_out_btn,
            self._switch_btn,
            self._rescan_btn,
        ):
            widget.setEnabled(not active)
        self._action_btns_box.setVisible(not active)
        self._opt_progress_box.setVisible(active)

    def _start_slimming(self, mode: str = "basic") -> None:
        if self._report is None or self._slim_thread is not None:
            return
        self._last_slim_mode = mode
        out_path = self._output_edit.text().strip()
        if not out_path:
            out_path = str(resolve_default_output_path(self._report.source_path))
            self._output_edit.setText(out_path)

        if Path(out_path).resolve() == Path(self._report.source_path).resolve():
            self._alert_banner.show_message(
                "不能覆盖原文件，请更换保存路径。",
                tone="warning",
                show_change_output=True,
            )
            return

        self._alert_banner.setVisible(False)
        self._completion_banner.setVisible(False)
        self._opt_progress.setValue(0)
        mode_label = "深度清理" if mode == "deep" else "初级清理"
        self._opt_stage_lbl.setText(f"正在执行{mode_label}...")
        self._set_optimizing_ui(True)
        self._status_lbl.setText(f"正在执行{mode_label}...")

        self._slim_cancel = threading.Event()
        thread = QThread(self)
        worker = SlimWorker(
            source_path=self._report.source_path,
            output_path=out_path,
            options=self._current_options(mode),
            cancel_event=self._slim_cancel,
        )
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.progress.connect(self._on_slim_progress)
        worker.finished.connect(self._on_slim_finished)
        worker.failed.connect(self._on_slim_failed)
        worker.cancelled.connect(self._on_slim_cancelled)

        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(self._cleanup_slim_thread)

        self._slim_thread = thread
        self._slim_worker = worker
        thread.start()

    def _cancel_slimming(self) -> None:
        if self._slim_cancel is not None:
            self._slim_cancel.set()

    def _on_slim_progress(self, pct: int, msg: str) -> None:
        self._opt_progress.setValue(pct)
        self._opt_stage_lbl.setText(msg)

    def _on_slim_finished(self, result: SlimResult) -> None:
        self._set_optimizing_ui(False)
        self._completion_banner.show_result(result)
        self._output_edit.setText(str(resolve_default_output_path(result.source_path)))
        self._status_lbl.setText(f"瘦身完成（{result.elapsed_seconds:.2f}s）")

    def _on_slim_failed(self, error_kind: str, message: str) -> None:
        self._last_failed_action = "slim"
        self._set_optimizing_ui(False)
        self._alert_banner.show_message(
            message,
            tone="danger",
            show_retry=True,
            show_change_output=(error_kind == "locked"),
        )
        self._status_lbl.setText("瘦身失败")

    def _on_slim_cancelled(self) -> None:
        self._set_optimizing_ui(False)
        self._status_lbl.setText("已取消")

    def _cleanup_slim_thread(self) -> None:
        if self._slim_worker is not None:
            self._slim_worker.deleteLater()
        if self._slim_thread is not None:
            self._slim_thread.deleteLater()
        self._slim_worker = None
        self._slim_thread = None
        self._slim_cancel = None

    def _retry_last_action(self) -> None:
        self._alert_banner.setVisible(False)
        if self._last_failed_action == "slim":
            self._start_slimming(mode=self._last_slim_mode)
        elif self._current_file:
            self.load_file(self._current_file)

    # ------------------------------------------------------------------
    # Context Menu, Recent Files & OS Integrations
    # ------------------------------------------------------------------
    def _show_table_context_menu(self, table: QTableView, pos) -> None:
        index = table.indexAt(pos)
        if not index.isValid():
            return
        locator = index.data(COPY_LOCATOR_ROLE)
        if not locator:
            return
        menu = QMenu(self)
        copy_action = menu.addAction("复制位置信息")
        chosen = menu.exec_(table.viewport().mapToGlobal(pos))
        if chosen == copy_action:
            QApplication.clipboard().setText(str(locator))
            self._status_lbl.setText("已复制位置信息")

    def _register_start_menu_shortcut(self) -> None:
        try:
            install_start_menu_shortcut(desktop=False)
            self._alert_banner.show_message("已添加到开始菜单。", tone="success")
            self._status_lbl.setText("已添加到开始菜单")
        except Exception as exc:  # noqa: BLE001
            self._alert_banner.show_message(f"创建快捷方式失败：{exc}", tone="warning")

    def _open_in_explorer(self, file_path: str) -> None:
        if not file_path:
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(Path(file_path).resolve())])
        else:
            subprocess.Popen(["xdg-open", str(Path(file_path).parent)])

    def _open_with_default_app(self, file_path: str) -> None:
        if not file_path:
            return
        try:
            if sys.platform == "win32":
                os.startfile(file_path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", file_path])
        except OSError as exc:
            self._alert_banner.show_message(f"无法打开文件：{exc}", tone="warning")

    def _update_header_filename(self, path: Path) -> None:
        fm = QFontMetrics(self._header_file_lbl.font())
        elided = fm.elidedText(str(path), Qt.ElideMiddle, 520)
        self._header_file_lbl.setText(elided)
        self._header_file_lbl.setToolTip(str(path))

    def _load_recent_files(self) -> None:
        raw = self._settings.value("recent_files", [])
        if isinstance(raw, str):
            paths = [raw] if raw else []
        elif isinstance(raw, list):
            paths = [str(p) for p in raw if p]
        else:
            paths = []
        self._drop_zone.set_recent_files(paths)

    def _remember_recent_file(self, file_path: str) -> None:
        raw = self._settings.value("recent_files", [])
        existing = [str(p) for p in raw] if isinstance(raw, list) else []
        updated = [file_path] + [p for p in existing if p != file_path]
        updated = updated[:5]
        self._settings.setValue("recent_files", updated)
        self._drop_zone.set_recent_files(updated)

    def closeEvent(self, event) -> None:
        self._cancel_inspection()
        self._cancel_slimming()
        super().closeEvent(event)
