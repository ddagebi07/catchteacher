"""첫 실행 등록 창(PLAN 4.3): 관리자가 /admin/devices에서 만든 '선생님 PC·휴대폰' 코드 8자리를 넣는다.

등록하면 서버가 이 PC를 그 선생님의 teacher_agent로 만들고 토큰을 준다. 토큰은 자격 증명 관리자에 저장한다.
같은 선생님의 이전 PC 등록은 서버가 폐기한다(교사당 PC 1대).
"""

from __future__ import annotations

import os
import platform
import threading
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout

from catchteacher_agent import APP_NAME
from catchteacher_agent.client import ApiClient, ApiError, normalize_server
from catchteacher_agent.ui.widgets import button, label

CODE_LEN = 8


@dataclass(frozen=True)
class Registration:
    server_url: str
    token: str
    teacher_name: str


def device_label() -> str:
    return f"PC {os.environ.get('COMPUTERNAME') or platform.node() or ''}".strip()


def clean_code(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


def register(server_url: str, code: str) -> Registration:
    """네트워크 작업(작업 스레드에서 부른다). 실패하면 ApiError."""
    server_url = normalize_server(server_url)
    api = ApiClient(server_url)
    try:
        res = api.pair(code, device_label())
    finally:
        api.close()
    authed = ApiClient(server_url, res.token)
    try:
        me = authed.me()
    finally:
        authed.close()
    name = (me.get("teacher") or {}).get("name", "")
    return Registration(server_url, res.token, name)


class PairDialog(QDialog):
    _finished = Signal(object, object)  # (Registration, 오류 메시지)

    def __init__(self, server_url: str, notice: str = "") -> None:
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle(f"{APP_NAME} 등록")
        self.setFixedWidth(380)
        self.result_reg: Registration | None = None
        self._finished.connect(self._on_finished)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)
        v.addWidget(label("처음 한 번만 연결해 주세요", "title"))
        if notice:
            n = label(notice)
            n.setObjectName("chip")
            n.setWordWrap(True)
            v.addWidget(n)
        how = label(
            "관리자(교무실 담당)에게 받은 8자리 코드를 아래에 넣고 '연결'을 눌러 주세요. "
            "코드가 없으면 관리자에게 '선생님 PC용 코드'를 부탁하세요.",
            muted=True,
        )
        how.setWordWrap(True)
        v.addWidget(how)
        self.code = QLineEdit()
        self.code.setObjectName("codeInput")
        self.code.setPlaceholderText("예: AB2C3D4E")
        self.code.setMaxLength(12)
        self.code.setMinimumHeight(48)
        self.code.textEdited.connect(self._on_edit)
        self.code.returnPressed.connect(self._submit)
        v.addWidget(self.code)

        self.server = QLineEdit(server_url)
        self.server.setVisible(False)
        self.server_toggle = button("연결 주소 바꾸기 (관리자용)", "link", self._toggle_server)
        v.addWidget(self.server_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.server)

        self.status = label("", muted=True)
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("나중에")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.ok = button("연결", "primary", self._submit)
        self.ok.setEnabled(False)
        row.addWidget(self.ok)
        v.addLayout(row)

    def _toggle_server(self) -> None:
        self.server.setVisible(not self.server.isVisible())

    def _on_edit(self, text: str) -> None:
        cleaned = clean_code(text)
        if cleaned != text:
            self.code.setText(cleaned)
        self.ok.setEnabled(len(cleaned) == CODE_LEN)
        self.status.setText("")
        self.status.setObjectName("")
        self.status.style().polish(self.status)

    def _submit(self) -> None:
        code = clean_code(self.code.text())
        if len(code) != CODE_LEN or not self.ok.isEnabled():
            return
        self.ok.setEnabled(False)
        self.code.setEnabled(False)
        self.status.setText("연결하는 중이에요. 잠시만 기다려 주세요…")
        server = self.server.text()

        def work() -> None:
            try:
                self._finished.emit(register(server, code), None)
            except ApiError as e:
                self._finished.emit(None, e.message)

        threading.Thread(target=work, name="pair", daemon=True).start()

    def _on_finished(self, reg: Registration | None, err: str | None) -> None:
        if reg is not None:
            self.result_reg = reg
            self.accept()
            return
        self.status.setText(err or "연결하지 못했어요. 코드를 다시 확인해 주세요.")
        self.status.setObjectName("error")
        self.status.style().polish(self.status)
        self.code.setEnabled(True)
        self.code.selectAll()
        self.code.setFocus()
        self.ok.setEnabled(len(clean_code(self.code.text())) == CODE_LEN)
