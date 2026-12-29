"""알림 단계(PLAN 3.3). 2026-12-01 사용자 지시: 교사 PC → 휴대폰 → 교무실 공용 화면.

- 생성 즉시 1단계부터 시도한다. 쓸 수 없는 단계는 `skipped`로 기록하고 바로 다음 단계로 간다.
- 전달하면 `next_escalation_at = now + ESCALATION_STEP_S`. 응답이 없으면 스케줄러가 다음 단계로 넘긴다.
- 이전 단계의 표시는 닫지 않는다. 끝나면 calls.notify_closed가 모든 채널에 call.closed를 보낸다.
- 단계 상태는 DB(calls.level, next_escalation_at)에만 둔다. 재시작해도 이어지고, 조건부 UPDATE로 같은 단계를 두 번 보내지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.db import queue_event
from app.models import Call, Delivery, Teacher
from app.services import events, policy

LEVEL_LAPTOP, LEVEL_PHONE, LEVEL_MONITOR = 1, 2, 3
CHANNEL = {LEVEL_LAPTOP: "laptop", LEVEL_PHONE: "phone", LEVEL_MONITOR: "monitor"}
LAST_LEVEL = LEVEL_MONITOR


@dataclass(frozen=True)
class StepResult:
    level: int  # 마지막으로 시도한 단계
    delivered: bool  # 이번에 어느 단계든 전달했는가


def _available(level: int, teacher: Teacher) -> tuple[bool, str]:
    if level == LEVEL_LAPTOP:
        ok = events.broker.connected(events.teacher_agents(teacher.id))
        return ok, "" if ok else "PC 앱 접속 없음"
    if level == LEVEL_PHONE:
        # 휴대폰 푸시 발송(M6 웹푸시, M7b FCM)은 아직 없다. 생기면 여기서 구독·토큰을 확인한다.
        return False, "휴대폰 알림 미구현"
    ok = events.broker.connected(events.office_displays(teacher.office_id))
    return ok, "" if ok else "교무실 화면 접속 없음"


def _target(level: int, teacher: Teacher) -> events.Target:
    if level == LEVEL_LAPTOP:
        return events.teacher_agents(teacher.id)
    return events.office_displays(teacher.office_id)


def advance(db: Session, settings: Settings, call: Call, teacher: Teacher, start: int, now: datetime) -> StepResult:
    """start 단계부터 쓸 수 있는 첫 단계에 알린다. 호출 객체(call)를 바꾸고 deliveries를 남긴다."""
    from app.services.calls import first_announce_at, to_dict

    settings = policy.for_school(db, settings, call.school_id)
    level = start
    while level <= LAST_LEVEL:
        ok, why = _available(level, teacher)
        db.add(Delivery(call_id=call.id, level=level, channel=CHANNEL[level],
                        result="sent" if ok else "skipped", at=now, detail=why))
        call.level = level
        if level == LEVEL_MONITOR:
            # 교무실 음성 안내는 화면 단계에 왔을 때부터 센다(화면이 늦게 켜져도 읽도록 접속 여부와 관계없이).
            call.next_announce_at = first_announce_at(
                settings, now, teacher_reachable=events.broker.connected(events.teacher_devices(teacher.id))
            )
        if ok:
            call.next_escalation_at = now + timedelta(seconds=settings.ESCALATION_STEP_S) if level < LAST_LEVEL else None
            data = to_dict(call, teacher)
            queue_event(db, "call.alert", data, _target(level, teacher))
            return StepResult(level, True)
        level += 1
    call.next_escalation_at = None
    return StepResult(LAST_LEVEL, False)


def escalate_due(db: Session, settings: Settings) -> int:
    """다음 단계 시각이 지난 대기 호출을 넘긴다. 스케줄러가 1초마다 부른다."""
    now = clock.now()
    rows = db.execute(
        select(Call.id, Call.level, Call.next_escalation_at).where(
            Call.status == "PENDING", Call.next_escalation_at.is_not(None), Call.next_escalation_at <= now
        )
    ).all()
    n = 0
    for cid, level, due in rows:
        # 먼저 차지한 쪽만 진행한다(재시작·중복 실행에도 같은 단계를 두 번 보내지 않음).
        res = db.execute(
            update(Call)
            .where(Call.id == cid, Call.status == "PENDING", Call.level == level, Call.next_escalation_at == due)
            .values(next_escalation_at=None)
        )
        if res.rowcount != 1:
            continue
        call = db.get(Call, cid)
        db.refresh(call)
        teacher = db.get(Teacher, call.teacher_id)
        advance(db, settings, call, teacher, level + 1, now)
        n += 1
    return n
