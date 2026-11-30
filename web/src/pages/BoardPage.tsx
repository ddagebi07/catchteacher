import { useCallback, useEffect, useState } from "react";
import { useLive, type LiveEvent } from "../api/live";
import { CATEGORY_LABEL } from "../api/types";
import { ConnBanner, elapsed, useClock } from "../components/common";
import { SeatMap } from "../components/SeatMap";
import { chime, tryUnlock } from "../components/sound";
import "./board.css";

// 교무실 공용 화면(StanbyME 등, PLAN 6.0.1 /board): 표시 전용, 큰 글씨. 호출이 오면 크게 띄우고 알림음.
export function BoardPage() {
  const [soundOk, setSoundOk] = useState<boolean | null>(null);
  const [flash, setFlash] = useState(false);
  const onEvent = useCallback((e: LiveEvent) => {
    if (e.type === "call.alert") {
      chime(3);
      setFlash(true);
      window.setTimeout(() => setFlash(false), 3000);
    }
  }, []);
  const { snap, conn } = useLive(onEvent);
  const now = useClock();

  useEffect(() => {
    tryUnlock().then(setSoundOk);
  }, []);

  const offline = conn === "offline";
  // 연결이 끊기면 오래된 호출 정보는 보여 주지 않는다(PLAN 8, 14).
  const calls = offline ? [] : snap?.calls ?? [];
  const office = snap?.office;
  const seats = (office && snap?.layouts?.[String(office.id)]) || [];

  return (
    <main className={`board-page${flash ? " flash" : ""}`}>
      <header className="board-head">
        <h1>{office?.name ?? "교무실"}</h1>
        <div className="board-clock">{now.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" })}</div>
      </header>
      <ConnBanner conn={conn} />
      {soundOk === false && (
        <button className="btn primary board-unlock" onClick={async () => setSoundOk(await tryUnlock())}>
          🔔 알림음 켜기 (한 번 눌러 주세요)
        </button>
      )}

      {calls.length > 0 ? (
        <section className="board-calls" aria-live="assertive">
          {calls.map((c) => (
            <div key={c.id} className="board-call">
              <div className="board-call-teacher">{c.teacher_name} 선생님</div>
              <div className="board-call-detail">
                학번 {c.student_id} · {CATEGORY_LABEL[c.category]} · {elapsed(c.created_at, now)}
              </div>
            </div>
          ))}
        </section>
      ) : (
        !offline && snap && <SeatMap seats={seats} teachers={snap.teachers ?? []} big />
      )}
    </main>
  );
}
