import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get, post } from "../api/client";
import { useLive, type LiveEvent } from "../api/live";
import { CATEGORY_LABEL, resultLabel, type CallCategory, type CallInfo, type Duty, type Office, type TeacherStatus } from "../api/types";
import { ConnBanner, Sheet, clockText, hhmm, StatusBadge, elapsed, noteText, phoneText, statusView, tName, useClock, validStudentId } from "../components/common";
import { SeatMap } from "../components/SeatMap";
import "./kiosk.css";

// 복도 단말기(PLAN 6.0.1 /kiosk): 현황 → 교사 선택 → 용건 → 학번 → 결과. 30초 무조작이면 처음으로.
const IDLE_RESET_MS = 30_000;
const RESULT_SHOW_MS = 5_000;
// '선생님께 알렸어요' 창은 이만큼 뒤 저절로 닫힌다(사용자 지시 2026-12-01). 호출은 그대로 기다리고,
// 선생님이 응답하면 처음 화면에서 결과 창을 다시 띄운다.
const WAITING_SHOW_MS = 15_000;
// 쉬는 시간에 직전 교시 수업이 있었던 선생님을 호출할 때 한 번 더 띄우는 안내(사용자 문구 그대로)
const AFTER_CLASS_NOTICE = "이전 교시에 수업에 들어가셨던 선생님입니다. 아직 돌아오시지 않으셨을 수 있으니 참고해 주세요.";

type Step =
  | { k: "home" }
  | { k: "unavailable"; t: TeacherStatus }
  // 쉬는 시간 직전 교시 수업 안내(사용자 지시 2026-12-01): 재실이지만 아직 안 돌아오셨을 수 있어 호출 전에 한 번 더 알린다
  | { k: "afterClass"; t: TeacherStatus }
  | { k: "category"; t: TeacherStatus }
  | { k: "id"; t: TeacherStatus; category: CallCategory }
  // sid: 방금 입력한 학번. 이 창에서 취소할 때 다시 보낸다(화면 상태로만 두고 저장하지 않는다)
  | { k: "waiting"; t: TeacherStatus; call: CallInfo; sid: string }
  | { k: "result"; t: TeacherStatus; call: CallInfo }
  // 미리 줄서기(사용자 지시 2026-12-01): 호출을 받을 수 없는 선생님께 학번·전화번호를 남긴다
  | { k: "queue"; t: TeacherStatus }
  | { k: "queued"; t: TeacherStatus }
  // 업무로 찾기(사용자 지시 2026-12-01): 담당 선생님이 여럿이거나 다른 교무실에 계실 때
  | { k: "duty"; duty: Duty }
  // 호출내역(사용자 지시 2026-12-01): 닫은 호출 창의 호출을 학번을 다시 눌러 취소한다
  | { k: "history" };

