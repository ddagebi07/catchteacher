"""학급별 시간표 hwpx(한글 문서) → 교사별 시간표 CSV(사용자 지시 2026-12-01).

학교에서 쓰는 '학반 시간표' 문서는 학급마다 표가 하나씩 있다.

    학반 시간표
    2026 학년도 | 1-1 담임이름
         | 월        | 화        | …
    1    | 국어 / 김OO | 수학 / 이OO | …     ← 칸 = 과목 줄 + 교사 줄
    …
    5    | 창체      | …                   ← 교사 줄이 없는 칸

- 표마다 머리글 줄(요일 이름이 있는 줄)을 찾고, 그 아래 첫 칸이 숫자인 줄을 교시로 읽는다.
- 칸의 마지막 줄을 교사 이름, 나머지를 과목으로 본다. 줄이 하나뿐이면(창체 등) 교사가 없는 칸이다.
- 교사 없는 칸은 homeroom_for_blank이면 그 학급 담임(표 위 "1-1 이름"의 이름)의 수업으로 본다.
- 같은 교사가 같은 시각에 여러 학급에 있으면(합반) 한 번만 센다.
- 칸마다 수업하는 곳으로 학급 이름과 과목을 함께 적는다(예: 1(1-1:국어) 3(2-5:문학), 합반은 1(1-1, 1-2:국어)).
  화면에 '1-1 수업 중'으로 보이고, 과목은 학급 전자칠판 시간표에 쓴다(사용자 승인 2026-12-01).
  합반에서 과목 이름이 학급마다 다르면 '/'로 잇는다.
- 결과는 csvforms의 시간표 양식(선생님,월,화,수,목,금) 문자열이다. 실제 명단과 맞는지는 기존 CSV 미리 보기가 확인한다.
- 원본 파일은 저장하지 않는다.
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from app.csvforms import DAYS, FormError, slot_text, write

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
MAX_ZIP_BYTES = 20_000_000
MAX_XML_BYTES = 50_000_000
CLASS_RE = re.compile(r"(\d{1,2})\s*-\s*(\d{1,2})(?:\s*반)?\s+(\S.*)")


@dataclass
class HwpxTimetable:
    csv: str
    classes: list[str] = field(default_factory=list)
    teachers: int = 0
    lessons: int = 0
    blank_cells: int = 0
    warnings: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)  # 파일에 나온 선생님 이름(가나다순)


def _class_key(c: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", c)) or (999,)


def _clean_subject(text: str) -> str:
    # CSV 칸 문법의 괄호·쌍점·쉼표와 겹치지 않게 바꾼다.
    s = re.sub(r"[()（）:：]", " ", text).replace(",", "·")
    return " ".join(s.split())[:30]


def _subject(subjects: set[str]) -> str:
    return "/".join(sorted(subjects))[:30]


def _cell_lines(tc: ET.Element) -> list[str]:
    lines = ["".join(t.text or "" for t in p.iter(HP + "t")).strip() for p in tc.iter(HP + "p")]
    return [x for x in lines if x]


def _table_cells(tbl: ET.Element) -> dict[tuple[int, int], list[str]]:
    cells: dict[tuple[int, int], list[str]] = {}
    for tr in tbl.findall(HP + "tr"):
        for tc in tr.findall(HP + "tc"):
            addr = tc.find(HP + "cellAddr")
            if addr is None:
                continue
            cells[(int(addr.get("rowAddr", "0")), int(addr.get("colAddr", "0")))] = _cell_lines(tc)
    return cells


def _day(text: str) -> int | None:
    s = text.replace(" ", "").replace("요일", "")
    return DAYS.index(s) + 1 if len(s) == 1 and s in DAYS else None


def _sections(data: bytes) -> list[bytes]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise FormError(["hwpx 파일이 아닙니다(한글에서 '다른 이름으로 저장 → hwpx'로 저장한 파일을 올려 주세요)"]) from e
    names = sorted(n for n in zf.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n))
    if not names:
        raise FormError(["hwpx 안에서 본문을 찾지 못했습니다"])
    if sum(zf.getinfo(n).file_size for n in names) > MAX_XML_BYTES:
        raise FormError(["hwpx 본문이 너무 큽니다"])
    return [zf.read(n) for n in names]


def convert(data: bytes, homeroom_for_blank: bool = True) -> HwpxTimetable:
    if len(data) > MAX_ZIP_BYTES:
        raise FormError(["파일이 너무 큽니다(20MB까지)"])
    out = HwpxTimetable(csv="")
    # 교사 → 요일 → 교시 번호 → (학급들, 과목들)
    slots: dict[str, dict[int, dict[int, tuple[set[str], set[str]]]]] = {}
    used_days: set[int] = set()
    for xml in _sections(data):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError as e:
            raise FormError(["hwpx 본문을 읽지 못했습니다"]) from e
        for tbl in root.iter(HP + "tbl"):
            _read_table(_table_cells(tbl), out, slots, used_days, homeroom_for_blank)
    if not out.classes:
        raise FormError(["학급 시간표 표를 찾지 못했습니다(요일 머리글과 교시 번호가 있는 표여야 합니다)"])
    days = sorted(used_days | {1, 2, 3, 4, 5})
    rows: list[list[object]] = [["선생님", *[DAYS[d - 1] for d in days]]]
    for name in sorted(slots):
        rows.append([name, *[" ".join(slot_text(n, ", ".join(sorted(places, key=_class_key)), _subject(subjects))
                                      for n, (places, subjects) in sorted(slots[name].get(d, {}).items()))
                             for d in days]])
    out.csv = write(rows)
    out.names = sorted(slots)
    out.teachers = len(slots)
    out.lessons = sum(len(v) for s in slots.values() for v in s.values())
    return out


def _read_table(
    cells: dict[tuple[int, int], list[str]],
    out: HwpxTimetable,
    slots: dict[str, dict[int, dict[int, tuple[set[str], set[str]]]]],
    used_days: set[int],
    homeroom_for_blank: bool,
) -> None:
    # 요일 머리글 줄: 요일 이름 칸이 셋 이상인 첫 줄
    header_row, day_cols = None, {}
    for r in sorted({r for r, _ in cells}):
        found = {c: d for (rr, c), v in cells.items() if rr == r and v and (d := _day(v[0])) is not None}
        if len(found) >= 3:
            header_row, day_cols = r, found
            break
    if header_row is None:
        return
    # 학급 이름과 담임: 머리글 위에서 "1-1 이름" 꼴인 칸
    cls, homeroom = None, None
    for (r, _c), v in sorted(cells.items()):
        if r < header_row and v:
            m = CLASS_RE.fullmatch(" ".join(v).strip())
            if m:
                cls, homeroom = f"{int(m.group(1))}-{int(m.group(2))}", m.group(3).strip()
    label = cls or f"{len(out.classes) + 1}번째 표"
    found_period = False
    for (r, c), v in cells.items():
        if r <= header_row or c not in day_cols or not v:
            continue
        per = cells.get((r, 0), [])
        if not per or not re.fullmatch(r"\d{1,2}(교시)?", per[0]):
            continue
        found_period = True
        n = int(re.match(r"\d+", per[0]).group(0))  # type: ignore[union-attr]
        d = day_cols[c]
        if len(v) >= 2:
            teacher, subject = v[-1], " ".join(v[:-1])
        else:
            subject = v[0]
            out.blank_cells += 1
            if not homeroom_for_blank or not homeroom:
                continue
            teacher = homeroom
        places, subjects = slots.setdefault(teacher, {}).setdefault(d, {}).setdefault(n, (set(), set()))
        if cls:
            places.add(cls)
        subject = _clean_subject(subject)
        if subject:
            subjects.add(subject)
        used_days.add(d)
    if found_period:
        out.classes.append(label)
        if cls is None:
            out.warnings.append(f"{label}: 학급·담임 칸('1-1 이름')을 찾지 못했습니다")
