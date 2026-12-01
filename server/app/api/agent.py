"""교사 PC 프로그램 자동 업데이트(docs/TOOLBAR_PLAN.md 5장, T5).

GitHub Actions가 main 병합 때 exe를 만들어 GitHub Releases에 올리고, 서버의 deploy/fetch-agent.sh가
10분마다 받아 AGENT_DIR에 둔다(SHA-256 확인 후). 이 API는 그 파일을 그대로 알려 주고 내려준다.
학교 PC가 GitHub에 못 닿아도 이 서버에만 닿으면 업데이트된다.

- 공개: 저장소가 공개라 exe도 이미 공개다. 첫 설치 때 등록 전에도 받을 수 있어야 한다.
- latest.json: {"build": 정수, "version": "0.4.N", "sha256": "...", "size": 바이트, "commit": "..."}
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.errors import ApiError

router = APIRouter(prefix="/agent", tags=["교사 PC 프로그램"])

EXE_NAME = "CatchTeacher.exe"
_SHA = re.compile(r"^[0-9a-f]{64}$")


class AgentLatest(BaseModel):
    build: int
    version: str
    sha256: str
    size: int
    url: str
    updated_at: datetime | None = None  # 서버가 이 빌드를 받아 둔 시각(다운로드 페이지에 '올라온 날'로 보인다)


def read_latest(settings: Settings) -> AgentLatest | None:
    """latest.json과 exe가 함께 있고 크기가 맞을 때만 최신판으로 본다(받는 도중이면 없음)."""
    folder = settings.agent_dir
    try:
        meta = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
        st = (folder / EXE_NAME).stat()
        size = st.st_size
        build, sha = int(meta["build"]), str(meta["sha256"]).lower()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if build <= 0 or not _SHA.match(sha) or size != int(meta.get("size", size)):
        return None
    return AgentLatest(build=build, version=str(meta.get("version", f"b{build}")), sha256=sha, size=size, url="/api/agent/download",
                       updated_at=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc))


@router.get("/latest", response_model=AgentLatest, summary="교사 PC 프로그램 최신판 정보")
def latest(settings: Settings = Depends(get_settings)) -> AgentLatest:
    info = read_latest(settings)
    if info is None:
        raise ApiError(404, "agent_unavailable", "아직 내려받을 수 있는 PC 프로그램이 없습니다.")
    return info


@router.get("/download", summary="교사 PC 프로그램(CatchTeacher.exe) 내려받기", response_class=FileResponse)
def download(settings: Settings = Depends(get_settings)) -> FileResponse:
    info = read_latest(settings)
    if info is None:
        raise ApiError(404, "agent_unavailable", "아직 내려받을 수 있는 PC 프로그램이 없습니다.")
    return FileResponse(
        settings.agent_dir / EXE_NAME,
        media_type="application/vnd.microsoft.portable-executable",
        filename=EXE_NAME,
        headers={"Cache-Control": "no-cache", "X-Agent-Build": str(info.build), "X-Agent-Sha256": info.sha256},
    )