export function KioskPage() {
  const [step, setStep] = useState<Step>({ k: "home" });
  const stepRef = useRef(step);
  stepRef.current = step;
  // 위쪽 탭: 선생님으로 찾기(기본, 자리 배치도) / 업무로 찾기
  const [find, setFind] = useState<"teacher" | "duty">("teacher");

  // 이 단말기에서 만든 대기 호출(대기 창을 닫은 뒤에도 결과를 보여 주려고 기억한다)
  const myCalls = useRef(new Map<string, TeacherStatus>());
  const onEvent = useCallback((e: LiveEvent) => {
    const s = stepRef.current;
    if (e.type !== "call.closed") return;
    const t = myCalls.current.get(e.data.id);
    if (!t) return;
    myCalls.current.delete(e.data.id);
    if (s.k === "waiting" && e.data.id === s.call.id) setStep({ k: "result", t: s.t, call: e.data });
    else if (s.k === "home" && e.data.status !== "CANCELLED") setStep({ k: "result", t, call: e.data });
  }, []);
  const { snap, conn } = useLive(onEvent);

  // 무조작 초기화(대기 중에는 결과가 올 때까지 둔다)
  const lastTouch = useRef(Date.now());
  useEffect(() => {
    const touch = () => (lastTouch.current = Date.now());
    window.addEventListener("pointerdown", touch);
    window.addEventListener("keydown", touch);
    const t = window.setInterval(() => {
      const s = stepRef.current;
      const idle = Date.now() - lastTouch.current > IDLE_RESET_MS;
      if (s.k !== "home" && s.k !== "waiting" && s.k !== "result" && s.k !== "queued" && idle) setStep({ k: "home" });
      if (s.k === "home" && idle) setFind("teacher");
    }, 1000);
    return () => {
      window.removeEventListener("pointerdown", touch);
      window.removeEventListener("keydown", touch);
      window.clearInterval(t);
    };
  }, []);

  // 결과 창은 5초, 대기 창은 15초 뒤 자동으로 닫는다(하단 막대가 차오름)
  useEffect(() => {
    if (step.k === "waiting") myCalls.current.set(step.call.id, step.t);
    if (step.k !== "result" && step.k !== "waiting" && step.k !== "queued") return;
    const t = window.setTimeout(() => setStep({ k: "home" }), step.k === "waiting" ? WAITING_SHOW_MS : RESULT_SHOW_MS);
    return () => window.clearTimeout(t);
  }, [step]);

  // SSE를 놓쳐도 결과를 받도록 대기 중에는 3초마다 확인
  useEffect(() => {
    if (step.k !== "waiting") return;
    const t = window.setInterval(async () => {
      try {
        const c = await get<CallInfo>(`/calls/${step.call.id}`);
        if (c.status !== "PENDING") setStep({ k: "result", t: step.t, call: c });
      } catch {
        /* 연결 끊김은 배너로 보인다 */
      }
    }, 3000);
    return () => window.clearInterval(t);
  }, [step]);

  if (!snap) return <main className="page muted">불러오는 중…</main>;
  const offices = snap.offices ?? [];
  // 이 복도 단말이 등록된 교무실만 보인다(교무실 선택란 없음, 사용자 지시 2026-12-01). 다른 교무실은 "업무로 찾기"에서 안내한다.
  const current = snap.home_office_id ?? offices[0]?.id ?? null;
  const teachers = (snap.teachers ?? []).filter((t) => t.office_id === current);
  const seats = (current != null && snap.layouts?.[String(current)]) || [];
  // 최신 상태로 교사 정보를 갱신해 둔다
  const fresh = (t: TeacherStatus) => (snap.teachers ?? []).find((x) => x.id === t.id) ?? t;

  const pick = (t: TeacherStatus) => {
    const f = fresh(t);
    setStep(!f.callable ? { k: "unavailable", t: f } : f.after_class ? { k: "afterClass", t: f } : { k: "category", t: f });
  };

  const home = snap.home_office_id ?? current;
  const duties = snap.duties ?? [];
  const pickDuty = (d: Duty) => {
    const ts = d.teacher_ids.map((id) => (snap.teachers ?? []).find((t) => t.id === id)).filter((t): t is TeacherStatus => !!t);
    if (ts.length === 1 && ts[0].office_id === home) pick(ts[0]);
    else setStep({ k: "duty", duty: d });
  };

  return (
    <main className="page wide kiosk">
      <div className="topbar">
        <h1>선생님 호출</h1>
        <p className="muted kiosk-hint">{find === "teacher" ? "만날 선생님을 누르세요." : "볼일을 고르세요."}</p>
        <div className="row">
          <Clock />
          <button className="btn kiosk-history-btn" onClick={() => setStep({ k: "history" })}>호출내역</button>
        </div>
      </div>
      <ConnBanner conn={conn} />
      <div className="kiosk-mode" role="tablist" aria-label="찾는 방법">
        <button role="tab" aria-selected={find === "teacher"} onClick={() => setFind("teacher")}>선생님으로 찾기</button>
        <button role="tab" aria-selected={find === "duty"} onClick={() => setFind("duty")}>업무로 찾기</button>
      </div>
      {find === "duty" && <DutyList duties={duties} onPick={pickDuty} />}
      {find === "teacher" && <SeatMap seats={seats} teachers={teachers} onPick={pick} fill />}

      {step.k === "duty" && (
        <Sheet onClose={() => setStep({ k: "home" })}>
          <DutySheet duty={step.duty} teachers={snap.teachers ?? []} offices={offices} home={home} pick={pick} close={() => setStep({ k: "home" })} />
        </Sheet>
      )}
      {step.k === "history" && (
        <Sheet onClose={() => setStep({ k: "home" })}>
          <HistorySheet teachers={snap.teachers ?? []} close={() => setStep({ k: "home" })} />
        </Sheet>
      )}
      {step.k !== "home" && step.k !== "duty" && step.k !== "history" && (
        <Sheet onClose={() => setStep({ k: "home" })}>
          <KioskSheet step={step} setStep={setStep} fresh={fresh} />
        </Sheet>
      )}
    </main>
  );
}

