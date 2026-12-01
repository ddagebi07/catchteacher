"""알림 단계(PLAN 3.3, 13장 호출): 교사 PC → 휴대폰 → 교무실 화면. 2026-12-01 사용자 지시 순서."""

from sqlalchemy import select

from app import clock
from app.db import session_scope
from app.models import Call, Delivery
from app.services.escalation import escalate_due
from tests.test_calls import _drain, _listen, call, present


def _tick(settings):
    with session_scope() as db:
        return escalate_due(db, settings)


def _deliveries(w, cid):
    w["db"].expire_all()
    rows = w["db"].scalars(select(Delivery).where(Delivery.call_id == cid).order_by(Delivery.id)).all()
    return [(d.channel, d.result) for d in rows]


def _agent(w):
    return _listen("teacher_agent", device_id=w["agent_dev"].id, teacher_id=w["t1"].id, office_id=None)


def _board(w):
    return _listen("board", device_id=w["board_dev"].id, teacher_id=None, office_id=w["office"].id)


def test_pc_first_then_board_after_30s(world, bare_client, settings):
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    bloop, bsub = _board(w)
    cid = call(bare_client, w).json()["id"]
    assert _deliveries(w, cid) == [("laptop", "sent")]
    clock.advance(seconds=29)
    assert _tick(settings) == 0
    clock.advance(seconds=1)
    assert _tick(settings) == 1
    # 휴대폰 알림은 아직 없으므로 건너뛰고 교무실 화면
    assert _deliveries(w, cid) == [("laptop", "sent"), ("phone", "skipped"), ("monitor", "sent")]
    clock.advance(seconds=60)
    assert _tick(settings) == 0  # 마지막 단계 뒤에는 더 없음
    assert _drain(aloop, asub) == ["call.created", "call.alert"]
    assert _drain(bloop, bsub) == ["call.alert"]


def test_answer_on_pc_never_reaches_board(world, bare_client, settings):
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    bloop, bsub = _board(w)
    cid = call(bare_client, w).json()["id"]
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    clock.advance(seconds=120)
    assert _tick(settings) == 0
    assert _deliveries(w, cid) == [("laptop", "sent")]
    assert _drain(bloop, bsub) == ["call.closed"]  # 화면에는 알림 없이 닫힘만
    assert _drain(aloop, asub) == ["call.created", "call.alert", "call.closed"]


def test_nothing_connected_all_skipped_and_stays_pending(world, bare_client, settings):
    w = world
    present(bare_client, w["teacher1"])
    r = call(bare_client, w)
    cid = r.json()["id"]
    assert _deliveries(w, cid) == [("laptop", "skipped"), ("phone", "skipped"), ("monitor", "skipped")]
    c = w["db"].get(Call, cid)
    assert c.status == "PENDING" and c.next_escalation_at is None and c.level == 3


def test_no_duplicate_step_after_restart(world, bare_client, settings):
    """같은 기한을 두 번 처리해도(재시작 직후 등) 같은 단계는 한 번만."""
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    bloop, bsub = _board(w)
    cid = call(bare_client, w).json()["id"]
    clock.advance(seconds=45)
    assert _tick(settings) == 1
    assert _tick(settings) == 0
    assert _deliveries(w, cid).count(("monitor", "sent")) == 1
    assert _drain(bloop, bsub) == ["call.alert"]
    _drain(aloop, asub)


def test_board_snapshot_shows_only_calls_at_board_stage(world, bare_client, settings):
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    call(bare_client, w)
    assert bare_client.get("/api/snapshot", headers=w["board"]).json()["calls"] == []
    clock.advance(seconds=45)
    _tick(settings)
    assert len(bare_client.get("/api/snapshot", headers=w["board"]).json()["calls"]) == 1
    _drain(aloop, asub)


def test_board_tts_counts_from_board_stage(world, bare_client, settings):
    from tests.test_desk_note_tts import _tick as tts_tick

    settings.BOARD_TTS_MODE, settings.BOARD_TTS_DELAY_S, settings.BOARD_TTS_REPEAT = "unanswered", 60, 1
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    call(bare_client, w)
    clock.advance(seconds=29)
    assert tts_tick(settings) == 0  # 아직 PC 단계: 교무실에서 읽지 않음
    clock.advance(seconds=1)
    assert _tick(settings) == 1  # 화면 단계
    clock.advance(seconds=59)
    assert tts_tick(settings) == 0
    clock.advance(seconds=1)
    assert tts_tick(settings) == 1
    _drain(aloop, asub)


def test_default_pc_then_board_with_tts_together_after_30s(world, bare_client, settings):
    """사용자 지시: PC 앱에 뜬 호출을 30초 동안 확인하지 않으면 교무실 화면에 TTS와 함께 뜬다(기본 설정)."""
    from tests.test_desk_note_tts import _tick as tts_tick

    assert (settings.ESCALATION_STEP_S, settings.BOARD_TTS_MODE) == (30, "immediate")
    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    bloop, bsub = _board(w)
    call(bare_client, w)
    clock.advance(seconds=29)
    assert _tick(settings) == 0 and tts_tick(settings) == 0  # PC만. 화면도 음성도 아직
    clock.advance(seconds=1)
    assert _tick(settings) == 1  # 화면 단계
    assert tts_tick(settings) == 1  # 화면에 뜨는 그 순간 음성
    clock.advance(seconds=300)
    assert tts_tick(settings) == 0  # 한 번만
    assert _drain(bloop, bsub) == ["call.alert", "call.announce"]  # 화면에는 알림 다음에 음성, 그 전에는 아무것도 없었다
    _drain(aloop, asub)


def test_answer_within_30s_means_no_tts(world, bare_client, settings):
    from tests.test_desk_note_tts import _tick as tts_tick

    w = world
    present(bare_client, w["teacher1"])
    aloop, asub = _agent(w)
    bloop, bsub = _board(w)
    cid = call(bare_client, w).json()["id"]
    clock.advance(seconds=10)
    bare_client.post(f"/api/calls/{cid}/respond", json={"action": "now"}, headers=w["teacher1"])
    clock.advance(seconds=60)
    assert _tick(settings) == 0 and tts_tick(settings) == 0
    assert _drain(bloop, bsub) == ["call.closed"]
    _drain(aloop, asub)
