"""교사 PC 프로그램 자동 업데이트 API(T5): 받아 둔 최신판을 알려 주고 내려준다."""

from __future__ import annotations

import hashlib
import json


def _publish(settings, build: int, body: bytes = b"MZ fake exe", *, size: int | None = None, sha: str | None = None):
    folder = settings.agent_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "CatchTeacher.exe").write_bytes(body)
    meta = {
        "build": build,
        "version": f"0.4.{build}",
        "sha256": sha or hashlib.sha256(body).hexdigest(),
        "size": len(body) if size is None else size,
        "commit": "abc1234",
    }
    (folder / "latest.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def test_agent_dir_defaults_next_to_db(settings):
    assert settings.agent_dir == settings.DB_PATH.parent / "agent"


def test_latest_missing_is_404(bare_client):
    r = bare_client.get("/api/agent/latest")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "agent_unavailable"
    assert bare_client.get("/api/agent/download").status_code == 404


def test_latest_and_download_without_login(settings, bare_client):
    meta = _publish(settings, 12)
    r = bare_client.get("/api/agent/latest")
    assert r.status_code == 200
    body = r.json()
    assert body.pop("updated_at")  # 받아 둔 시각(다운로드 페이지용)
    assert body == {"build": 12, "version": "0.4.12", "sha256": meta["sha256"], "size": meta["size"], "url": "/api/agent/download"}
    d = bare_client.get("/api/agent/download")
    assert d.status_code == 200
    assert d.content == b"MZ fake exe"
    assert hashlib.sha256(d.content).hexdigest() == meta["sha256"]
    assert d.headers["x-agent-build"] == "12"
    assert "CatchTeacher.exe" in d.headers["content-disposition"]


def test_half_written_or_bad_meta_is_hidden(settings, bare_client):
    _publish(settings, 5, size=999)  # 받는 도중: 크기가 다르다
    assert bare_client.get("/api/agent/latest").status_code == 404
    _publish(settings, 5, sha="not-a-hash")
    assert bare_client.get("/api/agent/latest").status_code == 404
    _publish(settings, 0)
    assert bare_client.get("/api/agent/latest").status_code == 404
