"""SnapTranslate desktop application entrypoint."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app.ui.tray_app import SnapTranslateController

ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance_mutex():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "SnapTranslate_SingleInstance_Mutex")
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return None
    return mutex


def main() -> int:
    mutex = _acquire_single_instance_mutex()
    app = QApplication(sys.argv)
    app.setApplicationName("SnapTranslate")
    app.setQuitOnLastWindowClosed(False)

    if mutex is None:
        QMessageBox.information(
            None,
            "SnapTranslate đang chạy",
            "SnapTranslate đã chạy sẵn ở khay hệ thống (System Tray).\n"
            "Nhấn Alt+X để khoanh vùng dịch nhanh hoặc Alt+W để mở khung dịch trực tiếp.",
        )
        return 0

    controller = SnapTranslateController(app)
    # Keep reference alive for the lifetime of the app
    app._snap_controller = controller  # type: ignore[attr-defined]
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
