"""do-not-disturb removed

Revision ID: f8c3b2a7d641
Revises: e5a1c9d3f726
Create Date: 2026-12-01

방해 금지(호출불가) 상태를 없앴다(사용자 지시 2026-12-01).
- 방해 금지였던 교사는 Free로 돌린다(재실이면 호출할 수 있다).
- 쓰지 않는 즉시 전환(call_overrides)과 주간 설정(call_rules) 행을 지운다.
열과 표는 그대로 둔다(외래 키가 걸린 표를 다시 만들지 않으려고). 여러 번 돌려도 같은 결과다.
"""

from alembic import op

revision = "f8c3b2a7d641"
down_revision = "e5a1c9d3f726"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE presence SET call_mode = 'FREE', call_mode_source = 'default' WHERE call_mode <> 'FREE'")
    op.execute("DELETE FROM call_overrides")
    op.execute("DELETE FROM call_rules")


def downgrade() -> None:
    pass
