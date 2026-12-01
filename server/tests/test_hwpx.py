"""학급별 시간표 hwpx → 교사별 시간표 CSV(사용자 지시 2026-12-01). 실제 학교 파일과 같은 구조의 가짜 문서로 시험한다."""

import base64
import csv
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
    head, *rows = csv.reader(io.StringIO(csv_text))
    return ",".join(head), {r[0]: r[1:] for r in rows}


def test_convert_by_teacher_with_homeroom_for_blank():
    r = hwpx.convert(DOC)
    head, g = _grid(r.csv)
    assert head == "선생님,월,화,수,목,금"
    assert r.classes == ["1-1", "1-2"] and r.blank_cells == 2 and not r.warnings
    # 칸마다 학급과 과목(사용자 승인 2026-12-01). 수 2교시는 1-1 창체(담임)
    assert g["가교사"] == ["1(1-1:국어) 2(1-2:국어)", "1(1-2:국어) 2(1-1:국어)", "2(1-1:창체)", "1(1-1:국어)", "1(1-2:국어)"]
    assert g["나교사"] == ["1(1-2:수학) 2(1-1:수학)", "1(1-1:수학) 2(1-2:수학)", "2(1-2:창체)", "", "2(1-2:수학)"]
    assert '"1(1-1, 1-2:영A)"' in r.csv and g["다교사"][3] == "2(1-1:영A)"  # 합반(수 1교시 두 학급)은 한 칸에 두 학급
    assert g["라교사"] == ["", "", "", "1(1-2:과학) 2(1-2:과학)", "1(1-1:과학)"]
    assert r.teachers == 4 and r.names == ["가교사", "나교사", "다교사", "라교사"]


def test_subject_cleaned_and_merged_subjects_joined():
    doc = _hwpx(
        _table("1-1 가교사", [[("영어(A):회화", "가교사"), ("국어", "가교사"), (), (), ()]]),
        _table("1-2 나교사", [[("영어B", "가교사"), (), (), (), ()]]),
    )
    _, g = _grid(hwpx.convert(doc).csv)
    assert g["가교사"][0] == "1(1-1, 1-2:영어 A 회화/영어B)"  # 괄호·쌍점은 칸 문법과 겹치지 않게 바꾼다
    assert g["가교사"][1] == "1(1-1:국어)"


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
    assert [u["name"] for u in body["unknown"]] == ["가교사", "나교사", "다교사", "라교사"]
    # 변환한 CSV는 기존 미리 보기로 확인한다(가짜 이름은 명단에 없어 오류)
    res = bare_client.post("/api/admin/csv/timetable", json={"content": body["csv"], "dry_run": True}, headers=h)
    assert res.status_code == 400 and any("명단에 없습니다" in d for d in res.json()["error"]["details"])
    bad = bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": base64.b64encode(b"zz").decode()}, headers=h)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_hwpx"


def test_names_add_and_link_then_import(world, bare_client):
    """파일의 선생님을 한꺼번에 추가하고, 짧은 이름은 명단의 풀네임과 연결한다(사용자 지시 2026-12-01)."""
    h, office = world["admin"], world["office"].id
    # 명단에 '라교사 존스'가 있고, 파일에는 '라교사'로 적혀 있다
    bare_client.post("/api/admin/teachers", json={"name": "라교사 존스", "office_id": office}, headers=h)
    data = base64.b64encode(DOC).decode()
    unk = {u["name"]: u for u in bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": data}, headers=h).json()["unknown"]}
    assert [s["name"] for s in unk["라교사"]["suggestions"]] == ["라교사 존스"]
    jones = unk["라교사"]["suggestions"][0]["id"]
    r = bare_client.post("/api/admin/csv/timetable/names", headers=h, json={
        "add": [{"name": n, "office_id": office} for n in ("가교사", "나교사", "다교사")],
        "link": [{"name": "라교사", "teacher_id": jones}],
    })
    assert r.json() == {"added": 3, "linked": 1}
    body = bare_client.post("/api/admin/csv/timetable/hwpx", json={"data": data}, headers=h).json()
    assert body["unknown"] == []
    res = bare_client.post("/api/admin/csv/timetable", json={"content": body["csv"], "dry_run": False}, headers=h)
    assert res.status_code == 200, res.json()
    assert "라교사 존스 목 1교시 (1-2 과학)" in res.json()["added"]
    roster = bare_client.get("/api/admin/roster", headers=h).json()["teachers"]
    assert {t["name"]: t["timetable_name"] for t in roster}["라교사 존스"] == "라교사"
    # 같은 시간표 이름을 다른 선생님에게 또 연결할 수 없다
    ga = next(t["id"] for t in roster if t["name"] == "가교사")
    bad = bare_client.post("/api/admin/csv/timetable/names", headers=h, json={"link": [{"name": "라교사", "teacher_id": ga}]})
    assert bad.status_code == 409
    # 이미 있는 이름은 추가할 수 없고, 하나라도 안 되면 아무것도 바뀌지 않는다
    bad = bare_client.post("/api/admin/csv/timetable/names", headers=h,
                           json={"add": [{"name": "새교사", "office_id": office}, {"name": "가교사", "office_id": office}]})
    assert bad.status_code == 409
    assert "새교사" not in {t["name"] for t in bare_client.get("/api/admin/roster", headers=h).json()["teachers"]}
