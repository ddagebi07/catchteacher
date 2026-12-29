import { Link, useNavigate } from "react-router";
import { useCallback, useEffect, useState } from "react";
import { ApiError, get, post, put } from "../api/client";
import { useLive, type LiveEvent } from "../api/live";
import { resultLabel, type CallInfo, type Me, type MyPresence } from "../api/types";
import { ConnBanner, StatusBadge, elapsed, hhmm, noteText, tName, useClock } from "../components/common";
import { chime, soundReady, tryUnlock } from "../components/sound";

// 교사 PC 웹(최소 구성): 상태 전환과 쌓인 호출 확인·응답.
export function TeacherPage({ me }: { me: Me }) {
  const navigate = useNavigate();
  const [soundOk, setSoundOk] = useState(soundReady());
  const onEvent = useCallback((e: LiveEvent) => {
    if (e.type === "call.created") {
      chime(2);
      document.title = "● 학생 호출 · 교사 호출";
    }
    if (e.type === "waitlist.changed" && e.data?.count > 0) chime(1);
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
  const waitlist = snap?.waitlist ?? [];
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
  // 재실이 어디서 정해졌는지(시간표·직접)와 직접 바꾼 값이 끝나는 시각. 상태가 바뀔 때마다 다시 읽는다.
  const [pres, setPres] = useState<MyPresence | null>(null);
  useEffect(() => {
    get<MyPresence>("/teacher/presence").then(setPres).catch(() => {});
  }, [snap]);
  const manual = pres?.source === "manual";
  const presenceAct = (status: "AUTO" | "PRESENT" | "AWAY") =>
    act(async () => setPres(await put<MyPresence>("/teacher/presence", { status })));

  return (
    <main className="page">
      <div className="topbar">
        <h1>{tName(me.teacher?.name)}</h1>
        {me.can_admin && <Link className="btn" to="/admin">관리</Link>}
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
            <button aria-pressed={!!pres && !manual} disabled={busy} onClick={() => presenceAct("AUTO")}>시간표대로</button>
            <button className="on-success" aria-pressed={manual && pres?.status === "PRESENT"} disabled={busy}
              onClick={() => presenceAct("PRESENT")}>재실</button>
            <button aria-pressed={manual && pres?.status === "AWAY"} disabled={busy}
              onClick={() => presenceAct("AWAY")}>부재중</button>
          </div>
          {pres && <p className="muted">{presenceHint(pres)}</p>}
          <h2>호출 받기</h2>
          <div className="seg" role="group" aria-label="호출 받기 전환">
            <button className="on-success" aria-pressed={t?.call_mode === "FREE"} disabled={busy}
              onClick={() => act(() => put("/teacher/call-mode", { mode: "FREE" }))}>Free</button>
            <button className="on-danger" aria-pressed={t?.call_mode === "DND"} disabled={busy}
              onClick={() => act(() => put("/teacher/call-mode", { mode: "DND" }))}>방해금지</button>
          </div>
          <p className="muted">
            {t?.callable ? "학생이 지금 호출할 수 있어요." : "학생에게는 호출할 수 없다고 보여요."} 방해금지로 바꾸면 기다리는 호출은 끝납니다.
          </p>
        </section>

        <NoteCard current={t ? noteText(t) : ""} busy={busy}
          save={(text, until) => act(() => put("/teacher/note", { text, until }))} />

        <section className="card" aria-label="기다리는 호출">
          <h2>기다리는 호출 {pending.length > 0 && <span className="badge danger">{pending.length}</span>}</h2>
          {pending.length === 0 && <p className="muted">기다리는 호출이 없어요.</p>}
          {pending.map((c) => (
            <PendingRow key={c.id} c={c} now={now} busy={busy}
              respond={(action, minutes) => act(() => post(`/calls/${c.id}/respond`, minutes ? { action, minutes } : { action }))} />
          ))}
        </section>

        <section className="card" aria-label="미리 줄선 학생">
          <h2>미리 줄선 학생 {waitlist.length > 0 && <span className="badge warning">{waitlist.length}</span>}</h2>
          <p className="muted">자리에 안 계실 때 "돌아오시면 불러 주세요"라고 남긴 학생이에요. '확인'을 누르면 목록에서 지워지고, 누르지 않아도 오늘 밤 12시에 지워져요.</p>
          {waitlist.length === 0 && <p className="muted">줄선 학생이 없어요.</p>}
          {waitlist.map((w, i) => (
            <div key={w.id} className="list-row">
              <span className="chip-icon">{i + 1}</span>
              <div className="list-main">
                <div><b>{w.student_id}</b></div>
                <div className="muted">{hhmm(w.created_at)}에 남김</div>
              </div>
              <div className="row">
                <button className="btn primary" onClick={() => navigate("/staff", { state: { studentId: w.student_id } })}>교실로 부르기</button>
                <button className="btn" disabled={busy} onClick={() => act(() => post(`/teacher/waitlist/${w.id}/done`))}>확인</button>
              </div>
            </div>
          ))}
        </section>

        <section className="card" aria-label="오늘 지난 호출">
          <h2>오늘 지난 호출</h2>
          {done.length === 0 && <p className="muted">아직 없어요.</p>}
          {done.map((c) => (
            <div key={c.id} className="list-row">
              <span className="chip-icon">{c.category_label.slice(0, 1)}</span>
              <div style={{ flex: 1 }}>
                <div><b>{c.student_id}</b> · {c.category_label}</div>
                <div className="muted">{hhmm(c.created_at)} · {resultLabel(c)}</div>
              </div>
              {c.status === "EXPIRED" && <span className="badge warning">놓침</span>}
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}

const STATUS_KO = { PRESENT: "재실", IN_CLASS: "수업 중", AWAY: "부재중" } as const;

function presenceHint(p: MyPresence): string {
  const now = STATUS_KO[p.status];
  if (p.source === "manual") {
    const until = p.presence_expires_at ? hhmm(p.presence_expires_at) : "";
    return `직접 '${now}'(으)로 바꿨어요. ${until ? `${until}에 ` : ""}시간표대로 돌아갑니다.`;
  }
  if (p.source === "hours") return `지금은 근무 시간이 아니라서 '${now}'로 보여요.`;
  if (p.source === "absence") return "관리자가 정한 결근 시간이라 '부재중'으로 보여요. 출근하셨다면 '재실'을 눌러 주세요.";
  if (p.source === "lunch") return "점심시간에는 기본이 '부재중'이에요. 식사 뒤 노트북을 쓰면 자동으로 '재실'이 되고, 프로그램이 없으면 '재실'을 눌러 주세요.";
  if (p.status === "IN_CLASS") return "시간표상 수업 중이라 '수업 중'으로 보여요. 호출을 받으려면 '재실'을 누르세요.";
  return `시간표대로 '${now}'로 보여요. 수업 시간에는 자동으로 '수업 중'이 됩니다.`;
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
  respond: (a: "now" | "later" | "decline", minutes?: number) => void;
}) {
  // 'N분 뒤 나가기': 선생님이 분을 정한다(1~60, 사용자 지시 2026-12-01). 마지막에 쓴 값을 기억한다.
  const [minutes, setMinutes] = useState(laterMinutes());
  const valid = Number.isInteger(minutes) && minutes >= 1 && minutes <= 60;
  const step = (d: number) => setMinutes((m) => Math.min(60, Math.max(1, (Number.isFinite(m) ? m : 5) + d)));
  return (
    <div className="list-row" style={{ flexWrap: "wrap" }}>
      <span className="chip-icon">{c.category_label.slice(0, 1)}</span>
      <div style={{ flex: 1, minWidth: 160 }}>
        <div><b>학번 {c.student_id}</b> · {c.category_label}</div>
        <div className="muted">{elapsed(c.created_at, now)} 기다리는 중</div>
      </div>
      <div className="row">
        <button className="btn primary" disabled={busy} onClick={() => respond("now")}>지금 나감</button>
        <div className="later-box">
          <button type="button" className="btn" aria-label="1분 줄이기" disabled={busy} onClick={() => step(-1)}>−</button>
          <input
            className="input later-minutes" inputMode="numeric" aria-label="몇 분 뒤에 나갈지" value={Number.isFinite(minutes) ? minutes : ""}
            onChange={(e) => setMinutes(e.target.value === "" ? NaN : Number(e.target.value.replace(/\D/g, "").slice(0, 2)))}
          />
          <button type="button" className="btn" aria-label="1분 늘리기" disabled={busy} onClick={() => step(1)}>+</button>
          <button className="btn" disabled={busy || !valid} onClick={() => { saveLaterMinutes(minutes); respond("later", minutes); }}>
            {valid ? minutes : "?"}분 뒤 나가기
          </button>
        </div>
        <button className="btn danger" disabled={busy} onClick={() => respond("decline")}>어려움</button>
      </div>
    </div>
  );
}

const LATER_KEY = "tc_later_minutes";
function laterMinutes(): number {
  try {
    const v = Number(localStorage.getItem(LATER_KEY));
    return Number.isInteger(v) && v >= 1 && v <= 60 ? v : 5;
  } catch {
    return 5;
  }
}
function saveLaterMinutes(m: number) {
  try {
    localStorage.setItem(LATER_KEY, String(m));
  } catch {
    /* 저장 못 해도 동작에는 영향 없음 */
  }
}

const NOTE_PRESETS = ["회의 중", "수업 준비 중", "곧 돌아옵니다", "점심 식사 중", "외부 출장"];
type UntilChoice = "none" | "30" | "60" | "time";

/** 상태 메시지: 학생·복도 화면의 내 자리에 보인다. 지울 시각을 정하면 서버가 그때 지운다. */
function NoteCard({
  current,
  busy,
  save,
}: {
  current: string;
  busy: boolean;
  save: (text: string, until: string | null) => void;
}) {
  const [text, setText] = useState("");
  const [choice, setChoice] = useState<UntilChoice>("none");
  const [time, setTime] = useState("13:00");

  const untilIso = (): string | null => {
    const now = new Date();
    if (choice === "30" || choice === "60") return new Date(now.getTime() + Number(choice) * 60_000).toISOString();
    if (choice === "time") {
      const [h, m] = time.split(":").map(Number);
      const d = new Date(now);
      d.setHours(h, m, 0, 0);
      if (d <= now) d.setDate(d.getDate() + 1); // 이미 지난 시각이면 내일 그 시각
      return d.toISOString();
    }
    return null;
  };

  return (
    <section className="card stack" aria-label="상태 메시지">
      <h2>상태 메시지</h2>
      <p className="muted">학생과 복도 화면의 내 자리에 보여요.</p>
      {current ? (
        <div className="row">
          <span className="badge primary">지금 보이는 메시지</span>
          <b>{current}</b>
          <button className="btn" disabled={busy} onClick={() => save("", null)}>지우기</button>
        </div>
      ) : (
        <p className="muted">지금은 메시지가 없어요.</p>
      )}
      <div className="row">
        {NOTE_PRESETS.map((p) => (
          <button key={p} className="btn" onClick={() => setText(p)}>{p}</button>
        ))}
      </div>
      <input
        className="input"
        maxLength={30}
        value={text}
        placeholder="예: 회의 중, 13시 복귀"
        aria-label="상태 메시지 입력"
        onChange={(e) => setText(e.target.value)}
      />
      <div className="row">
        <label className="row">
          <span className="muted">자동으로 지우기</span>
          <select className="input" value={choice} onChange={(e) => setChoice(e.target.value as UntilChoice)}>
            <option value="none">안 함</option>
            <option value="30">30분 뒤</option>
            <option value="60">1시간 뒤</option>
            <option value="time">시각 정하기</option>
          </select>
        </label>
        {choice === "time" && (
          <input className="input" type="time" value={time} aria-label="지울 시각" onChange={(e) => setTime(e.target.value)} />
        )}
      </div>
      <button
        className="btn primary"
        disabled={busy || !text.trim()}
        onClick={() => {
          save(text.trim(), untilIso());
          setText("");
        }}
      >
        메시지 보이기
      </button>
    </section>
  );
}
