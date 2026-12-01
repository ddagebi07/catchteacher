"""공지(docs/EBOARD_PLAN.md 5장). 대상: 학교 전체 / 학년 / 학급. 게시 기간이 지나면 칠판에서 자동으로 빠진다.

칠판에는 그 칠판 대상의 '지금 보일 공지' 전체 목록을 보낸다(announcement.changed). 스케줄러가 보이는 목록이
바뀌는 순간(시작·끝 시각)을 찾아 다시 보낸다. 칠판도 ends_at으로 스스로 숨긴다(연결이 잠깐 끊겨도 지난 공지를 안 보임).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app import clock
from app.db import queue_event
from app.errors import ApiError
from app.models import Announcement, Classroom
from app.services import events


def to_dict(a: Announcement) -> dict:
    return {
        "id": a.id, "title": a.title, "body": a.body, "author_name": a.author_name,
        "author_teacher_id": a.author_teacher_id,
        "scope": a.scope, "grade": a.grade, "class_no": a.class_no,
        "starts_at": a.starts_at.isoformat(), "ends_at": a.ends_at.isoformat(), "created_at": a.created_at.isoformat(),
    }


def validate_target(
    db: Session, school_id: int, scope: str, grade: int | None, class_no: int | None
) -> tuple[int | None, int | None]:
    if scope == "school":
        return None, None
    if grade is None:
        raise ApiError(400, "wrong_target", "학년을 고르세요.")
    mine = select(Classroom.id).where(Classroom.school_id == school_id, Classroom.grade == grade)
    if scope == "grade":
        if db.scalar(mine.limit(1)) is None:
            raise ApiError(400, "wrong_target", f"{grade}학년 학급이 없습니다.")
        return grade, None
    if class_no is None or db.scalar(mine.where(Classroom.class_no == class_no)) is None:
        raise ApiError(400, "wrong_target", "학급을 다시 고르세요.")
    return grade, class_no


def _for_classroom(room: Classroom):  # noqa: ANN202
    return Announcement.school_id == room.school_id, or_(
        Announcement.scope == "school",
        and_(Announcement.scope == "grade", Announcement.grade == room.grade),
        and_(Announcement.scope == "class", Announcement.grade == room.grade, Announcement.class_no == room.class_no),
    )


def active_for(db: Session, room: Classroom, now: datetime | None = None) -> list[dict]:
    now = now or clock.now()
    rows = db.scalars(select(Announcement).where(
        Announcement.deleted_at.is_(None), Announcement.starts_at <= now, Announcement.ends_at > now, *_for_classroom(room),
    ).order_by(Announcement.starts_at.desc(), Announcement.id.desc())).all()
    return [to_dict(a) for a in rows]


def publish_for_targets(db: Session, school_id: int, scope: str, grade: int | None, class_no: int | None) -> None:
    """대상 칠판마다 지금 보일 목록을 다시 보낸다."""
    q = select(Classroom).where(Classroom.active.is_(True), Classroom.school_id == school_id)
    if scope in ("grade", "class"):
        q = q.where(Classroom.grade == grade)
    if scope == "class":
        q = q.where(Classroom.class_no == class_no)
    for room in db.scalars(q).all():
        queue_event(db, "announcement.changed", {"announcements": active_for(db, room)},
                    events.classroom_boards(room.id))


# 지난번 스케줄러가 본 '지금 보일 공지 id 집합'. 메모리에만 둔다(재시작하면 한 번 다시 보내 손해 없음).
_last_visible: set[int] | None = None


def refresh_due(db: Session) -> int:
    """보이는 공지가 바뀌었으면(시작·만료) 해당 대상 칠판에 다시 보낸다. 스케줄러가 부른다."""
    global _last_visible
    now = clock.now()
    rows = db.execute(select(Announcement.id).where(
        Announcement.deleted_at.is_(None), Announcement.starts_at <= now, Announcement.ends_at > now)).all()
    visible = {r.id for r in rows}
    if _last_visible is None:
        _last_visible = visible
        return 0
    changed = visible ^ _last_visible
    _last_visible = visible
    if not changed:
        return 0
    targets = {(a.school_id, a.scope, a.grade, a.class_no) for a in db.scalars(
        select(Announcement).where(Announcement.id.in_(changed))).all()}
    whole = {t[0] for t in targets if t[1] == "school"}
    targets = {t for t in targets if t[0] not in whole} | {(sid, "school", None, None) for sid in whole}
    for school_id, scope, grade, class_no in targets:
        publish_for_targets(db, school_id, scope, grade, class_no)
    return len(changed)


def reset_cache() -> None:
    global _last_visible
    _last_visible = None
