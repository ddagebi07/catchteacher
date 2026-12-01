// 실시간 상태(PLAN 5.1). SSE로 이벤트를 받고, 이벤트가 오면 snapshot을 다시 읽어 화면을 맞춘다.
// SSE가 열려 있지 않은 동안은 10초마다 snapshot을 부른다(PLAN 9.2 폴링 대체).
// 45초 동안 아무것도 없으면 재연결하고, 재연결 간격은 1, 2, 4, 8, 16, 30초.
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./client";
import type { Snapshot } from "./types";

export type LiveEvent = { type: string; data: any };
export type ConnState = "connecting" | "live" | "polling" | "offline";

const BACKOFF = [1, 2, 4, 8, 16, 30];
const EVENTS = ["presence.changed", "call.created", "call.alert", "call.announce", "call.closed", "layout.changed", "roster.changed", "appointment.changed", "waitlist.changed",
  // 학급 전자칠판(docs/EBOARD_PLAN.md 9장)
  "student_call.alert", "student_call.changed", "announcement.changed", "classroom.phase", "classroom.status"];

export function useLive(onEvent?: (e: LiveEvent) => void, enabled = true) {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [conn, setConn] = useState<ConnState>("connecting");
  const [authError, setAuthError] = useState(false);
  const cb = useRef(onEvent);
  cb.current = onEvent;

  const refresh = useCallback(async () => {
    try {
      setSnap(await get<Snapshot>("/snapshot"));
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        // 기기가 폐기·만료됨: 새로 고쳐 등록 코드 화면(DeviceGate)으로 돌아간다.
        setAuthError(true);
        window.location.reload();
      }
      return false;
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    let es: EventSource | null = null;
    let attempt = 0;
    let lastAt = Date.now();
    let stopped = false;
    let reconnectTimer: number | undefined;
    let refreshTimer: number | undefined;
    let open = false;

    const scheduleRefresh = () => {
      window.clearTimeout(refreshTimer);
      refreshTimer = window.setTimeout(refresh, 150);
    };

    const connect = () => {
      if (stopped) return;
      es?.close();
      es = new EventSource("/api/stream");
      es.addEventListener("open", () => {
        open = true;
        attempt = 0;
        lastAt = Date.now();
        setConn("live");
      });
      es.addEventListener("snapshot", (ev) => {
        lastAt = Date.now();
        setSnap(JSON.parse((ev as MessageEvent).data));
      });
      for (const name of EVENTS) {
        es.addEventListener(name, (ev) => {
          lastAt = Date.now();
          const data = JSON.parse((ev as MessageEvent).data);
          cb.current?.({ type: name, data });
          scheduleRefresh();
        });
      }
      es.addEventListener("error", () => {
        open = false;
        es?.close();
        setConn((c) => (c === "polling" ? c : "offline"));
        const wait = BACKOFF[Math.min(attempt, BACKOFF.length - 1)];
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, wait * 1000);
        // 인증 문제인지 확인
        refresh();
      });
    };

    const poll = window.setInterval(async () => {
      if (open) {
        if (Date.now() - lastAt > 45000) {
          lastAt = Date.now();
          connect();
        }
        return;
      }
      const ok = await refresh();
      setConn(ok ? "polling" : "offline");
    }, 10000);

    connect();
    return () => {
      stopped = true;
      es?.close();
      window.clearInterval(poll);
      window.clearTimeout(reconnectTimer);
      window.clearTimeout(refreshTimer);
    };
  }, [enabled, refresh]);

  return { snap, conn, authError, refresh };
}
