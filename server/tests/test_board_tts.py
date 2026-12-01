"""공용 화면 서버 음성(AWS Polly, 사용자 선택 2026-12-01). Polly는 가짜 클라이언트로 바꿔 시험한다."""

import io

import pytest
from sqlalchemy import select

from app.models import Office
from app.services import tts
from tests.conftest import make_device
from tests.test_calls import call, present


class FakePolly:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def synthesize_speech(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("AccessDenied")
        return {"AudioStream": io.BytesIO(b"ID3fake-mp3"), "ContentType": "audio/mpeg"}


@pytest.fixture
def polly(monkeypatch, settings):
    tts.reset()
    fake = FakePolly()
    monkeypatch.setattr(settings, "TTS_ENGINE", "polly")
    monkeypatch.setattr(tts, "_polly", lambda s: fake)
    yield fake
    tts.reset()


def test_text_rule_matches_board():
    assert tts.announcement_text("홍길동") == "홍길동 선생님, 학생이 기다리고 있습니다."


def test_disabled_by_default(world, bare_client):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    assert bare_client.get(f"/api/board/tts/calls/{cid}", headers=w["board"]).json()["error"]["code"] == "tts_disabled"
    assert bare_client.get("/api/board/tts/test", headers=w["board"]).status_code == 404  # 음성 시험은 없앴다
    assert bare_client.get("/api/snapshot", headers=world["board"]).json()["tts_engine"] == "browser"


def test_call_audio_for_own_office_only(world, bare_client, polly):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    assert bare_client.get("/api/snapshot", headers=w["board"]).json()["tts_engine"] == "polly"
    r = bare_client.get(f"/api/board/tts/calls/{cid}", headers=w["board"])
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    assert r.headers["cache-control"] == "no-store" and r.content.startswith(b"ID3")
    kw = polly.calls[-1]
    assert kw["Text"] == "예시교사1 선생님, 학생이 기다리고 있습니다."
    assert (kw["VoiceId"], kw["Engine"], kw["OutputFormat"]) == ("Seoyeon", "neural", "mp3")
    # 다른 교무실 공용 화면, 공용 화면이 아닌 기기
    other = w["db"].scalar(select(Office).where(Office.name == "교무실B"))
    board_b, _ = make_device(w["db"], "board", office_id=other.id)
    assert bare_client.get(f"/api/board/tts/calls/{cid}", headers=board_b).status_code == 404
    for h in (w["kiosk"], w["teacher1"], w["admin"]):
        assert bare_client.get(f"/api/board/tts/calls/{cid}", headers=h).status_code == 403
    assert bare_client.get("/api/board/tts/calls/nope", headers=w["board"]).status_code == 404


def test_same_call_audio_is_cached(world, bare_client, polly):
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    for _ in range(3):
        assert bare_client.get(f"/api/board/tts/calls/{cid}", headers=w["board"]).status_code == 200
    assert len(polly.calls) == 1


def test_polly_failure_is_503(world, bare_client, polly):
    polly.fail = True
    w = world
    present(bare_client, w["teacher1"])
    cid = call(bare_client, w).json()["id"]
    r = bare_client.get(f"/api/board/tts/calls/{cid}", headers=w["board"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "tts_failed"
