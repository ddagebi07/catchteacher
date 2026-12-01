"""트레이 아이콘: 청/적/회 원, 가운데 숫자(대기 호출 + 확인 안 한 부재중). PLAN 7.1.

색은 theme.py(= web/src/theme/tokens.css)의 primary, danger, text-secondary를 쓴다.
작업표시줄이 밝든 어둡든 보이도록 채운 원 + 흰 숫자로 그린다.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap

from catchteacher_agent import theme
from catchteacher_agent.state import IconSpec, badge_text

TOKEN_FOR_COLOR = {"blue": "primary", "red": "danger", "gray": "text-secondary"}
SIZES = (16, 20, 24, 32, 40, 48, 64)


def fill_color(spec: IconSpec) -> QColor:
    return QColor(theme.LIGHT[TOKEN_FOR_COLOR[spec.color]])


def render(spec: IconSpec, size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    color = fill_color(spec)
    margin = max(1.0, size / 16)
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    if spec.hollow:
        w = max(1.5, size / 8)
        p.setPen(QPen(color, w))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect.adjusted(w / 2, w / 2, -w / 2, -w / 2))
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(rect)
        text = badge_text(spec.count)
        if text:
            font = QFont(theme.FONT_FAMILIES)
            font.setBold(True)
            font.setPixelSize(max(6, round(size * (0.66 if len(text) == 1 else 0.5))))
            p.setFont(font)
            p.setPen(QColor(theme.LIGHT["on-primary"]))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return img


def make_icon(spec: IconSpec) -> QIcon:
    icon = QIcon()
    for s in SIZES:
        icon.addPixmap(QPixmap.fromImage(render(spec, s)))
    return icon
