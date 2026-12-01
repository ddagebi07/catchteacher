import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path / "TeacherCall"


_exit_status = 0


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001
    global _exit_status
    _exit_status = int(exitstatus)


def pytest_unconfigure(config):  # noqa: ANN001
    """Qt 객체가 파이썬 종료 때 순서 없이 지워지면 CI에서 가끔 비정상 종료(139)한다. 결과를 다 낸 뒤 Qt를 정리하고 바로 끝낸다."""
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for _ in range(3):
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(_exit_status)
