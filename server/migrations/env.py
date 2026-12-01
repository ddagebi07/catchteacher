"""Alembic 환경. DB 주소는 설정(TC_DB_PATH)에서, 또는 호출자가 넘긴 sqlalchemy.url에서 읽는다."""

from __future__ import annotations

from alembic import context

from app import models  # noqa: F401  모델 등록
from app.db import Base, make_engine

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from app.config import get_settings

    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(_url())
    with engine.connect() as connection:
        # SQLite에서 표를 다시 만드는 batch(CHECK 바꾸기 등)는 다른 표가 그 표를 가리키면 DROP TABLE에서 외래 키로 실패한다.
        # SQLite 문서의 표 고치기 절차대로, 트랜잭션 밖에서 외래 키 검사를 끄고 마이그레이션 뒤 foreign_key_check로
        # 깨진 참조가 없는지 확인한다. 있으면 예외로 전체를 되돌린다. 연결이 끝나면 엔진을 버리므로 설정은 남지 않는다.
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()  # 자동으로 열린 SQLAlchemy 트랜잭션을 닫아야 아래 begin_transaction이 커밋을 맡는다
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
            broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"마이그레이션 뒤 외래 키가 깨졌습니다: {broken[:5]}")
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
