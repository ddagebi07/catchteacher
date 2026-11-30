"""M0: 교무실 모니터(Raspberry Pi Zero 2 W) 화면·소리 시험.

X 데스크톱 없이 pygame 전체 화면(SDL KMS/DRM)으로 한글을 크게 그리고 알림음을 낸다.
서버와 통신하지 않는다. 결과는 화면과 표준 출력으로 확인한다.

실행(Pi에서, apt의 python3-pygame, fonts-nanum 설치 후):
    SDL_VIDEODRIVER=kmsdrm python3 display_sound_test.py --seconds 60

확인할 것(docs/M0.md 표에 적는다):
  - 화면이 전체 화면으로 뜨는가, 해상도와 드라이버 이름
  - 한글이 깨지지 않는가
  - 시작 직후와 10초마다 나는 알림음이 들리는가(HDMI 또는 3.5mm)
  - 최대 메모리(RSS)가 150MB 이하인가
"""

from __future__ import annotations

import argparse
import array
import glob
import math
import os
import sys
import time

import pygame

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
]

# PLAN 6.0 토큰(어둡게). 모니터 코드는 web/src/theme를 쓸 수 없어 값만 옮긴다.
BG = (0x17, 0x17, 0x1C)
TEXT = (0xFF, 0xFF, 0xFF)
TEXT_SECONDARY = (0x9E, 0x9E, 0xA4)
PRIMARY = (0x34, 0x85, 0xFA)
SUCCESS = (0x16, 0xBB, 0x76)


def find_font() -> str | None:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    found = sorted(glob.glob("/usr/share/fonts/**/Nanum*.ttf", recursive=True))
    return found[0] if found else None


def rss_mb() -> float:
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return float("nan")


def make_beep(freq: int = 880, ms: int = 600) -> pygame.mixer.Sound | None:
    init = pygame.mixer.get_init()
    if not init:
        return None
    rate, size, channels = init
    if abs(size) != 16:
        print(f"[소리] 16비트가 아닌 형식({size})이라 알림음을 만들지 않음")
        return None
    n = int(rate * ms / 1000)
    samples = array.array("h")
    for i in range(n):
        fade = min(1.0, i / (rate * 0.01), (n - i) / (rate * 0.05))
        v = int(12000 * fade * math.sin(2 * math.pi * freq * i / rate))
        samples.extend([v] * channels)
    return pygame.mixer.Sound(buffer=samples.tobytes())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=60, help="자동 종료까지 초(0이면 키 입력까지)")
    ap.add_argument("--windowed", action="store_true", help="개발 PC에서 창 모드로 시험")
    args = ap.parse_args()

    pygame.display.init()
    pygame.font.init()
    audio_ok = True
    try:
        pygame.mixer.init(frequency=44100, size=-16, channels=2)
    except pygame.error as e:
        audio_ok = False
        print(f"[소리] mixer 초기화 실패: {e}")

    flags = 0 if args.windowed else pygame.FULLSCREEN
    size = (1280, 720) if args.windowed else (0, 0)
    screen = pygame.display.set_mode(size, flags)
    pygame.mouse.set_visible(False)
    w, h = screen.get_size()
    driver = pygame.display.get_driver()
    print(f"[화면] 드라이버={driver} 해상도={w}x{h}")

    font_path = find_font()
    if font_path is None:
        print("[글꼴] Nanum 글꼴을 찾지 못함: sudo apt install fonts-nanum")
    else:
        print(f"[글꼴] {font_path}")
    # 해상도에 비례한 크기(PLAN 8: 1280×720 이하에서도 읽히게)
    unit = h / 720
    f_big = pygame.font.Font(font_path, int(96 * unit))
    f_mid = pygame.font.Font(font_path, int(48 * unit))
    f_small = pygame.font.Font(font_path, int(32 * unit))

    beep = make_beep() if audio_ok else None
    if audio_ok and beep is None:
        print("[소리] 알림음 생성 실패")

    start = time.monotonic()
    last_beep = -100.0
    beeps = 0
    peak_rss = rss_mb()
    clock = pygame.time.Clock()
    running = True
    while running:
        for ev in pygame.event.get():
            if ev.type in (pygame.QUIT, pygame.KEYDOWN):
                running = False
        elapsed = time.monotonic() - start
        if args.seconds and elapsed >= args.seconds:
            running = False
        if beep is not None and elapsed - last_beep >= 10:
            beep.play()
            beeps += 1
            last_beep = elapsed

        # 번인 방지 시험: 10초마다 조금 옮긴다.
        shift = int((elapsed // 10) % 4) * int(8 * unit)
        screen.fill(BG)
        lines = [
            (f_mid, "M0 모니터 시험", TEXT_SECONDARY),
            (f_big, "홍길동 선생님 호출", TEXT),
            (f_mid, "학번 12*** · 질문 · 0:42", PRIMARY),
            (f_small, f"재실 7 · 수업 중 3 · 부재 5", SUCCESS),
            (
                f_small,
                f"{w}x{h} {driver}  경과 {int(elapsed)}초  알림음 {beeps}회  "
                f"RSS {rss_mb():.0f}MB",
                TEXT_SECONDARY,
            ),
        ]
        y = int(60 * unit) + shift
        for font, text, color in lines:
            surf = font.render(text, True, color)
            screen.blit(surf, (int(60 * unit) + shift, y))
            y += surf.get_height() + int(24 * unit)
        pygame.display.flip()
        peak_rss = max(peak_rss, rss_mb())
        clock.tick(1)  # PLAN 8: 1초마다만 다시 그린다

    print(f"[결과] 해상도={w}x{h} 드라이버={driver} 알림음={beeps}회 최대RSS={peak_rss:.0f}MB")
    print("[결과] 한글 표시와 소리 여부는 눈과 귀로 확인해 docs/M0.md에 적으세요.")
    pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
