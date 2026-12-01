import { useCallback, useEffect, useState } from "react";
import { ApiError, get, patch, post } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import "./admin.css";
import "./staff.css";

// 학교 추가(서버 운영자 전용, docs/EBOARD_PLAN.md 10장 T1). 한 서버에 여러 학교를 둔다.
// 새 학교의 명단·시간표·설정은 여기서 받은 관리자 코드로 등록한 기기에서 한다(운영자는 다른 학교 자료를 보지 않는다).

interface SchoolRow { id: number; name: string; active: boolean; teachers: number; devices: number; is_mine: boolean }
interface Created { school: SchoolRow; admin_code: string; expires_at: string }
type Msg = { tone: "danger" | "success"; text: string } | null;
const errText = (e: unknown, f: string) => (e instanceof ApiError ? e.message : f);
const hhmm = (iso: string) => new Date(iso).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

export function AdminSchoolsPage() {
  const [rows, setRows] = useState<SchoolRow[] | null>(null);
  const [name, setName] = useState("");
  const [code, setCode] = useState<Created | null>(null);
  const [msg, setMsg] = useState<Msg>(null);

  const load = useCallback(async () => setRows(await get<SchoolRow[]>("/admin/schools")), []);
  useEffect(() => { load().catch((e) => setMsg({ tone: "danger", text: errText(e, "불러오지 못했습니다.") })); }, [load]);

  const run = async (f: () => Promise<void>, ok: string) => {
    setMsg(null);
    try { await f(); setMsg({ tone: "success", text: ok }); } catch (e) { setMsg({ tone: "danger", text: errText(e, "저장하지 못했습니다.") }); }
  };
  const add = () => run(async () => {
    const c = await post<Created>("/admin/schools", { name });
    setCode(c);
    setName("");
    await load();
  }, "학교를 추가했어요. 아래 코드로 그 학교의 관리자 기기를 등록하세요.");
  const reissue = (s: SchoolRow) => run(async () => setCode(await post<Created>(`/admin/schools/${s.id}/admin-code`)), `${s.name} 관리자 코드를 새로 만들었어요.`);
  const rename = (s: SchoolRow, v: string) => run(async () => setRows(await patch<SchoolRow[]>(`/admin/schools/${s.id}`, { name: v })), "이름을 바꿨어요.");
  const toggle = (s: SchoolRow) => run(async () => setRows(await patch<SchoolRow[]>(`/admin/schools/${s.id}`, { active: !s.active })),
    s.active ? "학교를 껐어요. 그 학교의 기기는 쓸 수 없어요." : "학교를 켰어요.");

  return (
    <main className="page wide stack">
      <AdminNav />
      {msg && <p className={`banner ${msg.tone}`} role="status">{msg.text}</p>}
      <section className="card stack">
        <h1>학교</h1>
        <p className="muted">한 서버에서 여러 학교를 운영해요. 학교마다 명단·시간표·기기·설정이 따로예요.</p>
        <div className="row">
          <input className="input" placeholder="새 학교 이름" maxLength={50} value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn primary" disabled={!name.trim()} onClick={add}>학교 추가</button>
        </div>
        {code && (
          <div className="stack" role="status">
            <p><strong>{code.school.name}</strong> 관리자 기기 등록 코드</p>
            <div className="pair-code">{code.admin_code}</div>
            <p className="muted">{hhmm(code.expires_at)}까지 한 번만 쓸 수 있어요. 이 화면을 닫으면 다시 볼 수 없어요(필요하면 '관리자 코드'로 새로 받아요).</p>
          </div>
        )}
        {rows === null ? <p className="muted">불러오는 중…</p> : rows.map((s) => (
          <div key={s.id} className="staff-row">
            <input className="input" defaultValue={s.name} maxLength={50} aria-label="학교 이름"
              onBlur={(e) => e.target.value.trim() && e.target.value !== s.name && rename(s, e.target.value)} />
            <span className="muted">선생님 {s.teachers}명 · 기기 {s.devices}대{s.is_mine ? " · 지금 이 기기의 학교" : ""}</span>
            <button className="btn" disabled={!s.active} onClick={() => reissue(s)}>관리자 코드</button>
            <button className="btn" aria-pressed={s.active} disabled={s.is_mine} onClick={() => toggle(s)}>{s.active ? "운영 중" : "꺼짐"}</button>
          </div>
        ))}
      </section>
    </main>
  );
}
