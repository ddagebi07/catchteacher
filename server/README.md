# server

Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic Settings, SQLite(WAL). API 구조는 [`docs/API.md`](../docs/API.md).

```
uv sync
export TC_DOMAIN=localhost TC_DB_PATH=./dev.db
uv run python -m app.cli init-db
uv run python -m app.cli import offices ../data-templates/offices.csv --dry-run
uv run uvicorn --factory app.main:create_app --port 8000 --workers 1   # /api/docs
uv run pytest
```

- uvicorn 워커는 반드시 1개.
- 현재 시각은 `app/clock.py`의 `now()`만 쓴다.
- 설정은 모두 `TC_` 환경 변수(`deploy/env.example`). 비밀값 기본값은 없다.

| 파일 | 내용 |
| --- | --- |
| `app/config.py`, `clock.py`, `db.py`, `models.py` | 설정, 시각, DB 연결, 데이터 모델(PLAN 2) |
| `app/schemas.py` | API 요청·응답 형식(PLAN 5) |
| `app/errors.py`, `security.py` | 오류 형식, 토큰·코드 해시 |
| `app/api/` | 경로. `auth.py`가 쿠키·Bearer·Origin·기기 종류 검사 |
| `app/services/` | `devices.py`(등록), `ratelimit.py`, `audit.py`. M2부터 presence·calls·escalation·push |
| `app/importer.py`, `cli.py` | CSV 가져오기, 관리 CLI(PLAN 10) |
| `migrations/` | Alembic |
