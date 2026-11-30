"""M0 시험용 작은 서버. 표준 라이브러리만 쓴다(설치 불필요).

제공하는 것
  /            안내
  /sse.html    학교 Wi-Fi에서 SSE 연결 유지 시험(끊김 횟수, 최대 간격)
  /qr.html     복도 단말기 카메라 QR 읽기 시험과 Stucare QR "형식" 확인
  /board.html  스탠바이미(교무실 표시) 시험: 자동 소리, SSE·폴링 유지, 쿠키 유지, 장시간 표시
  /stream      SSE: 5초마다 tick, --alert-every 초마다 alert 이벤트, 20초마다 keepalive 주석 줄
  /snapshot    폴링 대체용 JSON(SSE가 끊길 때 /board가 10초마다 부른다. PLAN 9.2)
  /cookie      첫 방문 시각을 쿠키(180일)에 넣고 돌려준다. 재부팅 뒤 같은 값이면 쿠키가 유지된 것

QR 페이지는 읽은 값을 서버로 보내지 않는다. 이 서버도 QR 관련 요청을 받지 않는다.
접속 기록에는 경로만 남고 쿼리 문자열은 지운다.

실행
  python3 probe_server.py --port 8080
  HTTPS로 시험하려면: --cert fullchain.pem --key privkey.pem  (또는 Caddy 뒤에 둔다)

복도 단말기(Toss Front 2)에서 카메라를 쓰려면 보안 컨텍스트가 필요하다.
개발 PC에 USB로 연결했다면  adb reverse tcp:8080 tcp:8080  후 단말기에서
http://localhost:8080/qr.html 을 열면 된다.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import ssl
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).parent / "static"
TICK_S = 5
KEEPALIVE_S = 20
ALERT_EVERY_S = 60
STARTED = time.monotonic()
COOKIE_NAME = "tc_m0_first_seen"


class Handler(BaseHTTPRequestHandler):
    server_version = "tc-m0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: ANN002
        # 쿼리 문자열을 남기지 않는다.
        path = self.path.split("?", 1)[0]
        sys.stderr.write(
            f"{datetime.now():%H:%M:%S} {self.client_address[0]} {self.command} {path} "
            f"{args[1] if len(args) > 1 else ''}\n"
        )

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/stream":
            return self._stream()
        if path == "/snapshot":
            return self._json(self._snapshot())
        if path == "/cookie":
            return self._cookie()
        if path == "/":
            path = "/index.html"
        target = (STATIC / path.lstrip("/")).resolve()
        if STATIC.resolve() not in target.parents or not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 카메라는 이 페이지에서만. 외부로 요청을 보내지 못하게 한다.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob: data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    @staticmethod
    def _alert_seq() -> int:
        return int((time.monotonic() - STARTED) // ALERT_EVERY_S)

    def _snapshot(self) -> dict:
        return {"server": self._now(), "alert_seq": self._alert_seq()}

    def _json(self, obj: dict, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _cookie(self) -> None:
        first_seen = None
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME and v.isdigit():
                first_seen = int(v)
        headers = {}
        is_new = first_seen is None
        if is_new:
            first_seen = int(time.time())
            secure = "; Secure" if isinstance(self.connection, ssl.SSLSocket) else ""
            headers["Set-Cookie"] = (
                f"{COOKIE_NAME}={first_seen}; Max-Age={180 * 86400}; Path=/; HttpOnly; SameSite=Lax{secure}"
            )
        self._json({"first_seen": first_seen, "new": is_new}, headers)

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        seq = 0
        last_keepalive = time.monotonic()
        last_alert = self._alert_seq()
        try:
            while True:
                seq += 1
                now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                self.wfile.write(f"event: tick\ndata: {{\"seq\": {seq}, \"server\": \"{now}\"}}\n\n".encode())
                self.wfile.flush()
                for _ in range(TICK_S * 10):
                    time.sleep(0.1)
                    a = self._alert_seq()
                    if a != last_alert:
                        last_alert = a
                        self.wfile.write(
                            f"event: alert\ndata: {{\"alert_seq\": {a}, \"server\": \"{self._now()}\"}}\n\n".encode()
                        )
                        self.wfile.flush()
                    if time.monotonic() - last_keepalive >= KEEPALIVE_S:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_keepalive = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError, OSError):
            return


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--cert")
    ap.add_argument("--key")
    ap.add_argument("--alert-every", type=int, default=60, help="시험 호출(alert) 간격, 초")
    args = ap.parse_args()
    global ALERT_EVERY_S
    ALERT_EVERY_S = max(5, args.alert_every)

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    scheme = "http"
    if args.cert and args.key:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert, args.key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
    print(f"M0 시험 서버: {scheme}://{args.host}:{args.port}/  (Ctrl+C로 종료)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
