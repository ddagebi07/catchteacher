"""화면 상태. 서버(또는 T0 시험 모드)가 준 값을 아이콘·팝업이 쓸 모양으로 바꾸는 순수 함수만 둔다.

판정은 서버가 한다(CLAUDE.md). 여기서는 서버의 status·call_mode·callable을 색으로 옮길 뿐이다.
Linux에서도 테스트한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

Status = Literal["PRESENT", "IN_CLASS", "AWAY"]
CallMode = Literal["FREE", "DND"]
IconColor = Literal["blue", "red", "gray"]

# 학생이 기다리다 끝난 호출 중 선생님이 응답하지 못한 것. DECLINED(어려움)는 응답이므로 넣지 않는다.
MISSED_STATUSES = frozenset({"EXPIRED", "CANCELLED", "UNAVAILABLE"})

CATEGORY_LABEL = {"question": "질문", "consult": "상담", "submit": "제출", "etc": "기타"}
STATUS_LABEL = {"PRESENT": "재실", "IN_CLASS": "수업 중", "AWAY": "부재"}


@dataclass(frozen=True)
class CallItem:
    id: str
    student_id: str
    category: str
    status: str
    created_at: datetime
    expires_at: datetime
    auth_method: str = "manual"
    label: str = ""  # 학교가 정한 용건 이름(서버의 category_label)
    responded: bool = False  # 이 선생님이 응답했는가(responded_at이 있고 상태가 응답 종류)

    @property
    def category_label(self) -> str:
        return self.label or CATEGORY_LABEL.get(self.category, "기타")

    @property
    def is_pending(self) -> bool:
        return self.status == "PENDING"

    @property
    def is_missed(self) -> bool:
        return self.status in MISSED_STATUSES and not self.responded


@dataclass(frozen=True)
class WaitItem:
    """돌아오면 불러 달라고 학번을 남긴 학생(복도 단말기)."""

    id: int
    student_id: str
    created_at: datetime


@dataclass(frozen=True)
class ViewState:
    connected: bool
    status: Status = "AWAY"
    call_mode: CallMode = "FREE"
    callable: bool = False
    note: str = ""
    class_place: str = ""  # 수업 중일 때 수업하는 곳(예: 1-1). 서버가 시간표로 정한다
    waitlist: tuple[WaitItem, ...] = ()
    calls: tuple[CallItem, ...] = ()
    seen_missed: frozenset[str] = field(default_factory=frozenset)

    @property
    def pending(self) -> list[CallItem]:
        return sorted((c for c in self.calls if c.is_pending), key=lambda c: c.created_at)

    @property
    def missed(self) -> list[CallItem]:
        return sorted((c for c in self.calls if c.is_missed), key=lambda c: c.created_at, reverse=True)

    @property
    def unseen_missed(self) -> list[CallItem]:
        return [c for c in self.missed if c.id not in self.seen_missed]


@dataclass(frozen=True)
class IconSpec:
    color: IconColor
    hollow: bool  # 서버 연결 끊김: 테두리만 있는 빈 원
    count: int  # 0이면 숫자 없음


def status_label(st: ViewState) -> str:
    """재실/수업 중/부재. 수업 장소를 알면 '1-1 수업 중'."""
    if st.status == "IN_CLASS" and st.class_place:
        return f"{st.class_place} 수업 중"
    return STATUS_LABEL[st.status]


def icon_color(st: ViewState) -> IconColor:
    """청: 재실·호출 가능 / 적: 재실이지만 호출 불가(방해금지, 수업 중) / 회: 부재."""
    if st.status == "AWAY":
        return "gray"
    if st.status == "PRESENT" and st.callable:
        return "blue"
    return "red"


def badge_count(st: ViewState) -> int:
    """동그라미 안 숫자: 대기 호출 + 확인 안 한 부재중 + 미리 줄 선 학생. 줄 선 학생은 '확인'을 누를 때까지 빠지지 않는다."""
    return len(st.pending) + len(st.unseen_missed) + len(st.waitlist)


def icon_spec(st: ViewState) -> IconSpec:
    if not st.connected:
        # 끊긴 동안의 상태·숫자는 현재처럼 보여 주지 않는다(PLAN 14).
        return IconSpec(color="gray", hollow=True, count=0)
    return IconSpec(color=icon_color(st), hollow=False, count=badge_count(st))


def badge_text(count: int) -> str:
    if count <= 0:
        return ""
    return str(count) if count <= 9 else "9+"


def status_line(st: ViewState) -> str:
    """툴팁·팝업 머리에 쓰는 한 줄."""
    if not st.connected:
        return "연결 중입니다 · 잠시만 기다려 주세요"
    if st.status == "AWAY":
        head = "부재"
    elif st.status == "IN_CLASS":
        head = f"{status_label(st)} · 호출 불가"
    elif st.call_mode == "DND":
        head = "재실 · 방해금지"
    elif st.callable:
        head = "재실 · 호출 가능"
    else:
        head = "재실 · 호출 불가"
    extra = []
    if st.pending:
        extra.append(f"대기 호출 {len(st.pending)}건")
    if st.unseen_missed:
        extra.append(f"부재중 {len(st.unseen_missed)}건")
    if st.waitlist:
        extra.append(f"줄선 학생 {len(st.waitlist)}명")
    return " · ".join([head, *extra])


def mask_student(student_id: str) -> str:
    """로그용(PLAN 4.5): 앞 두 자리만."""
    return student_id[:2] + "***" if student_id else ""


# ── 서버 JSON → 화면 상태(T2) ──────────────────────
RESPONDED_STATUSES = frozenset({"ACCEPTED_NOW", "ACCEPTED_LATER", "DECLINED"})


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def call_from_dict(d: dict) -> CallItem:
    return CallItem(
        id=d["id"],
        student_id=d.get("student_id") or "",
        category=d.get("category", "etc"),
        status=d["status"],
        created_at=_dt(d["created_at"]),
        expires_at=_dt(d["expires_at"]),
        auth_method=d.get("auth_method", "manual"),
        label=d.get("category_label") or "",
        responded=d["status"] in RESPONDED_STATUSES,
    )


def apply_teacher(st: ViewState, d: dict) -> ViewState:
    """snapshot의 teacher, presence.changed, PUT 응답(PresenceOut) 모두 받는다."""
    from dataclasses import replace

    return replace(
        st,
        status=d["status"],
        call_mode=d["call_mode"],
        callable=bool(d["callable"]),
        note=d.get("note") or "",
        class_place=(d.get("class_place") or "") if d["status"] == "IN_CLASS" else "",
    )


def wait_from_dict(d: dict) -> WaitItem:
    return WaitItem(id=int(d["id"]), student_id=d.get("student_id") or "", created_at=_dt(d["created_at"]))


def apply_waitlist(st: ViewState, rows: list[dict]) -> ViewState:
    from dataclasses import replace

    return replace(st, waitlist=tuple(sorted((wait_from_dict(r) for r in rows), key=lambda w: w.created_at)))


def apply_call(st: ViewState, d: dict) -> ViewState:
    """call.created / call.closed / 응답 결과: 같은 id면 바꾸고 없으면 더한다."""
    from dataclasses import replace

    c = call_from_dict(d)
    calls = [x for x in st.calls if x.id != c.id]
    return replace(st, calls=tuple(sorted([*calls, c], key=lambda x: x.created_at)))


def from_snapshot(st: ViewState, snap: dict) -> ViewState:
    from dataclasses import replace

    t = snap.get("teacher")
    base = replace(st, connected=True, calls=tuple(call_from_dict(c) for c in snap.get("calls", [])))
    base = apply_waitlist(base, snap.get("waitlist") or [])
    return apply_teacher(base, t) if t else base