/** 업무로 찾기: 분류별 업무 버튼. 남은 공간 안에서 스크롤한다. */
function DutyList({ duties, onPick }: { duties: Duty[]; onPick: (d: Duty) => void }) {
  if (duties.length === 0) {
    return <div className="kiosk-duties"><p className="muted">아직 등록된 업무가 없어요. '선생님으로 찾기'를 눌러 주세요.</p></div>;
  }
  const groups: [string, Duty[]][] = [];
  for (const d of duties) {
    const g = groups.find(([c]) => c === d.category);
    if (g) g[1].push(d);
    else groups.push([d.category, [d]]);
  }
  return (
    <div className="kiosk-duties">
      {groups.map(([cat, ds]) => (
        <section key={cat} className="kiosk-duty-group" aria-label={cat}>
          <h2>{cat}</h2>
          <div className="kiosk-duty-grid">
            {ds.map((d) => (
              <button key={d.id} className="btn kiosk-duty" onClick={() => onPick(d)}>{d.name}</button>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

/** 업무의 담당 선생님: 이 교무실이면 누르면 호출 화면, 다른 교무실이면 찾아가는 곳을 알려 준다. */
function DutySheet({ duty, teachers, offices, home, pick, close }: {
  duty: Duty;
  teachers: TeacherStatus[];
  offices: Office[];
  home: number | null;
  pick: (t: TeacherStatus) => void;
  close: () => void;
}) {
  const ts = duty.teacher_ids.map((id) => teachers.find((t) => t.id === id)).filter((t): t is TeacherStatus => !!t);
  const where = (t: TeacherStatus) => {
    const o = offices.find((x) => x.id === t.office_id);
    return o ? `${o.name}${o.location ? `(${o.location})` : ""}` : "교무실";
  };
  return (
    <div className="stack">
      <div className="row kiosk-sheet-head">
        <h2>{duty.name}</h2>
        <span className="muted">{duty.category}</span>
      </div>
      {ts.length === 0 && <div className="kiosk-big tone-neutral">담당 선생님이 아직 정해지지 않았어요. 교무실에 문의해 주세요.</div>}
      {ts.length > 1 && <p className="muted">담당 선생님이 {ts.length}분이에요. 만날 선생님을 고르세요.</p>}
      {ts.map((t) =>
        t.office_id === home ? (
          <button key={t.id} className="btn kiosk-duty-teacher" onClick={() => pick(t)}>
            <b>{tName(t.name)}</b>
            <StatusBadge t={t} />
          </button>
        ) : (
          <div key={t.id} className="kiosk-big tone-primary kiosk-visit" role="status">
            <div>{where(t)}의 {tName(t.name)}께 방문하세요</div>
            <StatusBadge t={t} />
          </div>
        ),
      )}
      <button className="btn block" onClick={close}>처음으로</button>
    </div>
  );
}

function Clock() {
  const now = useClock(10_000);
  return <span className="muted">{clockText(now)}</span>;
}

function KioskSheet({
  step,
  setStep,
  fresh,
}: {
  step: Exclude<Step, { k: "home" } | { k: "duty" } | { k: "history" }>;
  setStep: (s: Step) => void;
  fresh: (t: TeacherStatus) => TeacherStatus;
}) {
  const t = fresh(step.t);
  const home = () => setStep({ k: "home" });
  const header = (
    <>
      <div className="row kiosk-sheet-head">
        <span className="chip-icon">{t.name.slice(0, 1)}</span>
        <h2>{tName(t.name)}</h2>
        <StatusBadge t={t} />
      </div>
      {t.note && <div className="kiosk-note" aria-label="선생님 메시지">💬 {noteText(t)}</div>}
    </>
  );

  if (step.k === "unavailable") {
    const v = statusView(t);
    const why =
      t.status === "IN_CLASS" ? "지금 수업 중이세요." : t.status === "AWAY" ? "지금 자리에 안 계세요." : "지금은 호출을 받을 수 없어요.";
    return (
      <div className="stack">
        {header}
        <div className={`kiosk-big tone-${v.tone}`}>{why}</div>
        <p className="muted">잠시 뒤 다시 확인하거나, 미리 줄을 서 두면 선생님이 돌아와서 전화로 연락해 주세요.</p>
        <div className="row kiosk-actions">
          <button className="btn" onClick={home}>처음으로</button>
          <button className="btn primary" onClick={() => setStep({ k: "queue", t })}>미리 줄서기</button>
        </div>
      </div>
    );
  }

  if (step.k === "afterClass") {
    if (!t.callable) return <KioskSheet step={{ k: "unavailable", t }} setStep={setStep} fresh={fresh} />;
    return (
      <div className="stack">
        {header}
        <div className="kiosk-big long tone-warning" role="alert">{AFTER_CLASS_NOTICE}</div>
        <div className="row kiosk-actions">
          <button className="btn" onClick={home}>취소</button>
          <button className="btn primary" onClick={() => setStep({ k: "category", t })}>호출하기</button>
        </div>
      </div>
    );
  }

  if (step.k === "queue") return <QueueStep t={t} header={header} setStep={setStep} />;

  if (step.k === "queued") {
    return (
      <div className="stack">
        {header}
        <div className="kiosk-big tone-success" role="status">줄을 섰어요</div>
        <p className="muted">선생님이 돌아오시면 남긴 번호로 연락해 주실 거예요. 전화번호는 연락이 끝나거나 오늘 밤이 지나면 지워져요.</p>
        <button className="btn primary block" onClick={home}>닫기</button>
        <div className="kiosk-autoclose" aria-hidden="true">
          <span style={{ animationDuration: `${RESULT_SHOW_MS}ms` }} />
        </div>
      </div>
    );
  }

  if (step.k === "category") {
    if (!t.callable) return <KioskSheet step={{ k: "unavailable", t }} setStep={setStep} fresh={fresh} />;
    return (
      <div className="stack">
        {header}
        <h2>무슨 일로 찾으세요?</h2>
        <div className="kiosk-cats">
          {(Object.keys(CATEGORY_LABEL) as CallCategory[]).map((c) => (
            <button key={c} className="btn kiosk-cat" onClick={() => setStep({ k: "id", t, category: c })}>
              {CATEGORY_LABEL[c]}
            </button>
          ))}
        </div>
        <button className="btn block" onClick={home}>취소</button>
      </div>
    );
  }

  if (step.k === "id") return <IdStep t={t} category={step.category} header={header} setStep={setStep} />;

  if (step.k === "waiting") return <Waiting t={t} call={step.call} sid={step.sid} header={header} setStep={setStep} />;

  // result
  const ok = step.call.status === "ACCEPTED_NOW" || step.call.status === "ACCEPTED_LATER";
  return (
    <div className="stack">
      {header}
      <div className={`kiosk-big ${ok ? "tone-success" : "tone-neutral"}`} role="status">
        {resultLabel(step.call)}
      </div>
      {ok && <p className="muted">교무실 앞에서 기다려 주세요.</p>}
      <button className="btn primary block" onClick={home}>닫기</button>
      <div className="kiosk-autoclose" aria-hidden="true">
        <span style={{ animationDuration: `${RESULT_SHOW_MS}ms` }} />
      </div>
    </div>
  );
}

function IdStep({
  t,
  category,
  header,
  setStep,
}: {
  t: TeacherStatus;
  category: CallCategory;
  header: React.ReactNode;
  setStep: (s: Step) => void;
}) {
  const [id, setId] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const press = (d: string) => setId((v) => (v.length < 5 ? v + d : v));
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (/^\d$/.test(e.key)) press(e.key);
      else if (e.key === "Backspace") setId((v) => v.slice(0, -1));
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);

  const send = async () => {
    if (!validStudentId(id)) {
      setErr("학번을 다시 확인해 주세요.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const call = await post<CallInfo>("/calls", {
        teacher_id: t.id,
        category,
        auth: { method: "manual", student_id: id },
      });
      setStep({ k: "waiting", t, call, sid: id });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "호출하지 못했습니다.");
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      {header}
      <h2>학번 5자리를 눌러 주세요</h2>
      <div className="kiosk-id" aria-live="polite" aria-label={`입력한 학번 ${id}`}>
        {Array.from({ length: 5 }, (_, i) => (
          <span key={i} className={i < id.length ? "on" : ""}>{id[i] ?? ""}</span>
        ))}
      </div>
      <div className="keypad">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => (
          <button key={d} className="btn" onClick={() => press(d)}>{d}</button>
        ))}
        <button className="btn" onClick={() => setId("")} aria-label="모두 지우기">지움</button>
        <button className="btn" onClick={() => press("0")}>0</button>
        <button className="btn" onClick={() => setId((v) => v.slice(0, -1))} aria-label="한 자리 지우기">←</button>
      </div>
      {err && <div className="banner danger" role="alert">{err}</div>}
      <button className="btn primary block" disabled={id.length !== 5 || busy} onClick={send}>
        {CATEGORY_LABEL[category]}(으)로 호출하기
      </button>
      <button className="btn block" onClick={() => setStep({ k: "home" })}>취소</button>
      <p className="muted">학번만 저장합니다. 이름이나 비밀번호는 묻지 않아요.</p>
    </div>
  );
}

/** 숫자 키패드(학번·전화번호 입력). 실제 키보드 숫자도 받는다. */
function Keypad({ onDigit, onBack, onClear }: { onDigit: (d: string) => void; onBack: () => void; onClear: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (/^\d$/.test(e.key)) onDigit(e.key);
      else if (e.key === "Backspace") onBack();
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onDigit, onBack]);
  return (
    <div className="keypad">
      {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => (
        <button key={d} className="btn" onClick={() => onDigit(d)}>{d}</button>
      ))}
      <button className="btn" onClick={onClear} aria-label="모두 지우기">지움</button>
      <button className="btn" onClick={() => onDigit("0")}>0</button>
      <button className="btn" onClick={onBack} aria-label="한 자리 지우기">←</button>
    </div>
  );
}

/** 미리 줄서기: 학번 → 전화번호 → 남기기. */
function QueueStep({ t, header, setStep }: { t: TeacherStatus; header: React.ReactNode; setStep: (s: Step) => void }) {
  const [stage, setStage] = useState<"id" | "phone">("id");
  const [id, setId] = useState("");
  const [phone, setPhone] = useState("010");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const isId = stage === "id";
  const max = isId ? 5 : 11;
  const set = isId ? setId : setPhone;
  const onDigit = useCallback((d: string) => { set((v) => (v.length < max ? v + d : v)); setErr(""); }, [set, max]);
  const onBack = useCallback(() => set((v) => v.slice(0, -1)), [set]);
  const onClear = useCallback(() => set(isId ? "" : "010"), [set, isId]);

  const next = () => {
    if (!validStudentId(id)) return setErr("학번을 다시 확인해 주세요.");
    setErr("");
    setStage("phone");
  };
  const submit = async () => {
    if (!/^01[016789]\d{7,8}$/.test(phone)) return setErr("전화번호를 다시 확인해 주세요.");
    setBusy(true);
    setErr("");
    try {
      await post("/waitlist", { teacher_id: t.id, student_id: id, phone });
      setStep({ k: "queued", t });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "줄을 서지 못했습니다.");
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      {header}
      <h2>{isId ? "미리 줄서기 · 학번 5자리" : "미리 줄서기 · 연락받을 전화번호"}</h2>
      {isId ? (
        <div className="kiosk-id" aria-live="polite" aria-label={`입력한 학번 ${id}`}>
          {Array.from({ length: 5 }, (_, i) => <span key={i} className={i < id.length ? "on" : ""}>{id[i] ?? ""}</span>)}
        </div>
      ) : (
        <div className="kiosk-phone" aria-live="polite" aria-label={`입력한 전화번호 ${phone}`}>{phoneText(phone) || " "}</div>
      )}
      <Keypad onDigit={onDigit} onBack={onBack} onClear={onClear} />
      {err && <div className="banner danger" role="alert">{err}</div>}
      {isId ? (
        <button className="btn primary block" disabled={id.length !== 5} onClick={next}>다음</button>
      ) : (
        <button className="btn primary block" disabled={phone.length < 10 || busy} onClick={submit}>줄서기</button>
      )}
      <button className="btn block" onClick={() => (isId ? setStep({ k: "home" }) : setStage("id"))}>{isId ? "취소" : "이전"}</button>
      <p className="muted">전화번호는 이 선생님께만 보이고, 연락이 끝나거나 오늘 밤이 지나면 지워져요.</p>
    </div>
  );
}

function Waiting({
  t,
  call,
  sid,
  header,
  setStep,
}: {
  t: TeacherStatus;
  call: CallInfo;
  sid: string;
  header: React.ReactNode;
  setStep: (s: Step) => void;
}) {
  const now = useClock();
  const [err, setErr] = useState("");
  const cancel = async () => {
    try {
      const c = await post<CallInfo>(`/calls/${call.id}/cancel`, { student_id: sid });
      setStep({ k: "result", t, call: c });
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "취소하지 못했습니다.");
    }
  };
  return (
    <div className="stack">
      {header}
      <div className="kiosk-big tone-primary" role="status">선생님께 알렸어요</div>
      <p className="muted">기다린 시간 {elapsed(call.created_at, now)}</p>
      {call.reachable === false && (
        <div className="banner warning">선생님 기기에 연결되지 않았습니다. 응답이 늦을 수 있어요.</div>
      )}
      {err && <div className="banner danger">{err}</div>}
      <p className="muted">창을 닫아도 호출은 그대로예요. 선생님이 응답하면 이 화면에 알려 드려요.</p>
      <div className="row kiosk-actions">
        <button className="btn primary" onClick={() => setStep({ k: "home" })}>닫기</button>
        <button className="btn danger" onClick={cancel}>호출 취소</button>
      </div>
      <div className="kiosk-autoclose" aria-hidden="true">
        <span style={{ animationDuration: `${WAITING_SHOW_MS}ms` }} />
      </div>
    </div>
  );
}

/** 호출내역: 이 단말기에서 오늘 한 호출. 기다리는 호출은 학번을 다시 눌러 취소한다. 학번은 목록에 보이지 않는다. */
function HistorySheet({ teachers, close }: { teachers: TeacherStatus[]; close: () => void }) {
  const now = useClock();
  const [rows, setRows] = useState<CallInfo[] | null>(null);
  const [target, setTarget] = useState<CallInfo | null>(null);
  const [id, setId] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const load = useCallback(async () => {
    try {
      setRows(await get<CallInfo[]>("/calls/history"));
    } catch {
      /* 연결 끊김은 배너로 보인다 */
    }
  }, []);
  useEffect(() => {
    load();
    const t = window.setInterval(load, 5000);
    return () => window.clearInterval(t);
  }, [load]);
  const onDigit = useCallback((d: string) => { setId((v) => (v.length < 5 ? v + d : v)); setErr(""); }, []);
  const onBack = useCallback(() => setId((v) => v.slice(0, -1)), []);
  const nameOf = (c: CallInfo) => tName(teachers.find((t) => t.id === c.teacher_id)?.name ?? c.teacher_name);

  const pickTarget = (c: CallInfo) => { setTarget(c); setId(""); setErr(""); setDone(""); };
  const cancel = async () => {
    if (!target) return;
    if (!validStudentId(id)) {
      setErr("학번을 다시 확인해 주세요.");
      return;
    }
    setBusy(true);
    try {
      await post<CallInfo>(`/calls/${target.id}/cancel`, { student_id: id });
      setDone(`${nameOf(target)} 선생님께 한 호출을 취소했어요.`);
      setTarget(null);
      setId("");
      load();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "취소하지 못했습니다.");
    }
    setBusy(false);
  };

  if (target) {
    return (
      <div className="stack">
        <div className="row kiosk-sheet-head">
          <h2>호출 취소</h2>
          <span className="muted">{nameOf(target)} 선생님 · {hhmm(target.created_at)}</span>
        </div>
        <p className="muted">호출할 때 누른 학번 5자리를 다시 눌러 주세요.</p>
        <div className="kiosk-id" aria-live="polite" aria-label={`입력한 학번 ${id}`}>
          {Array.from({ length: 5 }, (_, i) => (
            <span key={i} className={i < id.length ? "on" : ""}>{id[i] ?? ""}</span>
          ))}
        </div>
        <Keypad onDigit={onDigit} onBack={onBack} onClear={() => setId("")} />
        {err && <div className="banner danger" role="alert">{err}</div>}
        <button className="btn danger block" disabled={id.length !== 5 || busy} onClick={cancel}>이 호출 취소하기</button>
        <button className="btn block" onClick={() => setTarget(null)}>뒤로</button>
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="row kiosk-sheet-head">
        <h2>호출내역</h2>
        <span className="muted">이 단말기에서 오늘 한 호출</span>
      </div>
      {done && <div className="banner success" role="status">{done}</div>}
      {rows === null && <p className="muted">불러오는 중…</p>}
      {rows?.length === 0 && <p className="muted">오늘 한 호출이 없어요.</p>}
      <ul className="kiosk-history">
        {rows?.map((c) => (
          <li key={c.id}>
            <div className="list-main">
              <b>{nameOf(c)} 선생님</b>
              <span className="muted">
                {hhmm(c.created_at)} · {CATEGORY_LABEL[c.category]} · {c.status === "PENDING" ? `기다리는 중 (${elapsed(c.created_at, now)})` : resultLabel(c)}
              </span>
            </div>
            {c.status === "PENDING" && <button className="btn danger" onClick={() => pickTarget(c)}>취소</button>}
          </li>
        ))}
      </ul>
      <button className="btn primary block" onClick={close}>닫기</button>
    </div>
  );
}
