import { useEffect, useState } from "react";
import { ApiError, get, put } from "../api/client";
import type { Duty } from "../api/types";
import { AdminNav } from "../components/AdminNav";
import { tName } from "../components/common";
import "./admin.css";

// 주요 업무(사용자 지시 2026-12-01). 키오스크 '업무로 찾기'에 분류별로 보인다. 저장을 눌러야 반영된다.
interface Row { key: number; category: string; name: string; teacher_ids: number[] }
interface RosterLite {
  offices: { id: number; name: string; active: boolean }[];
  teachers: { id: number; name: string; office_id: number; active: boolean }[];
}

let nextKey = 1;
const toRow = (d: Pick<Duty, "category" | "name" | "teacher_ids">): Row => ({ key: nextKey++, ...d });

export function AdminDutiesPage() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [saved, setSaved] = useState("");
  const [roster, setRoster] = useState<RosterLite | null>(null);
  const [msg, setMsg] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([get<{ duties: Duty[] }>("/admin/duties"), get<RosterLite>("/admin/roster")])
      .then(([d, r]) => {
        const rs = d.duties.map(toRow);
        setRows(rs);
        setSaved(JSON.stringify(rs.map(({ key: _k, ...x }) => x)));
        setRoster(r);
      })
      .catch(() => setMsg({ tone: "danger", text: "불러오지 못했습니다." }));
  }, []);

  if (!rows || !roster) return <main className="page wide admin"><AdminNav /><p className="muted">{msg?.text ?? "불러오는 중…"}</p></main>;

  const teachers = roster.teachers.filter((t) => t.active);
  const office = (id: number) => roster.offices.find((o) => o.id === id)?.name ?? "";
  const byId = new Map(teachers.map((t) => [t.id, t]));
  const body = rows.map(({ key: _k, ...x }) => ({ ...x, category: x.category.trim(), name: x.name.trim() }));
  const dirty = JSON.stringify(body) !== saved;
  const categories = [...new Set(rows.map((r) => r.category.trim()).filter(Boolean))];

  const update = (key: number, patch: Partial<Row>) => setRows(rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= rows.length) return;
    const next = [...rows];
    [next[i], next[j]] = [next[j], next[i]];
    setRows(next);
  };
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await put<{ duties: Duty[] }>("/admin/duties", { duties: body.filter((x) => x.category || x.name) });
      const rs = r.duties.map(toRow);
      setRows(rs);
      setSaved(JSON.stringify(rs.map(({ key: _k, ...x }) => x)));
      setMsg({ tone: "success", text: "저장했어요. 키오스크의 '업무로 찾기'에 바로 보여요." });
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "저장하지 못했습니다." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="page wide admin">
      <AdminNav />
      <div className="topbar"><h1>업무</h1></div>
      <p className="muted">
        학생이 키오스크의 '업무로 찾기'에서 고르는 주요 업무입니다. 분류별로 묶여 보이고, 업무를 누르면 담당 선생님 화면이 열립니다.
        담당 선생님이 다른 교무실에 계시면 'O교무실(위치)의 OOOT께 방문하세요'라고 안내합니다. 교무실 위치는 명단 화면에서 적습니다.
      </p>
      <datalist id="duty-categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
      <section className="card stack">
        {rows.length === 0 && <p className="muted">아직 업무가 없어요. '업무 추가'를 눌러 주세요.</p>}
        {rows.map((r, i) => (
          <div key={r.key} className="duty-row">
            <input className="input duty-cat" list="duty-categories" maxLength={50} value={r.category} placeholder="분류(예: 학적)"
              aria-label="분류" onChange={(e) => update(r.key, { category: e.target.value })} />
            <input className="input duty-name" maxLength={100} value={r.name} placeholder="업무(예: 전학·자퇴)"
              aria-label="업무" onChange={(e) => update(r.key, { name: e.target.value })} />
            <div className="duty-teachers">
              {r.teacher_ids.map((id) => (
                <button key={id} type="button" className="badge primary duty-chip" title="빼기"
                  onClick={() => update(r.key, { teacher_ids: r.teacher_ids.filter((x) => x !== id) })}>
                  {byId.get(id) ? tName(byId.get(id)!.name) : "(꺼진 선생님)"} ✕
                </button>
              ))}
              <select className="input" value="" aria-label="담당 선생님 추가"
                onChange={(e) => e.target.value && update(r.key, { teacher_ids: [...r.teacher_ids, Number(e.target.value)] })}>
                <option value="">+ 담당 선생님</option>
                {teachers.filter((t) => !r.teacher_ids.includes(t.id)).map((t) => (
                  <option key={t.id} value={t.id}>{tName(t.name)} · {office(t.office_id)}</option>
                ))}
              </select>
            </div>
            <div className="row">
              <button className="btn" onClick={() => move(i, -1)} disabled={i === 0} aria-label="위로">↑</button>
              <button className="btn" onClick={() => move(i, 1)} disabled={i === rows.length - 1} aria-label="아래로">↓</button>
              <button className="btn danger" onClick={() => setRows(rows.filter((x) => x.key !== r.key))}>삭제</button>
            </div>
          </div>
        ))}
        <div className="row">
          <button className="btn" onClick={() => setRows([...rows, toRow({ category: categories[categories.length - 1] ?? "", name: "", teacher_ids: [] })])}>
            + 업무 추가
          </button>
          <button className="btn primary" disabled={busy || !dirty} onClick={save}>저장</button>
          {dirty && <span className="muted">저장하지 않은 변경이 있어요.</span>}
        </div>
        {msg && <div className={`banner ${msg.tone}`} role="status">{msg.text}</div>}
      </section>
    </main>
  );
}
