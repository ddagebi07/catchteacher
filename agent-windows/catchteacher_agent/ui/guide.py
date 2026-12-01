"""처음 켰을 때와 설정 탭에서 보는 사용 안내. 선생님이 설명서 없이도 쓸 수 있게 쉬운 말로 쓴다(사용자 지시 2026-12-01)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from catchteacher_agent import APP_NAME
from catchteacher_agent.icon import render
from catchteacher_agent.state import IconSpec
from catchteacher_agent.ui.widgets import button, clear_layout, label

# (제목, 본문 문단들, 색 설명 여부)
PAGES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    (
        "학생이 부르면 알려 드려요",
        (
            "학생이 복도 화면에서 선생님을 부르면 이 PC 화면 오른쪽 아래에 작은 알림 창이 떠요.",
            "평소에는 작업표시줄 오른쪽에 작은 동그라미 하나로만 보여서 하시던 일을 방해하지 않아요.",
            "컴퓨터를 켜고 로그인하면 저절로 시작돼요. 따로 할 일은 없고, 설정 탭에서 끌 수도 있어요.",
        ),
        False,
    ),
    (
        "동그라미 색깔은 이런 뜻이에요",
        (),
        True,
    ),
    (
        "호출이 오면 이렇게 하세요",
        (
            "알림 창에서 버튼을 하나 누르면 학생 화면에도 바로 알려져요.",
            "'지금 나감': 바로 가요.",
            "'N분 뒤 나가기': 숫자를 정하고 '나가기'를 누르면 그 시간 뒤에 간다고 알려 줘요.",
            "'어려움': 지금은 어렵다고 알려 줘요.",
            "한참 동안 아무것도 안 누르면 교무실 화면에서 선생님 이름을 불러 줘요.",
        ),
        False,
    ),
    (
        "상태 바꾸기, 줄 선 학생",
        (
            "동그라미를 누르면 작은 창이 열려요.",
            "'상태' 탭: 자리에 있으면 '재실', 호출을 받고 싶지 않으면 '방해금지', 자리를 비우면 '부재'를 눌러요. '시간표대로 되돌리기'를 누르면 수업 시간표에 맞춰 알아서 바뀌어요.",
            "'호출' 탭: 아직 응답하지 않은 호출과, 복도 화면에서 미리 줄 선 학생을 볼 수 있어요. 학생에게 연락했으면 '연락함'을 눌러 주세요.",
            "동그라미 안의 숫자는 아직 확인하지 않은 호출이에요.",
        ),
        False,
    ),
    (
        "동그라미가 안 보이면",
        (
            "작업표시줄 오른쪽 끝의 ^ (숨겨진 아이콘 보기)를 눌러 보세요. 거기에 숨어 있을 수 있어요.",
            "동그라미를 마우스로 끌어서 작업표시줄 쪽으로 옮겨 두면 항상 보여요.",
            "새 버전이 나오면 알아서 업데이트돼요. 설정 탭에서 끌 수 있어요.",
            "이 안내는 설정 탭의 '사용 안내 보기'에서 언제든 다시 볼 수 있어요. 막히면 관리자(교무실 담당)께 물어보세요.",
        ),
        False,
    ),
)

COLOR_ROWS = (
    ("blue", "파랑", "자리에 있고 호출을 받을 수 있어요."),
    ("red", "빨강", "수업 중이거나 방해금지라서 지금은 호출을 받지 않는 때예요."),
    ("gray", "회색", "자리에 없거나(부재), 연결이 잠시 끊긴 때예요."),
)


class GuideDialog(QDialog):
    def __init__(self, first_run: bool = False) -> None:
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle(f"{APP_NAME} 사용 안내")
        self.setFixedSize(400, 400)
        self.index = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        v = QVBoxLayout(card)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(10)
        self.step = label("", muted=True)
        v.addWidget(self.step)
        self.title = label("", "title")
        self.title.setWordWrap(True)
        v.addWidget(self.title)
        self.body_host = QWidget()
        self.body = QVBoxLayout(self.body_host)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        v.addWidget(self.body_host, 1)
        row = QHBoxLayout()
        self.prev = button("이전", None, lambda: self.go(-1))
        self.next = button("다음", "primary", lambda: self.go(1))
        row.addWidget(self.prev)
        row.addStretch(1)
        row.addWidget(self.next)
        v.addLayout(row)
        self._last_label = "시작하기" if first_run else "닫기"
        self.show_page(0)

    def go(self, delta: int) -> None:
        if delta > 0 and self.index == len(PAGES) - 1:
            self.accept()
            return
        self.show_page(self.index + delta)

    def show_page(self, i: int) -> None:
        self.index = max(0, min(len(PAGES) - 1, i))
        title, paragraphs, colors = PAGES[self.index]
        self.step.setText(f"{self.index + 1} / {len(PAGES)}")
        self.title.setText(title)
        clear_layout(self.body)
        if colors:
            for key, name, text in COLOR_ROWS:
                r = QHBoxLayout()
                dot = label("")
                dot.setPixmap(QPixmap.fromImage(render(IconSpec(color=key, hollow=False, count=0), 28)))
                r.addWidget(dot)
                t = label(f"{name}: {text}")
                t.setWordWrap(True)
                r.addWidget(t, 1)
                self.body.addLayout(r)
            hint = label("동그라미 안에 숫자가 있으면 아직 확인하지 않은 호출이에요.", muted=True)
            hint.setWordWrap(True)
            self.body.addWidget(hint)
        for text in paragraphs:
            lb = label(text)
            lb.setWordWrap(True)
            self.body.addWidget(lb)
        self.body.addStretch(1)
        self.prev.setVisible(self.index > 0)
        self.next.setText(self._last_label if self.index == len(PAGES) - 1 else "다음")
