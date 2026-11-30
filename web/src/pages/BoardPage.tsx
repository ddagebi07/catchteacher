import { useCallback, useEffect, useState } from "react";
import { useLive, type LiveEvent } from "../api/live";
import { CATEGORY_LABEL } from "../api/types";
import { ConnBanner, elapsed, useClock } from "../components/common";
import { SeatMap } from "../components/SeatMap";
import { announcementText, chime, hasKoreanVoice, speak, ttsSupported, tryUnlock } from "../components/sound";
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
    } else if (e.type === "call.announce") {
      // 서버가 정한 시점(예: 1분 안에 응답이 없을 때)에만 온다.
      chime(1);
      window.setTimeout(() => speak(announcementText(e.data)), 900);
    }
  }, []);
  const [voice, setVoice] = useState<"ok" | "no_korean" | "unsupported" | null>(null);
  useEffect(() => {
    if (!ttsSupported()) setVoice("unsupported");
    else hasKoreanVoice().then((ok) => setVoice(ok ? "ok" : "no_korean"));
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
        <div className="board-clock">{now.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul" })}</div>
      </header>
      <ConnBanner conn={conn} />
      {soundOk === false && (
        <button className="btn primary board-unlock" onClick={async () => { setSoundOk(await tryUnlock()); speak("알림음을 켰습니다."); }}>
          🔔 알림음 켜기 (한 번 눌러 주세요)
        </button>
      )}

      {voice === "unsupported" && <div className="banner warning">이 브라우저는 음성 안내를 지원하지 않아요. 알림음만 납니다.</div>}
      {voice === "no_korean" && <div className="banner warning">한국어 음성이 없어 음성 안내가 어색할 수 있어요.</div>}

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
      {voice && voice !== "unsupported" && (
        <button className="btn board-test" onClick={async () => {
          setSoundOk(await tryUnlock());
          chime(1);
          window.setTimeout(() => speak(announcementText({ teacher_name: "홍길동", student_id: "10203", category: "question" })), 900);
        }}>🔊 음성 안내 시험</button>
      )}
    </main>
  );
}
