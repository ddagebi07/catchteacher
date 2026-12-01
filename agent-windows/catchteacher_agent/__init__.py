"""교사 PC 트레이 앱(PLAN 7장, docs/TOOLBAR_PLAN.md)."""

APP_NAME = "선생님 호출"
APP_ID = "CatchTeacher"
from catchteacher_agent.build_info import BUILD  # noqa: E402

VERSION = f"0.4.{BUILD}" if BUILD else "0.4.dev"
