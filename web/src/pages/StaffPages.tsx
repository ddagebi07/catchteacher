import { useCallback, useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router";
import { ApiError, api, get, post, put } from "../api/client";
import { useLive } from "../api/live";
import {
  type Announcement, type StaffClassroom, type StaffMeta, type StudentCall, STUDENT_CALL_STATUS,
  elapsed, hhmm, scopeText,
} from "../api/eboard";
import { ConnBanner } from "../components/common";
import "./staff.css";

// 교직원 화면(docs/EBOARD_PLAN.md 8장): 학생 호출 / 공지 / 전자칠판 목록. 모든 선생님이 쓴다(사용자 답 2026-12-01).

type Msg = { tone: "danger" | "success"; text: string } | null;
const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

function StaffNav() {
  return (
    <nav className="admin-nav" aria-label="교직원 메뉴">
      <NavLink to="/staff" end>학생 호출</NavLink>
      <NavLink to="/staff/notices">공지</NavLink>
      <NavLink to="/staff/boards">전자칠판</NavLink>
    </nav>
  );
}

function useMeta() {
  const [meta, setMeta] = useState<StaffMeta | null>(null);
  useEffect(() => { get<StaffMeta>("/staff/meta").then(setMeta).catch(() => undefined); }, []);
  return meta;
}

function useTick(ms = 15_000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(t);
  }, [ms]);
  return now;
}

// ── 학생 호출 ──────────────────────────────────────
interface Lookup { student_id: string; grade: number; class_no: number; number: number; board_online: boolean }

export function StaffCallPage() {
  const meta = useMeta();
  const now = useTick();
  // 교사 화면의 줄선 학생에서 넘어오면 학번을 채워 둔다(주소에는 남기지 않는다)
  const from = useLocation().state as { studentId?: string } | null;
  const [sid, setSid] = useState(from?.studentId ?? "");
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [lookupErr, setLookupErr] = useState("");
  const [place, setPlace] = useState<number | "office">("office");
  const [calls, setCalls] = useState<StudentCall[]>([]);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => get<StudentCall[]>("/staff/student-calls").then(setCalls).catch(() => undefined), []);
  const { conn } = useLive((e) => { if (e.type.startsWith("student_call.")) load(); });
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (meta && !meta.office_place && meta.places[0]) setPlace(meta.places[0].id); }, [meta]);

  // 입력하는 대로 학년·반·번호를 보여 준다(서버가 학교의 학번 규칙으로 해석).
  useEffect(() => {
    setLookup(null);
    setLookupErr("");
    if (sid.length < 4) return;
    const t = window.setTimeout(() => {
      get<Lookup>(`/staff/students/${encodeURIComponent(sid)}`).then(setLookup).catch((e) => setLookupErr(errText(e, "")));
    }, 250);
    return () => window.clearTimeout(t);
  }, [sid]);

  const send = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await post("/staff/student-calls", { student_id: sid, place_id: place === "office" ? null : place });
      setMsg({ tone: "success", text: `${sid} 학생을 불렀어요.` });
      setSid("");
      load();
    } catch (e) {
      setMsg({ tone: "danger", text: errText(e, "보내지 못했습니다.") });
    } finally {
      setBusy(false);
    }
  };
  const act = async (c: StudentCall, what: "cancel" | "done") => {
    try { await post(`/staff/student-calls/${c.id}/${what}`); load(); }
    catch (e) { setMsg({ tone: "danger", text: errText(e, "바꾸지 못했습니다.") }); }
  };

  return (
    <main className="page stack">
      <StaffNav />
      <ConnBanner conn={conn} />
      <section className="card stack">
        <h1>학생 호출</h1>
        <label className="stack staff-field">
          <span className="muted">학번</span>
          <input className="input staff-sid" inputMode="numeric" autoComplete="off" value={sid} maxLength={10}
            onChange={(e) => setSid(e.target.value.replace(/\D/g, ""))} placeholder="학번" />
        </label>
        {lookup && (
          <p className="staff-lookup">
            {lookup.grade}학년 {lookup.class_no}반 {lookup.number}번 ·{" "}
            <span className={`badge ${lookup.board_online ? "success" : "neutral"}`}>{lookup.board_online ? "칠판 연결됨" : "칠판 연결 안 됨"}</span>
          </p>
        )}
        {lookupErr && <p className="banner danger">{lookupErr}</p>}
        <div className="stack staff-field">
          <span className="muted">호출 장소</span>
          <div className="row">
            {meta?.office_place && (
              <button className="btn" aria-pressed={place === "office"} onClick={() => setPlace("office")}>{meta.office_place}</button>
            )}
            {meta?.places.map((p) => (
              <button key={p.id} className="btn" aria-pressed={place === p.id} onClick={() => setPlace(p.id)}>{p.name}</button>
            ))}
          </div>
        </div>
        <button className="btn primary block" disabled={!lookup || busy} onClick={send}>부르기</button>
        {msg && <p className={`banner ${msg.tone}`} role="status">{msg.text}</p>}
      </section>

      <section className="card stack">
        <h2>오늘 부른 학생</h2>
        {calls.length === 0 ? <p className="muted">아직 없어요</p> : calls.map((c) => {
          const st = STUDENT_CALL_STATUS[c.status];
          const open = c.status === "PENDING" || c.status === "COMING";
          return (
            <div key={c.id} className="staff-row">
              <strong className="staff-row-id">{c.student_id}</strong>
              <span>{c.class_label ? `${c.class_label} · ` : ""}{c.place_label}</span>
              <span className="muted">{hhmm(c.created_at)} · {elapsed(now - new Date(c.created_at).getTime())}</span>
              <span className={`badge ${st.tone}`}>{st.text}{c.status === "COMING" && c.responded_at ? ` · ${hhmm(c.responded_at)}` : ""}</span>
              {open && c.level < 2 && <span className="badge neutral">학생 기기에 보냄</span>}
              {open && (
                <span className="row">
                  <button className="btn" onClick={() => act(c, "done")}>왔어요</button>
                  <button className="btn danger" onClick={() => act(c, "cancel")}>취소</button>
                </span>
              )}
            </div>
          );
        })}
      </section>
    </main>
  );
}

