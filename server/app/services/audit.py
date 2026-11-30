from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app import clock
from app.models import AuditLog


def record(
    db: Session,
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    actor_device_id: int | None = None,
) -> None:
    """감사 기록. detail에는 학번 외 개인정보, 토큰, 코드, note를 넣지 않는다."""
    db.add(
        AuditLog(
            at=clock.now(),
            actor_device_id=actor_device_id,
            action=action,
            target=target,
            detail=detail or {},
        )
    )
