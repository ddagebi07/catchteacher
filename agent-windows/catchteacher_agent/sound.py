"""알림음: 표준 라이브러리로 두 음 차임 WAV를 만들어 설정 폴더에 둔다(외부 음원 파일 없음)."""

from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

RATE = 22050


def chime_wav() -> bytes:
    """E6 → C6 두 음, 각 0.18초, 끝을 부드럽게 줄인다."""
    frames = bytearray()
    for freq in (1318.5, 1046.5):
        n = int(RATE * 0.18)
        for i in range(n):
            env = min(1.0, i / 200) * (1 - i / n) ** 2
            frames += struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * freq * i / RATE)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return buf.getvalue()


def ensure_chime(folder: Path) -> Path:
    path = folder / "chime.wav"
    data = chime_wav()
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    return path
