"""교무실 공용 화면의 서버 음성(AWS Polly, 사용자 선택 2026-12-01). 언제 읽을지는 여전히 call.announce가 정한다.

- 공용 화면(board, office_monitor) 기기만, 자기 교무실 선생님의 호출만.
- TTS_ENGINE=browser면 404 tts_disabled, Polly 실패면 503 tts_failed. 화면은 그때 브라우저 음성으로 읽는다.
- 음성은 저장하지 않는다(no-store).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.auth import DISPLAY_KINDS, Auth, require
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import ApiError
from app.models import Call, Teacher
from app.services import tts

router = APIRouter(prefix="/board", tags=["공용 화면 음성"])
DISPLAY = require(*DISPLAY_KINDS)


def _audio(text: str, settings: Settings) -> Response:
    if settings.TTS_ENGINE != "polly":
        raise ApiError(404, "tts_disabled", "서버 음성을 쓰지 않습니다.")
    try:
        audio = tts.synthesize(text, settings)
    except tts.TtsError as e:
        raise ApiError(503, "tts_failed", "서버 음성을 만들지 못했습니다.") from e
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.get("/tts/test", summary="음성 시험 문구(홍길동 선생님, 일 공 이 공삼 학생이…)", response_class=Response)
def tts_test(_: Auth = Depends(DISPLAY), settings: Settings = Depends(get_settings)) -> Response:
    return _audio(tts.announcement_text(*tts.TEST_TEXT_ARGS), settings)


@router.get("/tts/calls/{call_id}", summary="호출 안내 음성(mp3)", response_class=Response)
def tts_call(
    call_id: str,
    auth: Auth = Depends(DISPLAY),
    db: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    call = db.get(Call, call_id)
    teacher = db.get(Teacher, call.teacher_id) if call else None
    if call is None or teacher is None or teacher.office_id != auth.device.office_id:
        raise ApiError(404, "not_found", "호출을 찾을 수 없습니다.")
    return _audio(tts.announcement_text(teacher.name, call.student_id), settings)
