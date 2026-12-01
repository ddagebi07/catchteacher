"""시작점. 등록된 토큰이 있으면 서버에 연결하고, 없으면 등록 창을 띄운다.

`--demo`: 서버 없이 시험 모드(T0).
`--self-test 파일`: 화면 없이 빌드 점검 결과(JSON)를 파일에 쓰고 끝낸다(CI에서 컴파일한 exe 확인용).
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from catchteacher_agent import APP_ID, APP_NAME, config, credentials


def self_test(path: str) -> int:
    """컴파일한 exe에서 자격 증명 저장소(keyring)와 HTTPS 라이브러리가 살아 있는지 확인한다."""
    import json

    import httpx

    import os

    from catchteacher_agent import BUILD, VERSION, updater

    result = {
        "version": VERSION,
        "build": BUILD,
        "keyring": credentials.backend_name(),
        "httpx": httpx.__version__,
        "argv0": os.path.abspath(sys.argv[0]),
        "exe_path": str(updater.exe_path() or ""),  # 자동 업데이트가 교체할 파일(컴파일한 exe에서만 값이 있다)
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    return 0


def main() -> int:
    if "--self-test" in sys.argv:
        return self_test(sys.argv[sys.argv.index("--self-test") + 1])
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # 팝업을 닫아도 트레이에 남는다

    folder = config.app_dir()
    log = config.setup_logging(folder)
    lock = QLockFile(str(folder / "agent.lock"))  # 중복 실행 방지(PLAN 7.3)
    # 업데이트로 다시 뜬 경우 이전 프로그램이 끝나기를 기다린다.
    from catchteacher_agent import BUILD, single_instance

    if not single_instance.acquire(lock, folder, BUILD, wait_ms=15000 if "--after-update" in sys.argv else 100):
        QMessageBox.information(None, APP_NAME, "이미 실행 중입니다. 작업표시줄 오른쪽 아이콘을 눌러 주세요.")
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.warning(None, APP_NAME, "알림 영역(트레이)을 쓸 수 없는 환경입니다.")
        return 1

    from catchteacher_agent import updater

    updater.cleanup_old(folder)
    if "--demo" not in sys.argv and config.load(folder).auto_update and updater.apply_at_start(folder):
        log.info("받아 둔 새 버전으로 바꿔 다시 시작")
        lock.unlock()
        return 0

    from catchteacher_agent.app import TrayApp
    from catchteacher_agent.ui.style import stylesheet

    app.setStyleSheet(stylesheet())

    if "--demo" in sys.argv:
        from catchteacher_agent.demo import DemoBackend

        tray = TrayApp(app, DemoBackend())  # noqa: F841 (참조 유지)
        return app.exec()

    from catchteacher_agent.server_backend import ServerBackend
    from catchteacher_agent.ui.pair_dialog import PairDialog

    notice = ""
    while True:
        settings = config.load(folder)
        token = credentials.get_token(settings.server_url)
        if not token:
            dlg = PairDialog(settings.server_url, notice)
            if dlg.exec() != PairDialog.DialogCode.Accepted or dlg.result_reg is None:
                log.info("등록 취소")
                return 0
            reg = dlg.result_reg
            credentials.set_token(reg.server_url, reg.token)
            settings.server_url, settings.teacher_name = reg.server_url, reg.teacher_name
            config.save(settings, folder)
            log.info("등록 완료(선생님 PC)")
            token = reg.token

        backend = ServerBackend(settings.server_url, token, settings.teacher_name)
        tray = TrayApp(app, backend)
        backend.start()
        code = app.exec()
        backend.stop()
        if backend.teacher_name and backend.teacher_name != settings.teacher_name:
            settings.teacher_name = backend.teacher_name
            config.save(settings, folder)
        if code != TrayApp.RESTART:
            return code
        # 등록 해제 또는 서버가 등록을 받지 않음 → 토큰을 지우고 등록 창으로
        credentials.delete_token(settings.server_url)
        notice = tray.exit_notice
        del tray


if __name__ == "__main__":
    sys.exit(main())
