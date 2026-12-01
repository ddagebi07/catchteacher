from PySide6.QtGui import QColor

from catchteacher_agent import theme
from catchteacher_agent.icon import make_icon, render
from catchteacher_agent.state import IconSpec


def px(img, x, y):
    return img.pixelColor(x, y)


def test_fill_colors_come_from_tokens(qapp):
    for color, token in (("blue", "primary"), ("red", "danger"), ("gray", "text-secondary")):
        img = render(IconSpec(color, False, 0), 32)
        assert px(img, 16, 16).name() == theme.LIGHT[token]
        assert px(img, 0, 0).alpha() == 0  # 모서리는 투명(원형)


def test_number_is_drawn_in_center(qapp):
    plain = render(IconSpec("blue", False, 0), 32)
    numbered = render(IconSpec("blue", False, 3), 32)
    white = QColor(theme.LIGHT["on-primary"]).name()
    whites = sum(1 for x in range(8, 24) for y in range(8, 24) if px(numbered, x, y).name() == white)
    assert whites > 5
    assert all(px(plain, x, y).name() != white for x in range(8, 24) for y in range(8, 24))


def test_hollow_has_transparent_center(qapp):
    img = render(IconSpec("gray", True, 0), 32)
    assert px(img, 16, 16).alpha() == 0
    assert px(img, 16, 2).alpha() > 0


def test_icon_has_all_sizes(qapp):
    icon = make_icon(IconSpec("red", False, 12))
    assert len(icon.availableSizes()) >= 5


def test_ico_file(qapp):
    import struct

    import make_ico

    data = make_ico.build_ico()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, len(make_ico.SIZES))
