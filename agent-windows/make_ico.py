"""exe 아이콘(.ico) 만들기: 트레이와 같은 청색 원. PNG 항목을 넣은 ICO(Windows Vista 이후 지원)."""

from __future__ import annotations

import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from catchteacher_agent.icon import render  # noqa: E402
from catchteacher_agent.state import IconSpec  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(size: int) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    render(IconSpec("blue", False, 0), size).save(buf, "PNG")
    return bytes(buf.data())


def build_ico() -> bytes:
    images = [png_bytes(s) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, data = b"", b""
    for size, png in zip(SIZES, images):
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return header + entries + data


def main(out: str) -> int:
    _app = QGuiApplication.instance() or QGuiApplication([])
    with open(out, "wb") as f:
        f.write(build_ico())
    print(f"생성: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "build/app.ico"))
