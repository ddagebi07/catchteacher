"""web/src/theme/tokens.css → catchteacher_agent/theme.py

트레이 앱의 색·크기는 웹과 같은 토큰을 쓴다(CLAUDE.md, PLAN 6.0). 손으로 옮겨 적지 않고 이 스크립트로 만든다.
사용: python gen_theme.py   (tokens.css를 바꾸면 다시 실행. tests/test_theme.py가 어긋나면 실패한다)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKENS = ROOT.parent / "web" / "src" / "theme" / "tokens.css"
OUT = ROOT / "catchteacher_agent" / "theme.py"

DECL = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")


def _block(css: str, selector: str) -> str:
    i = css.index(selector)
    start = css.index("{", i) + 1
    return css[start : css.index("}", start)]


def parse(css: str) -> tuple[dict[str, str], dict[str, str]]:
    light = dict(DECL.findall(_block(css, ":root {")))
    dark = dict(DECL.findall(_block(css, ':root[data-theme="dark"]')))
    return light, dark


def render(css: str) -> str:
    light, dark = parse(css)
    colors_light = {k: v.strip() for k, v in light.items() if v.strip().startswith(("#", "rgba"))}
    colors_dark = {**colors_light, **{k: v.strip() for k, v in dark.items()}}
    px = {k: int(v.strip()[:-2]) for k, v in light.items() if re.fullmatch(r"\d+px", v.strip())}
    lines = [
        '"""자동 생성 파일. 고치지 말고 gen_theme.py를 실행한다. 원본: web/src/theme/tokens.css"""',
        "",
        f"LIGHT: dict[str, str] = {colors_light!r}",
        f"DARK: dict[str, str] = {colors_dark!r}",
        f"PX: dict[str, int] = {px!r}",
        f"FONT_FAMILIES: list[str] = {[f.strip().strip(chr(34)) for f in light['font'].split(',') if f.strip() not in ('system-ui', 'sans-serif')]!r}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    OUT.write_text(render(TOKENS.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"생성: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