// ── 공지 ───────────────────────────────────────────
type Scope = Announcement["scope"];
interface Draft { id?: number; title: string; body: string; scope: Scope; grade: number | ""; class_no: number | ""; ends: string }

/** datetime-local 값(서울 시각)을 ISO(+09:00)로. 학교 시간대는 서버와 같은 Asia/Seoul */
const toIso = (local: string) => (local ? `${local}:00+09:00` : null);
const toLocal = (iso: string) => {
  const d = new Date(new Date(iso).getTime() + 9 * 3600_000);
  return d.toISOString().slice(0, 16);
};
const EMPTY: Draft = { title: "", body: "", scope: "school", grade: "", class_no: "", ends: "" };

export function StaffNoticesPage() {
  const meta = useMeta();
  const [list, setList] = useState<Announcement[]>([]);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [msg, setMsg] = useState<Msg>(null);
  const load = useCallback(() => get<Announcement[]>("/staff/announcements").then(setList).catch(() => undefined), []);
  useEffect(() => { load(); }, [load]);

  const grades = [...new Set(meta?.classrooms.map((c) => c.grade) ?? [])];
  const classes = meta?.classrooms.filter((c) => c.grade === draft.grade) ?? [];
  const now = Date.now();

  const save = async () => {
    setMsg(null);
    const body = {
      title: draft.title, body: draft.body, scope: draft.scope,
      grade: draft.scope === "school" ? null : draft.grade || null,
      class_no: draft.scope === "class" ? draft.class_no || null : null,
      ends_at: toIso(draft.ends),
    };
    try {
      if (draft.id) await put(`/staff/announcements/${draft.id}`, body);
      else await post("/staff/announcements", body);
      setMsg({ tone: "success", text: "게시했어요. 대상 칠판에 바로 보여요." });
      setDraft(EMPTY);
      load();
    } catch (e) {
      setMsg({ tone: "danger", text: errText(e, "게시하지 못했습니다.") });
    }
  };
  const remove = async (a: Announcement) => {
    try {
      await api("DELETE", `/staff/announcements/${a.id}`);
      load();
    } catch (e) { setMsg({ tone: "danger", text: errText(e, "내리지 못했습니다.") }); }
  };

  return (
    <main className="page stack">
      <StaffNav />
      <section className="card stack">
        <h1>{draft.id ? "공지 고치기" : "공지 쓰기"}</h1>
        <input className="input" placeholder="제목" maxLength={60} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
        <textarea className="input staff-body" placeholder="본문" maxLength={1000} value={draft.body}
          onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
        <div className="row">
          <span className="muted">대상</span>
          {(["school", "grade", "class"] as Scope[]).map((s) => (
            <button key={s} className="btn" aria-pressed={draft.scope === s} onClick={() => setDraft({ ...draft, scope: s })}>
              {s === "school" ? "학교 전체" : s === "grade" ? "학년" : "학급"}
            </button>
          ))}
          {draft.scope !== "school" && (
            <select className="input" aria-label="학년" value={draft.grade} onChange={(e) => setDraft({ ...draft, grade: Number(e.target.value) || "", class_no: "" })}>
              <option value="">학년</option>
              {grades.map((g) => <option key={g} value={g}>{g}학년</option>)}
            </select>
          )}
          {draft.scope === "class" && (
            <select className="input" aria-label="반" value={draft.class_no} onChange={(e) => setDraft({ ...draft, class_no: Number(e.target.value) || "" })}>
              <option value="">반</option>
              {classes.map((c) => <option key={c.id} value={c.class_no}>{c.class_no}반</option>)}
            </select>
          )}
        </div>
        <label className="row">
          <span className="muted">게시 끝</span>
          <input className="input" type="datetime-local" value={draft.ends} onChange={(e) => setDraft({ ...draft, ends: e.target.value })} />
          <span className="muted">비우면 오늘 끝까지</span>
        </label>
        <div className="row">
          <button className="btn primary" disabled={!draft.title.trim()} onClick={save}>{draft.id ? "저장" : "게시"}</button>
          {draft.id && <button className="btn" onClick={() => setDraft(EMPTY)}>새로 쓰기</button>}
        </div>
        {msg && <p className={`banner ${msg.tone}`} role="status">{msg.text}</p>}
      </section>
      <section className="card stack">
        <h2>공지 목록</h2>
        {list.length === 0 ? <p className="muted">공지가 없어요</p> : list.map((a) => {
          const live = new Date(a.starts_at).getTime() <= now && new Date(a.ends_at).getTime() > now;
          const past = new Date(a.ends_at).getTime() <= now;
          const mine = meta?.me.can_admin || (a.author_teacher_id != null && a.author_teacher_id === meta?.me.teacher_id);
          return (
            <div key={a.id} className="staff-row">
              <strong>{a.title}</strong>
              <span className="muted">{scopeText(a)} · {a.author_name}T · {hhmm(a.ends_at)}까지</span>
              <span className={`badge ${live ? "success" : past ? "neutral" : "warning"}`}>{live ? "게시 중" : past ? "지남" : "예약"}</span>
              {mine && !past && (
                <span className="row">
                  <button className="btn" onClick={() => setDraft({ id: a.id, title: a.title, body: a.body, scope: a.scope,
                    grade: a.grade ?? "", class_no: a.class_no ?? "", ends: toLocal(a.ends_at) })}>고치기</button>
                  <button className="btn danger" onClick={() => remove(a)}>내리기</button>
                </span>
              )}
            </div>
          );
        })}
      </section>
    </main>
  );
}

