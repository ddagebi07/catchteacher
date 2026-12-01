"""Qt 스타일시트. 색·크기는 theme.py(= tokens.css)만 쓴다."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from catchteacher_agent import theme


def is_dark() -> bool:
    hints = QGuiApplication.styleHints()
    return hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark


def palette() -> dict[str, str]:
    return theme.DARK if is_dark() else theme.LIGHT


def stylesheet() -> str:
    c = palette()
    px = theme.PX
    font = ", ".join(f'"{f}"' for f in theme.FONT_FAMILIES)
    btn_r = px["radius-button"] // 2  # 데스크톱 팝업은 휴대폰보다 작아 모서리도 절반
    return f"""
* {{ font-family: {font}; color: {c['text']}; font-size: {px['text-sm']}px; }}
#card {{ background: {c['surface']}; border: 1px solid {c['border-strong']}; border-radius: {px['radius-tile']}px; }}
#title {{ color: {c['text-strong']}; font-size: {px['text-md']}px; font-weight: 700; }}
#muted, QLabel[muted="true"] {{ color: {c['text-secondary']}; }}
QProgressBar#alertProgress {{ background: {c['border']}; border: none; border-radius: 1px; min-height: 3px; max-height: 3px; }}
QProgressBar#alertProgress::chunk {{ background: {c['primary']}; border-radius: 1px; }}
#chip {{ background: {c['warning-bg']}; color: {c['warning-fg']}; border-radius: 9px; padding: 1px 8px; font-weight: 600; }}
#tabs {{ background: {c['surface-raised']}; border-radius: {btn_r + 2}px; }}
QPushButton[tab="true"] {{ background: transparent; border: none; border-radius: {btn_r}px; padding: 6px 0; font-weight: 600; color: {c['text-secondary']}; }}
QPushButton[tab="true"]:checked {{ background: {c['surface']}; color: {c['text-strong']}; }}
QPushButton {{ background: {c['surface-raised']}; border: 1px solid {c['border']}; border-radius: {btn_r}px; padding: 8px 10px; color: {c['text-strong']}; font-weight: 600; }}
QPushButton:hover {{ border-color: {c['border-strong']}; }}
QPushButton:disabled {{ color: {c['text-secondary']}; }}
QPushButton[mode="present"]:checked {{ background: {c['primary']}; border-color: {c['primary']}; color: {c['on-primary']}; }}
QPushButton[mode="dnd"]:checked {{ background: {c['danger']}; border-color: {c['danger']}; color: {c['on-primary']}; }}
QPushButton[mode="away"]:checked {{ background: {c['text-secondary']}; border-color: {c['text-secondary']}; color: {c['on-primary']}; }}
QPushButton[kind="primary"] {{ background: {c['primary']}; border-color: {c['primary']}; color: {c['on-primary']}; }}
QPushButton[kind="danger"] {{ color: {c['danger']}; }}
QPushButton[kind="link"] {{ background: transparent; border: none; color: {c['primary-text']}; padding: 4px; }}
QLineEdit {{ background: {c['surface-raised']}; border: 1px solid {c['border']}; border-radius: {px['radius-input'] // 2}px; padding: 7px 8px; color: {c['text-strong']}; }}
#callCard {{ background: {c['surface-raised']}; border-radius: {px['radius-input']}px; }}
#callCard[kind="alert"] {{ background: {c['surface']}; }}
#bigNum {{ color: {c['text-strong']}; font-size: {px['text-xl']}px; font-weight: 700; }}
#error {{ background: {c['danger-tint']}; color: {c['danger']}; border-radius: {px['radius-input'] // 2}px; padding: 6px 8px; }}
#codeInput {{ font-size: {px['text-xl']}px; font-weight: 700; letter-spacing: 2px; }}
#missRow {{ border-bottom: 1px solid {c['border']}; }}
QCheckBox {{ spacing: 8px; }}
QScrollArea, #page {{ background: transparent; border: none; }}
"""
