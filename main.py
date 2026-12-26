"""SnapTranslate desktop application entrypoint with smart single-instance IPC focus."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from app.ui.tray_app import SnapTranslateController

ERROR_ALREADY_EXISTS = 183
_IPC_NAME = "SnapTranslate_SingleInstance_IPC_v2"


def _acquire_single_instance_mutex():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "SnapTranslate_SingleInstance_Mutex")
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return None
    return mutex


def _signal_existing_instance_to_show() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(_IPC_NAME)
    if sock.waitForConnected(400):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    start_minimized = "--minimized" in sys.argv
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ttamZ1.SnapTranslate")
    except Exception:
        pass
    mutex = _acquire_single_instance_mutex()
    app = QApplication(sys.argv)
    app.setApplicationName("SnapTranslate")
    app.setQuitOnLastWindowClosed(False)

    if mutex is None:
        _signal_existing_instance_to_show()
        return 0

    controller = SnapTranslateController(app, start_minimized=start_minimized)

    # Listen for subsequent launches so double-clicking Run_SnapTranslate.vbs brings Dashboard to front
    QLocalServer.removeServer(_IPC_NAME)
    ipc_server = QLocalServer(app)
    if ipc_server.listen(_IPC_NAME):
        def _on_new_conn() -> None:
            conn = ipc_server.nextPendingConnection()
            if conn:
                conn.readAll()
                conn.disconnectFromServer()
            controller.show_main_window()

        ipc_server.newConnection.connect(_on_new_conn)

    app._snap_controller = controller  # type: ignore[attr-defined]
    app._snap_ipc = ipc_server  # type: ignore[attr-defined]
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
