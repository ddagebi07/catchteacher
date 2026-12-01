import { useCallback, useEffect, useRef, useState } from "react";
import { useLive, type LiveEvent } from "../api/live";
import { CATEGORY_LABEL } from "../api/types";
import { ConnBanner, clockText, elapsed, tName, useClock } from "../components/common";
import { SeatMap } from "../components/SeatMap";
import { announce, announcementText, chime, hasKoreanVoice, onKoreanVoice, speak, ttsSupported, tryUnlock, voiceName } from "../components/sound";
import "./board.css";

// 교무실 공용 화면(StanbyME 등, PLAN 6.0.1 /board): 표시 전용, 큰 글씨. 호출이 오면 크게 띄우고 알림음.
export function BoardPage() {
  const [soundOk, setSoundOk] = useState<boolean | null>(null);
  const [flash, setFlash] = useState(false);
  // 호출 하나에 음성 안내는 한 번만(재연결 등으로 같은 이벤트가 다시 와도 읽지 않는다).
  const spoken = useRef(new Set<string>());
  // 서버 음성(AWS Polly)을 쓰는지. snapshot이 알려 준다.
  const serverTts = useRef(false);
  const onEvent = useCallback((e: LiveEvent) => {
    if (e.type === "call.alert") {
      chime(3);
      setFlash(true);
      window.setTimeout(() => setFlash(false), 3000);
    } else if (e.type === "call.announce") {
      // 서버가 정한 시점(예: 1분 안에 응답이 없을 때)에만 온다.
      if (spoken.current.has(e.data.id)) return;
      spoken.current.add(e.data.id);
      chime(1);
      announce(announcementText(e.data), serverTts.current ? `/board/tts/calls/${e.data.id}` : null);
    }
  }, []);
  const [voice, setVoice] = useState<"ok" | "no_korean" | "unsupported" | null>(null);
  useEffect(() => {
    if (!ttsSupported()) setVoice("unsupported");
    else {
      hasKoreanVoice().then((ok) => setVoice(ok ? "ok" : "no_korean"));
      // 음성 목록이 늦게 오는 기기에서 잘못 띄운 안내를 거둔다
      return onKoreanVoice(() => setVoice("ok"));
    }
  }, []);
  const { snap, conn } = useLive(onEvent);
  serverTts.current = snap?.tts_engine === "polly";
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
        {(serverTts.current || (voice && voice !== "unsupported")) && (
          <button className="btn board-test" title={serverTts.current ? "서버 음성(AWS Polly)" : voiceName() ?? undefined} onClick={async () => {
            setSoundOk(await tryUnlock());
            chime(1);
            announce(announcementText({ teacher_name: "홍길동" }), serverTts.current ? "/board/tts/test" : null);
          }}>🔊 음성 시험</button>
        )}
        {voice === "no_korean" && !serverTts.current && (
          <span className="badge warning board-voice-note" title="이 기기에는 한국어 음성이 없어 음성 안내가 어색할 수 있어요. 기기 설정에서 한국어 음성을 설치하거나, 서버 음성을 켜면 해결돼요.">
            한국어 음성 없음
          </span>
        )}
        <div className="board-clock">{clockText(now)}</div>
      </header>
      <ConnBanner conn={conn} />
      {soundOk === false && (
        <button className="btn primary board-unlock" onClick={async () => { setSoundOk(await tryUnlock()); speak("알림음을 켰습니다."); }}>
          🔔 알림음 켜기 (한 번 눌러 주세요)
        </button>
      )}

      {voice === "unsupported" && !serverTts.current && <div className="banner warning">이 브라우저는 음성 안내를 지원하지 않아요. 알림음만 납니다.</div>}
      

      {calls.length > 0 ? (
        <section className={`board-calls n${Math.min(calls.length, 9)}`} aria-live="assertive">
          {calls.map((c) => (
            <div key={c.id} className="board-call">
              <div className="board-call-teacher">{tName(c.teacher_name)}</div>
              <div className="board-call-detail">
                학번 {c.student_id} · {CATEGORY_LABEL[c.category]} · {elapsed(c.created_at, now)}
              </div>
            </div>
          ))}
        </section>
      ) : (
        !offline && snap && <SeatMap seats={seats} teachers={snap.teachers ?? []} big fill />
      )}
    </main>
  );
}
