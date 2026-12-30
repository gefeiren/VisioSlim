"""Background QThread workers for non-blocking .vsdx inspection and optimization."""

from __future__ import annotations

import errno
import threading
import zipfile

from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot

from visio_slim.core.models import CancelledError, SlimOptions
from visio_slim.core.pipeline import inspect_vsdx, slim_vsdx


def _classify_exception(exc: Exception) -> tuple[str, str]:
    """Classify runtime errors into concise, actionable messages."""
    if isinstance(exc, PermissionError):
        return (
            "locked",
            "文件正被 Visio 或 OneDrive 占用，请关闭后重试。",
        )
    if isinstance(exc, OSError):
        winerr = getattr(exc, "winerror", None)
        if winerr in (32, 33, 5) or exc.errno in (errno.EACCES, errno.EPERM):
            return (
                "locked",
                "文件被占用或目标目录无写入权限，请关闭 Visio 或更换保存路径后重试。",
            )
    if isinstance(exc, zipfile.BadZipFile):
        return (
            "invalid",
            "无法打开：不是有效的 .vsdx 文件，或文件尚未从云端下载完成。",
        )
    if isinstance(exc, FileNotFoundError):
        return ("invalid", str(exc))
    return ("error", str(exc))


class InspectWorker(QObject):
    """Runs inspect_vsdx off the GUI main thread with cooperative cancellation."""

    progress = pyqtSignal(int, str)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str, str)  # (error_kind, message)
    cancelled = pyqtSignal()

    def __init__(self, source_path: str, cancel_event: threading.Event) -> None:
        super().__init__()
        self._source_path = source_path
        self._cancel_event = cancel_event

    @pyqtSlot()
    def run(self) -> None:
        try:
            report = inspect_vsdx(
                self._source_path,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_event=self._cancel_event,
            )
            self.finished.emit(report)
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            kind, message = _classify_exception(exc)
            self.failed.emit(kind, message)


class SlimWorker(QObject):
    """Runs slim_vsdx off the GUI main thread with cooperative cancellation."""

    progress = pyqtSignal(int, str)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str, str)
    cancelled = pyqtSignal()

    def __init__(
        self,
        source_path: str,
        output_path: str,
        options: SlimOptions,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self._source_path = source_path
        self._output_path = output_path
        self._options = options
        self._cancel_event = cancel_event

    @pyqtSlot()
    def run(self) -> None:
        try:
            result = slim_vsdx(
                source_path=self._source_path,
                output_path=self._output_path,
                options=self._options,
                force_overwrite=False,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_event=self._cancel_event,
            )
            self.finished.emit(result)
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            kind, message = _classify_exception(exc)
            self.failed.emit(kind, message)
