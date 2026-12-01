"""팝업 위치 계산(순수 함수). 아이콘 바로 위에, 화면 밖으로 나가지 않게."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


GAP = 8


def popup_position(anchor: Rect, popup_w: int, popup_h: int, avail: Rect) -> tuple[int, int]:
    """anchor: 트레이 아이콘 영역(알 수 없으면 마우스 위치의 1×1). avail: 작업표시줄을 뺀 화면 영역.

    작업표시줄이 아래면 아이콘 위, 위면 아래, 왼쪽·오른쪽이면 옆에 띄운다.
    """
    if anchor.y >= avail.bottom:  # 작업표시줄 아래(기본)
        x, y = anchor.cx - popup_w // 2, avail.bottom - popup_h - GAP
    elif anchor.bottom <= avail.y:  # 작업표시줄 위
        x, y = anchor.cx - popup_w // 2, avail.y + GAP
    elif anchor.x >= avail.right:  # 오른쪽
        x, y = avail.right - popup_w - GAP, anchor.cy - popup_h // 2
    elif anchor.right <= avail.x:  # 왼쪽
        x, y = avail.x + GAP, anchor.cy - popup_h // 2
    else:  # 아이콘이 화면 안(숨겨진 아이콘 창 등): 아이콘 위쪽
        x, y = anchor.cx - popup_w // 2, anchor.y - popup_h - GAP
    x = min(max(x, avail.x + GAP), avail.right - popup_w - GAP)
    y = min(max(y, avail.y + GAP), avail.bottom - popup_h - GAP)
    return x, y
