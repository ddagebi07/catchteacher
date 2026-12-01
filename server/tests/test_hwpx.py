"""학급별 시간표 hwpx → 교사별 시간표 CSV(사용자 지시 2026-12-01). 실제 학교 파일과 같은 구조의 가짜 문서로 시험한다."""

import base64
import io
import zipfile

import pytest

from app import hwpx
from app.csvforms import FormError

NS = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'


def _tc(r, c, lines, cs=1):
    ps = "".join(f"<hp:p><hp:run><hp:t>{x}</hp:t></hp:run></hp:p>" for x in lines) or "<hp:p><hp:run/></hp:p>"
    return (f'<hp:tc><hp:subList>{ps}</hp:subList><hp:cellAddr colAddr="{c}" rowAddr="{r}"/>'
            f'<hp:cellSpan colSpan="{cs}" rowSpan="1"/></hp:tc>')


def _table(cls, grid):
    """grid[교시][요일] = (과목, 교사) 또는 (과목,). 학교 문서처럼 화요일 칸은 두 칸을 합쳐 쓴다."""
    rows = [[_tc(0, 0, ["학반 시간표"], 7)], [_tc(1, 0, ["2026 학년도"], 3), _tc(1, 3, [cls], 4)]]
    cols = [1, 2, 4, 5, 6]
    rows.append([_tc(2, 0, [])] + [_tc(2, c, [d + "  "], 2 if c == 2 else 1) for c, d in zip(cols, "월화수목금")])
    for i, per in enumerate(grid, start=1):
        rows.append([_tc(2 + i, 0, [str(i)])] + [_tc(2 + i, c, list(v), 2 if c == 2 else 1) for c, v in zip(cols, per)])
    trs = "".join(f"<hp:tr>{''.join(r)}</hp:tr>" for r in rows)
    return f'<hp:p><hp:run><hp:tbl rowCnt="{len(rows)}" colCnt="7">{trs}</hp:tbl></hp:run></hp:p>'


def _hwpx(*tables):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NS}>{"".join(tables)}</hs:sec>')
    return buf.getvalue()


E = ("창체",)
DOC = _hwpx(
    _table("1-1 가교사", [
        [("국어", "가교사"), ("수학", "나교사"), ("영A", "다교사"), ("국어", "가교사"), ("과학", "라교사")],
        [("수학", "나교사"), ("국어", "가교사"), E, ("영A", "다교사"), ()],
    ]),
    _table("1-2 나교사", [
        [("수학", "나교사"), ("국어", "가교사"), ("영A", "다교사"), ("과학", "라교사"), ("국어", "가교사")],
        [("국어", "가교사"), ("수학", "나교사"), E, ("과학", "라교사"), ("수학", "나교사")],
    ]),
)


def _grid(csv_text):
    lines = csv_text.strip().splitlines()
    return lines[0], {ln.split(",")[0]: ln.split(",")[1:] for ln in lines[1:]}


def test_convert_by_teacher_with_homeroom_for_blank():
    r = hwpx.convert(DOC)
    head, g = _grid(r.csv)
    assert head == "선생님,월,화,수,목,금"
    assert r.classes == ["1-1", "1-2"] and r.blank_cells == 2 and not r.warnings
    assert g["가교사"] == ["1 2", "1 2", "2", "1", "1"]  # 수 2교시는 1-1 창체(담임)
    assert g["나교사"] == ["1 2", "1 2", "2", "", "2"]   # 수 2교시는 1-2 창체(담임)
    assert g["다교사"] == ["", "", "1", "2", ""]          # 합반(수 1교시 두 학급)은 한 번
    assert g["라교사"] == ["", "", "", "1 2", "1"]
    assert r.teachers == 4


def test_blank_cells_ignored_when_option_off():
    _, g = _grid(hwpx.convert(DOC, homeroom_for_blank=False).csv)
    assert g["가교사"][2] == "" and g["나교사"][2] == ""


def test_not_hwpx():
    with pytest.raises(FormError):
        hwpx.convert(b"not a zip")
    with pytest.raises(FormError):
        hwpx.convert(_hwpx())  # 표 없음


def test_api_convert_then_csv_preview(world, bare_client):
    h = world["admin"]
    assert bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": "eA=="}, headers=world["teacher1"]).status_code == 403
    r = bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": base64.b64encode(DOC).decode()}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["classes"] == ["1-1", "1-2"] and body["teachers"] == 4
    # 변환한 CSV는 기존 미리 보기로 확인한다(가짜 이름은 명단에 없어 오류)
    res = bare_client.post("/api/admin/csv/timetable", json={"content": body["csv"], "dry_run": True}, headers=h)
    assert res.status_code == 400 and any("명단에 없습니다" in d for d in res.json()["error"]["details"])
    bad = bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": base64.b64encode(b"zz").decode()}, headers=h)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_hwpx"
