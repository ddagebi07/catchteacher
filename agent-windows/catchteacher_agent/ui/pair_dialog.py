"""첫 실행 등록 창(PLAN 4.3): 선생님 이름과 학교 등록 코드, 또는 관리자가 만든 1회용 코드 8자리를 넣는다.

등록하면 서버가 이 PC를 그 선생님의 teacher_agent로 만들고 토큰을 준다. 토큰은 자격 증명 관리자에 저장한다.
같은 선생님의 이전 PC 등록은 서버가 폐기한다(교사당 PC 1대).
"""

from __future__ import annotations

import os
import platform
import threading
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QPushButton, QVBoxLayout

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


def has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" or "\u3131" <= ch <= "\u318e" for ch in text)


def register(server_url: str, text: str, school_code: str = "", teacher_id: int | None = None) -> Registration:
    """네트워크 작업(작업 스레드에서 부른다). 한글이 있으면 선생님 이름과 학교 등록 코드, 아니면 1회용 코드로 등록한다. 실패하면 ApiError."""
    server_url = normalize_server(server_url)
    api = ApiClient(server_url)
    try:
        if has_hangul(text):
            res = api.pair_by_name(text, school_code, device_label(), teacher_id)
        else:
            res = api.pair(text, device_label())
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
    _choose = Signal(list)  # 같은 이름의 선생님이 여럿일 때 고를 목록

    def __init__(self, server_url: str, notice: str = "") -> None:
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle(f"{APP_NAME} 등록")
        self.setFixedWidth(380)
        self.result_reg: Registration | None = None
        self._finished.connect(self._on_finished)
        self._choose.connect(self._on_choose)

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
            "선생님 이름과 학교 관리자에게 받은 학교 등록 코드를 넣고 '연결'을 눌러 주세요. "
            "1회용 코드를 받았으면 이름 칸에 그 코드만 넣으면 돼요.",
            muted=True,
        )
        how.setWordWrap(True)
        v.addWidget(how)
        self.code = QLineEdit()
        self.code.setObjectName("codeInput")
        self.code.setPlaceholderText("예: 홍길동")
        self.code.setMaxLength(30)
        self.code.setMinimumHeight(48)
        self.code.textEdited.connect(self._on_edit)
        self.code.returnPressed.connect(self._submit)
        v.addWidget(self.code)
        self.school_code = QLineEdit()
        self.school_code.setObjectName("codeInput")
        self.school_code.setPlaceholderText("학교 등록 코드 8자리")
        self.school_code.setMaxLength(9)
        self.school_code.setMinimumHeight(48)
        self.school_code.textEdited.connect(self._on_edit_school)
        self.school_code.returnPressed.connect(self._submit)
        v.addWidget(self.school_code)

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
        if not has_hangul(text):  # 코드 모양이면 공백·기호를 없앤다
            cleaned = clean_code(text)
            if cleaned != text:
                self.code.setText(cleaned)
        # 1회용 코드는 그것만으로 충분하다
        self.school_code.setVisible(not text or has_hangul(text))
        self._refresh()

    def _on_edit_school(self, text: str) -> None:
        cleaned = clean_code(text)
        if cleaned != text:
            self.school_code.setText(cleaned)
        self._refresh()

    def _refresh(self) -> None:
        self.ok.setEnabled(self._ready())
        self.status.setText("")
        self.status.setObjectName("")
        self.status.style().polish(self.status)

    def _ready(self) -> bool:
        text = self.code.text().strip()
        if has_hangul(text):
            return len(text) >= 2 and len(clean_code(self.school_code.text())) == CODE_LEN
        return len(clean_code(text)) == CODE_LEN

    def _submit(self) -> None:
        if not self._ready() or not self.ok.isEnabled():
            return
        self._start(None)

    def _start(self, teacher_id: int | None) -> None:
        text, school_code = self.code.text().strip(), clean_code(self.school_code.text())
        self.ok.setEnabled(False)
        self._enable_inputs(False)
        self.status.setText("연결하는 중이에요. 잠시만 기다려 주세요…")
        server = self.server.text()

        def work() -> None:
            try:
                self._finished.emit(register(server, text, school_code, teacher_id), None)
            except ApiError as e:
                if e.code == "ambiguous_name" and e.extra.get("choices"):
                    self._choose.emit(e.extra["choices"])
                else:
                    self._finished.emit(None, e.message)

        threading.Thread(target=work, name="pair", daemon=True).start()

    def _enable_inputs(self, on: bool) -> None:
        self.code.setEnabled(on)
        self.school_code.setEnabled(on)

    def _on_finished(self, reg: Registration | None, err: str | None) -> None:
        if reg is not None:
            self.result_reg = reg
            self.accept()
            return
        self.status.setText(err or "연결하지 못했어요. 이름이나 코드를 다시 확인해 주세요.")
        self.status.setObjectName("error")
        self.status.style().polish(self.status)
        self._enable_inputs(True)
        self.code.selectAll()
        self.code.setFocus()
        self.ok.setEnabled(self._ready())

    def _on_choose(self, choices: list) -> None:
        """같은 이름의 선생님이 여럿이면 교무실과 함께 보여 주고 고르게 한다."""
        names = [f"{c.get('name', '')} ({c.get('office', '')})" for c in choices]
        picked, ok = QInputDialog.getItem(self, APP_NAME, "같은 이름의 선생님이 여러 분 계세요. 본인을 골라 주세요.", names, 0, False)
        self._enable_inputs(True)
        if not ok:
            self.status.setText("")
            self.ok.setEnabled(self._ready())
            return
        self._start(int(choices[names.index(picked)]["teacher_id"]))
