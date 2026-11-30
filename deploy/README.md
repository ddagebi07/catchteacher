# deploy

M7(PLAN 11장)에서 `Caddyfile`, `teachercall.service`, `backup.sh`, `backup.timer`를 만든다. 지금은 `env.example`만 있다.

- uvicorn 워커는 반드시 1개(`--workers 1`).
- AWS 자원 생성, 도메인 변경, 과금이 생기는 작업은 사용자 승인 뒤에만 한다.
