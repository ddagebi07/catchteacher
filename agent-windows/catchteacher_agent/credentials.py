"""기기 토큰 저장(PLAN 7.3): keyring → Windows에서는 자격 증명 관리자. 설정 파일·로그에는 남기지 않는다."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "CatchTeacher"


def get_token(server_url: str) -> str | None:
    try:
        return keyring.get_password(SERVICE, server_url)
    except KeyringError:
        return None


def set_token(server_url: str, token: str) -> None:
    keyring.set_password(SERVICE, server_url, token)


def delete_token(server_url: str) -> None:
    try:
        keyring.delete_password(SERVICE, server_url)
    except (PasswordDeleteError, KeyringError):
        pass


def backend_name() -> str:
    return type(keyring.get_keyring()).__name__
