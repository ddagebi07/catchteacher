"""설정 파일과 로그 위치: %APPDATA%\\TeacherCall (PLAN 7.3). 토큰은 여기에 두지 않는다(credentials.py, Windows 자격 증명 관리자)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import date
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


def app_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    d = base / "TeacherCall"
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULT_SERVER = "https://callt.gcflarchive.co.kr"


@dataclass
class Settings:
    sound: bool = True
    later_minutes: int = 5  # "N분 뒤 나가기"에서 마지막에 쓴 분
    auto_update: bool = True  # 서버에서 새 버전을 받아 설치(docs/TOOLBAR_PLAN.md 5장)
    server_url: str = DEFAULT_SERVER
    teacher_name: str = ""  # 등록 결과 표시용(판정에는 쓰지 않음)
    autostart: bool = True  # Windows에 로그인하면 함께 시작(기본 켬, 설정 탭에서 끌 수 있음)
    guide_seen: bool = False  # 처음 켰을 때 사용 안내를 보여 줬는지
    seen_missed_day: str = ""
    seen_missed: list[str] = field(default_factory=list)

    def seen_for_today(self, today: date) -> frozenset[str]:
        return frozenset(self.seen_missed) if self.seen_missed_day == today.isoformat() else frozenset()

    def mark_seen(self, today: date, ids: set[str]) -> None:
        """부재중 확인 기록은 그날 것만 둔다(서버 snapshot도 오늘 호출만 준다)."""
        if self.seen_missed_day != today.isoformat():
            self.seen_missed_day, self.seen_missed = today.isoformat(), []
        self.seen_missed = sorted(set(self.seen_missed) | ids)


def settings_path(folder: Path | None = None) -> Path:
    return (folder or app_dir()) / "agent.json"


def load(folder: Path | None = None) -> Settings:
    try:
        raw = json.loads(settings_path(folder).read_text(encoding="utf-8"))
        known = {k: v for k, v in raw.items() if k in Settings.__dataclass_fields__}
        return Settings(**known)
    except (OSError, ValueError, TypeError):
        return Settings()


def save(s: Settings, folder: Path | None = None) -> None:
    p = settings_path(folder)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def setup_logging(folder: Path | None = None) -> logging.Logger:
    """로그 7일 보관. 토큰·코드·학번 전체는 남기지 않는다(학번은 state.mask_student)."""
    logs = (folder or app_dir()) / "logs"
    logs.mkdir(exist_ok=True)
    h = TimedRotatingFileHandler(logs / "agent.log", when="midnight", backupCount=7, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("catchteacher")
    log.setLevel(logging.INFO)
    if not log.handlers:
        log.addHandler(h)
    return log