// ── 전자칠판 목록 ──────────────────────────────────
export function StaffBoardsPage() {
  const [rows, setRows] = useState<StaffClassroom[] | null>(null);
  const load = useCallback(() => get<StaffClassroom[]>("/staff/classrooms").then(setRows).catch(() => undefined), []);
  const { conn } = useLive((e) => { if (e.type === "classroom.status") load(); });
  useEffect(() => { load(); }, [load]);
  const grades = [...new Set(rows?.map((r) => r.grade) ?? [])];
  return (
    <main className="page wide stack">
      <StaffNav />
      <ConnBanner conn={conn} />
      <h1>전자칠판</h1>
      {!rows ? <p className="muted">불러오는 중…</p> : rows.length === 0 ? (
        <p className="muted">등록된 학급이 없어요. 관리자가 관리 화면 '학교·학급'에서 학급을 만들어요.</p>
      ) : grades.map((g) => (
        <section key={g} className="stack">
          <h2>{g}학년</h2>
          <div className="staff-boards">
            {rows.filter((r) => r.grade === g).map((r) => {
              const b = r.boards[0];
              return (
                <div key={r.id} className="card staff-board">
                  <strong>{r.class_no}반</strong>
                  {r.boards.length === 0 ? <span className="badge neutral">칠판 없음</span> : (
                    <>
                      <span className={`badge ${r.online ? "success" : "neutral"}`}>{r.online ? "연결됨" : "끊김"}</span>
                      {b?.mode && <span className="muted">{b.mode === "ticker" ? "띠" : b.mode === "full" ? "전체 화면" : "꺼짐"}</span>}
                      {b && b.overlay_ok === false && b.app_version !== "web" && <span className="badge warning">표시 권한 없음</span>}
                      <span className="muted">{b?.last_seen_at ? `마지막 ${hhmm(b.last_seen_at)}` : ""}</span>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </main>
  );
}
