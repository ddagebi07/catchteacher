from catchteacher_agent.geometry import GAP, Rect, popup_position

SCREEN = Rect(0, 0, 1920, 1032)  # 아래 작업표시줄 48px


def test_bottom_taskbar_above_icon():
    x, y = popup_position(Rect(1700, 1040, 24, 24), 340, 420, SCREEN)
    assert y + 420 == SCREEN.bottom - GAP
    assert x == 1712 - 170


def test_clamped_to_right_edge():
    x, _ = popup_position(Rect(1900, 1040, 20, 24), 340, 420, SCREEN)
    assert x + 340 == SCREEN.right - GAP


def test_top_taskbar_below():
    _, y = popup_position(Rect(1700, 4, 24, 24), 340, 420, Rect(0, 48, 1920, 1032))
    assert y == 48 + GAP


def test_left_taskbar_beside():
    x, _ = popup_position(Rect(10, 900, 24, 24), 340, 420, Rect(60, 0, 1860, 1080))
    assert x == 60 + GAP


def test_icon_inside_screen_overflow_window():
    x, y = popup_position(Rect(1500, 950, 24, 24), 340, 420, SCREEN)
    assert y + 420 <= 950
