import { useCallback, useEffect, useState } from "react";
import { ApiError, post, put } from "../api/client";
import { useLive, type LiveEvent } from "../api/live";
import { CATEGORY_LABEL, RESULT_LABEL, type CallInfo, type Me } from "../api/types";
import { ConnBanner, StatusBadge, elapsed, hhmm, useClock } from "../components/common";
import { chime, soundReady, tryUnlock } from "../components/sound";

// 교사 PC 웹(최소 구성): 상태 전환과 쌓인 호출 확인·응답.
export function TeacherPage({ me }: { me: Me }) {
  const [soundOk, setSoundOk] = useState(soundReady());
  const onEvent = useCallback((e: LiveEvent) => {
    if (e.type === "call.created") {
      chime(2);
      document.title = "● 학생 호출 · 교사 호출";
    }
  }, []);
  const { snap, conn, refresh } = useLive(onEvent);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const now = useClock();

  useEffect(() => {
    tryUnlock().then(setSoundOk);
  }, []);

  const pending = (snap?.calls ?? []).filter((c) => c.status === "PENDING");
  const done = (snap?.calls ?? []).filter((c) => c.status !== "PENDING");
  useEffect(() => {
    document.title = pending.length ? `(${pending.length}) 학생 호출 · 교사 호출` : "교사 호출";
  }, [pending.length]);

  // 서버 응답 전에는 바뀐 것으로 보여 주지 않는다(PLAN 3.1.1). 실패하면 알린다.
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "처리하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  const t = snap?.teacher;
  return (
    <main className="page">
      <div className="topbar">
        <h1>{me.teacher?.name} 선생님</h1>
        {t && <StatusBadge t={t} />}
      </div>
      <div className="stack">
        <ConnBanner conn={conn} />
        {!soundOk && (
          <button className="btn block" onClick={async () => setSoundOk(await tryUnlock())}>
            🔔 호출 알림음 켜기
          </button>
        )}
        {err && <div className="banner danger" role="alert">{err}</div>}

        <section className="card stack" aria-label="내 상태">
          <h2>재실</h2>
          <div className="seg" role="group" aria-label="재실 전환">
            <button className="on-success" aria-pressed={t?.status === "PRESENT"} disabled={busy}
              onClick={() => act(() => put("/teacher/presence", { status: "PRESENT" }))}>재실</button>
            <button aria-pressed={t?.status === "AWAY"} disabled={busy}
              onClick={() => act(() => put("/teacher/presence", { status: "AWAY" }))}>부재</button>
          </div>
          <h2>호출 받기</h2>
          <div className="seg" role="group" aria-label="호출 받기 전환">
            <button className="on-success" aria-pressed={t?.call_mode === "FREE"} disabled={busy}
              onClick={() => act(() => put("/teacher/call-mode", { mode: "FREE" }))}>Free</button>
            <button className="on-danger" aria-pressed={t?.call_mode === "DND"} disabled={busy}
              onClick={() => act(() => put("/teacher/call-mode", { mode: "DND" }))}>방해 금지</button>
          </div>
          <p className="muted">
            {t?.callable ? "학생이 지금 호출할 수 있어요." : "학생에게는 호출할 수 없다고 보여요."} 방해 금지로 바꾸면 기다리는 호출은 끝납니다.
          </p>
        </section>

        <section className="card" aria-label="기다리는 호출">
          <h2>기다리는 호출 {pending.length > 0 && <span className="badge danger">{pending.length}</span>}</h2>
          {pending.length === 0 && <p className="muted">기다리는 호출이 없어요.</p>}
          {pending.map((c) => (
            <PendingRow key={c.id} c={c} now={now} busy={busy}
              respond={(action) => act(() => post(`/calls/${c.id}/respond`, { action }))} />
          ))}
        </section>

        <section className="card" aria-label="오늘 지난 호출">
          <h2>오늘 지난 호출</h2>
          {done.length === 0 && <p className="muted">아직 없어요.</p>}
          {done.map((c) => (
            <div key={c.id} className="list-row">
              <span className="chip-icon">{CATEGORY_LABEL[c.category].slice(0, 1)}</span>
              <div style={{ flex: 1 }}>
                <div><b>{c.student_id}</b> · {CATEGORY_LABEL[c.category]}</div>
                <div className="muted">{hhmm(c.created_at)} · {RESULT_LABEL[c.status]}</div>
              </div>
              {c.status === "EXPIRED" && <span className="badge warning">놓침</span>}
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}

function PendingRow({
  c,
  now,
  busy,
  respond,
}: {
  c: CallInfo;
  now: Date;
  busy: boolean;
  respond: (a: "now" | "later" | "decline") => void;
}) {
  return (
    <div className="list-row" style={{ flexWrap: "wrap" }}>
      <span className="chip-icon">{CATEGORY_LABEL[c.category].slice(0, 1)}</span>
      <div style={{ flex: 1, minWidth: 160 }}>
        <div><b>학번 {c.student_id}</b> · {CATEGORY_LABEL[c.category]}</div>
        <div className="muted">{elapsed(c.created_at, now)} 기다리는 중</div>
      </div>
      <div className="row">
        <button className="btn primary" disabled={busy} onClick={() => respond("now")}>지금 나감</button>
        <button className="btn" disabled={busy} onClick={() => respond("later")}>5분 후</button>
        <button className="btn danger" disabled={busy} onClick={() => respond("decline")}>어려움</button>
      </div>
    </div>
  );
}
