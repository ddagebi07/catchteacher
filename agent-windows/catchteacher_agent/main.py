"""시작점. T0: 시험 모드(서버 연결 없음)."""

from __future__ import annotations

import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from catchteacher_agent import APP_ID, APP_NAME, config


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # 팝업을 닫아도 트레이에 남는다

    folder = config.app_dir()
    log = config.setup_logging(folder)
    lock = QLockFile(str(folder / "agent.lock"))  # 중복 실행 방지(PLAN 7.3)
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_NAME, "이미 실행 중입니다. 작업표시줄 오른쪽 아이콘을 눌러 주세요.")
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.warning(None, APP_NAME, "알림 영역(트레이)을 쓸 수 없는 환경입니다.")
        return 1

    from catchteacher_agent.app import TrayApp
    from catchteacher_agent.demo import DemoBackend

    backend = DemoBackend()
    tray = TrayApp(app, backend)  # noqa: F841 (참조 유지)
    code = app.exec()
    log.info("종료 코드 %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
