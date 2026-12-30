"""PyQt5 desktop application bootstrap with Microsoft YaHei UI font, High-DPI, and frozen shortcut CLI."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QFontDatabase, QIcon
from PyQt5.QtWidgets import QApplication

from visio_slim.shortcut import (
    APP_USER_MODEL_ID,
    generate_app_icon,
    get_icon_path,
    install_start_menu_shortcut,
    is_frozen_app,
    uninstall_start_menu_shortcut,
)
from visio_slim.ui.main_window import MainWindow
from visio_slim.ui.styles import APP_QSS, UI_FONT_FAMILIES


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001
        pass


def _configure_app_font(app: QApplication) -> None:
    """Set Microsoft YaHei UI (fallback Microsoft YaHei) globally with antialiasing to avoid SimSun."""
    available = set(QFontDatabase().families())
    chosen = next((name for name in UI_FONT_FAMILIES if name in available), UI_FONT_FAMILIES[0])
    font = QFont(chosen, 9)
    if hasattr(font, "setFamilies"):
        font.setFamilies(list(UI_FONT_FAMILIES))
    font.setStyleStrategy(QFont.PreferAntialias)
    app.setFont(font)


def _load_app_icon() -> QIcon:
    icon_path = get_icon_path()
    if not icon_path.exists() and not is_frozen_app():
        try:
            generate_app_icon(icon_path)
        except Exception:  # noqa: BLE001
            return QIcon()
    return QIcon(str(icon_path)) if icon_path.exists() else QIcon()


def _handle_shortcut_flags(args: list[str]) -> int | None:
    """Handle headless shortcut management flags for portable .exe / .bat scripts."""
    if "--install-shortcut-desktop" in args:
        install_start_menu_shortcut(desktop=True)
        return 0
    if "--install-shortcut" in args:
        install_start_menu_shortcut(desktop=False)
        return 0
    if "--uninstall-shortcut" in args:
        uninstall_start_menu_shortcut()
        return 0
    return None


def main(argv: list[str] | None = None) -> int:
    """Launch the VisioSlim PyQt5 desktop application (or handle shortcut flags headlessly)."""
    args = list(sys.argv[1:] if argv is None else argv)

    shortcut_rc = _handle_shortcut_flags(args)
    if shortcut_rc is not None:
        return shortcut_rc

    _set_windows_app_id()

    # Configure High-DPI scaling before creating QApplication
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    if hasattr(QApplication, "setHighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    app = QApplication([sys.argv[0], *args])
    app.setStyle("Fusion")
    app.setApplicationName("VisioSlim")
    _configure_app_font(app)
    app.setStyleSheet(APP_QSS)

    icon = _load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    initial_file: str | None = None
    for candidate in args:
        if not candidate.startswith("-") and candidate.lower().endswith(".vsdx") and Path(candidate).is_file():
            initial_file = candidate
            break

    window = MainWindow(initial_file=initial_file)
    if not icon.isNull():
        window.setWindowIcon(icon)
    window.show()
    return int(app.exec_())


if __name__ == "__main__":
    raise SystemExit(main())
