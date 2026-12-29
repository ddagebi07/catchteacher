"""설정. PLAN 0.2의 가정값은 모두 여기서 환경 변수로 바꿀 수 있다.

비밀값에는 기본값을 두지 않는다(CLAUDE.md). 비밀값이 필요한 단계(M6 웹푸시, M7b FCM)에서
필수 항목을 추가하고, 없으면 시작에 실패하게 한다.
"""

from __future__ import annotations

import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TC_",
        env_file=None,
        extra="ignore",
    )

    # 기본
    DOMAIN: str = Field(..., description="HTTPS 도메인. Origin 검사와 쿠키에 쓴다. 기본값 없음.")
    DB_PATH: Path = Field(..., description="SQLite 파일 경로")
    APP_ORIGINS: list[str] = Field(
        default_factory=list,
        description="교사 앱(Capacitor)의 origin. CORS와 Origin 검사에서 허용한다.",
    )
    WEB_DIST: Path | None = Field(
        default=None, description="빌드한 웹(web/dist) 경로. 주면 서버가 웹 화면도 제공한다(Caddy 없이 시험할 때)."
    )
    AGENT_DIR: Path | None = Field(
        default=None,
        description="교사 PC 프로그램 최신판(latest.json, CatchTeacher.exe)을 두는 폴더. 없으면 DB 파일 옆 agent/. "
        "deploy/fetch-agent.sh가 GitHub Releases에서 받아 채운다.",
    )
    DEV_INSECURE_HTTP: bool = Field(
        default=False,
        description="개발·학교망 시험 전용. HTTP로 접속하고 쿠키에 Secure를 붙이지 않는다. 운영에서 켜지 않는다.",
    )
    TRUSTED_PROXIES: list[str] = Field(
        default_factory=lambda: ["127.0.0.1", "::1"],
        description="X-Forwarded-For를 믿을 프록시(Caddy) 주소",
    )

    # PLAN 0.2. 학교마다 다를 수 있는 값은 관리 화면(/admin/site)에서 덮어쓴다(services/policy.py).
    # 학년 1~3, 반 01~10, 번호 01~30(사용자 지시 2026-12-01, 추후 세밀화 예정)
    # 학번에서 학년·반·번호를 읽으려면 이름 그룹 grade, class, number가 있어야 한다(전자칠판 학생 호출). 학교마다 바꾼다.
    STUDENT_ID_REGEX: str = r"^(?P<grade>[1-3])(?P<class>0[1-9]|10)(?P<number>0[1-9]|[12]\d|30)$"
    WORK_START: str = "08:00"
    WORK_END: str = "17:00"
    HEARTBEAT_INTERVAL_S: int = 30
    HEARTBEAT_TIMEOUT_S: int = 90
    IDLE_AWAY_S: int = 900
    ESCALATION_STEP_S: int = 30  # 교사 PC에서 이 시간 동안 확인이 없으면 교무실 화면+음성(사용자 지시 2026-12-01, 20→30초)
    # 수업 시작 몇 분 전에 교사 PC 앱 팝업으로 장소를 알린다(0이면 끔).
    LUNCH_ASK_AFTER_MIN: int = Field(5, ge=0, le=60)  # 점심에 PC를 이만큼 쓰면 호출 허용을 묻는다(0이면 끔)
    CLASS_NOTICE_LEAD_MIN: int = Field(3, ge=0, le=30)
    CALL_TTL_S: int = 120  # 호출 만료(사용자 지시 2026-12-01, 3분→2분)
    CALL_COOLDOWN_S: int = 180
    CALL_DAILY_LIMIT: int = 10
    # 교무실 공용 화면이 교사·학번을 소리 내어 읽는 조건(사용자 요청 2026-11-30).
    # 음성 시점은 호출이 교무실 화면 단계에 온 때부터 센다(PC 30초 무응답 뒤, PLAN 3.3. PC 앱이 연결돼 있지 않은 선생님은 호출이 오는 즉시). 그 전에는 읽지 않는다.
    # immediate(기본, 사용자 지시 2026-12-01): 화면에 뜨는 순간 한 번 / unreachable: 교사 화면이 연결되지 않았을 때만 / off
    # 1분 뒤 다시 읽는 방식(unanswered, DELAY, REPEAT)은 없앴다(사용자 지시 2026-12-01). 옛 설정 파일에 unanswered가
    # 남아 있어도 서버가 멈추지 않도록 값은 받되 immediate와 같게 본다.
    BOARD_TTS_MODE: Literal["immediate", "unreachable", "off", "unanswered"] = "immediate"
    # 음성 안내를 만드는 곳(사용자 선택 2026-12-01). browser: 화면의 브라우저 음성 / polly: 서버가 AWS Polly로 만든 음성
    # polly는 EC2 인스턴스 역할에 polly:SynthesizeSpeech 권한이 있어야 한다. 실패하면 화면이 브라우저 음성으로 넘어간다.
    TTS_ENGINE: Literal["browser", "polly"] = "browser"
    POLLY_REGION: str = "ap-northeast-2"
    POLLY_VOICE: str = "Seoyeon"
    POLLY_ENGINE: Literal["neural", "standard", "generative"] = "neural"
    TEACHER_PENDING_MAX: int = 5
    SLOT_MINUTES: int = 10
    BOOKING_CLOSE_MIN: int = 30
    STUDENT_ACTIVE_APPT_MAX: int = 3
    AUTH_QR_ENABLED: bool = False
    STUDENT_ALLOWED_CIDRS: list[str] = Field(default_factory=list)
    KIOSK_MANUAL_ID_ENABLED: bool = True

    # 학급 전자칠판(docs/EBOARD_PLAN.md). 칠판은 잠그지 않는다(사용자 지시 2026-12-01).
    STUDENT_CALL_FALLBACK_S: int = Field(60, ge=5, le=600, description="학생 기기에서 응답이 없으면 칠판으로 넘어가는 시간")
    STUDENT_CALL_TTL_S: int = Field(600, ge=60, le=3600, description="학생 호출 만료")
    STUDENT_CALL_PENDING_MAX: int = Field(10, ge=1, le=100, description="교사 한 명이 동시에 진행할 수 있는 학생 호출 수")
    # 학교 이름·서비스 이름·NEIS 교육청/학교 코드·호출 장소는 설정 파일이 아니라 DB(관리 화면)에 둔다(services/site.py).
    # NEIS 오픈 API 키는 비밀값이라 여기(env)에만 두고 기본값이 없다. 없으면 NEIS 기능만 꺼진다.
    NEIS_API_KEY: str | None = None
    NEIS_BASE_URL: str = "https://open.neis.go.kr/hub"

    # 인증 (PLAN 4)
    DEVICE_COOKIE_DAYS: int = 180
    SHARED_SESSION_S: int = 3600
    STUDENT_PERSONAL_DEVICE_MAX: int = 3
    PAIR_CODE_TTL_H: int = 24
    PHONE_CODE_TTL_MIN: int = 10

    # 기록 보관(services/retention.py). 호출·예약은 학교마다 관리 화면에서 바꿀 수 있고 여기는 기본값이다.
    RETENTION_DAYS: int = Field(365, ge=30, le=1095)
    AUDIT_RETENTION_DAYS: int = Field(1095, ge=365, le=3650)

    # 서버 밖 백업(app/offsite.py). 주소는 deploy/backup.sh가 TC_BACKUP_S3_URI로 읽는다.
    BACKUP_S3_REGION: str = "ap-northeast-2"

    # 속도 제한 (PLAN 4.4): 횟수 / 창(초)
    RL_PAIR_FAIL_PER_IP: int = 10
    RL_PAIR_FAIL_WINDOW_S: int = 600
    # 학교 코드는 맞고 이름만 틀린 시도. 등록하는 날 온 교무실이 한 IP에서 쓰므로 코드 실패보다 넉넉하게 둔다.
    RL_PAIR_NAME_PER_IP: int = 60
    RL_STUDENT_REGISTER_PER_IP: int = 30
    RL_STUDENT_REGISTER_WINDOW_S: int = 600
    RL_KIOSK_CALL_PER_MIN: int = 10
    RL_WRITE_PER_DEVICE_PER_MIN: int = 30

    @property
    def agent_dir(self) -> Path:
        return self.AGENT_DIR or self.DB_PATH.parent / "agent"

    @field_validator("STUDENT_ID_REGEX")
    @classmethod
    def _regex_compiles(cls, v: str) -> str:
        re.compile(v)
        return v

    @field_validator("WORK_START", "WORK_END")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("HH:MM 형식이어야 합니다")
        return v

    @field_validator("STUDENT_ALLOWED_CIDRS")
    @classmethod
    def _cidrs(cls, v: list[str]) -> list[str]:
        for c in v:
            ipaddress.ip_network(c, strict=False)
        return v

    @field_validator("DOMAIN")
    @classmethod
    def _domain(cls, v: str) -> str:
        v = v.strip()
        if not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", v):
            raise ValueError("도메인 이름(과 필요하면 :포트)만 적습니다(예: call.example.kr)")
        return v

    @property
    def site_origin(self) -> str:
        return f"{'http' if self.DEV_INSECURE_HTTP else 'https'}://{self.DOMAIN}"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.DB_PATH}"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
