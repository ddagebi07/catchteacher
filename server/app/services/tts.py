"""교무실 공용 화면 음성 안내를 서버에서 만든다(AWS Polly, 사용자 선택 2026-12-01).

- TTS_ENGINE=polly일 때만 쓴다. 기본값 browser는 화면의 브라우저 음성을 쓴다.
- 자격 증명은 EC2 인스턴스 역할(IMDSv2)에서 boto3가 가져온다. 코드·설정 파일에 키를 두지 않는다.
- Polly에 보내는 글은 "○○ 선생님, 일 공 이 공삼 학생이 복도에 있습니다." 뿐이다(학번 외 개인정보 없음).
  글과 음성은 저장하지 않고 로그에도 남기지 않는다. 같은 글은 메모리에서 잠깐 다시 쓴다(시험 문구 등).
- 실패하면 TtsError. 화면은 브라우저 음성으로 넘어간다.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from app.config import Settings

DIGIT_KO = ["공", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]
CACHE_MAX = 20
TEST_TEXT_ARGS = ("홍길동", "10203")


class TtsError(Exception):
    pass


def student_id_speech(student_id: str) -> str:
    """앞 세 자리는 한 자리씩, 4·5번째는 붙여서(사용자 지정). web/src/components/sound.ts와 같은 규칙."""
    ko = [DIGIT_KO[int(d)] if d.isdigit() else d for d in student_id]
    parts = ko[:3] + (["".join(ko[3:])] if len(ko) > 3 else [])
    return " ".join(p for p in parts if p)


def announcement_text(teacher_name: str, student_id: str | None) -> str:
    who = f"{student_id_speech(student_id)} 학생이" if student_id else "학생이"
    return f"{teacher_name} 선생님, {who} 복도에 있습니다."


_lock = threading.Lock()
_client: Any = None
_client_key: tuple[str, ...] | None = None
_cache: OrderedDict[tuple[str, ...], bytes] = OrderedDict()


def _polly(settings: Settings) -> Any:
    global _client, _client_key
    key = (settings.POLLY_REGION,)
    with _lock:
        if _client is None or _client_key != key:
            import boto3
            from botocore.config import Config

            _client = boto3.client(
                "polly",
                region_name=settings.POLLY_REGION,
                config=Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2}),
            )
            _client_key = key
        return _client


def synthesize(text: str, settings: Settings) -> bytes:
    """mp3 바이트. TTS_ENGINE이 polly가 아니거나 실패하면 TtsError."""
    if settings.TTS_ENGINE != "polly":
        raise TtsError("disabled")
    key = (settings.POLLY_REGION, settings.POLLY_VOICE, settings.POLLY_ENGINE, text)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    try:
        res = _polly(settings).synthesize_speech(
            Text=text,
            TextType="text",
            OutputFormat="mp3",
            SampleRate="24000",
            VoiceId=settings.POLLY_VOICE,
            Engine=settings.POLLY_ENGINE,
            LanguageCode="ko-KR",
        )
        audio = res["AudioStream"].read()
    except Exception as e:  # noqa: BLE001  (자격 증명·네트워크·권한 오류 모두 화면에서 대체)
        raise TtsError(type(e).__name__) from e
    if not audio:
        raise TtsError("empty")
    with _lock:
        _cache[key] = audio
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)
    return audio


def reset() -> None:
    """테스트용."""
    global _client, _client_key
    with _lock:
        _client = None
        _client_key = None
        _cache.clear()
