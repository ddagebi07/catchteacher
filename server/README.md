# server

M1에서 만든다(PLAN 1.1, 1.2, 2–5, 10장). Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic Settings, SQLite(WAL).

- uvicorn 워커는 반드시 1개.
- 현재 시각은 `app/clock.py`의 `now()`만 쓴다.
