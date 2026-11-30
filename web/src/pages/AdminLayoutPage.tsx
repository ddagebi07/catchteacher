import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get, put } from "../api/client";
import type { DeskSize, Office, Rot, Seat } from "../api/types";
import { AdminNav } from "../components/AdminNav";
import { tName } from "../components/common";
import "../components/seatmap.css";
import "./admin.css";

// 관리자 자리 배치 편집(위지윅). 교무실마다 상자를 끌어 놓고 선생님을 연결한다.
// 선생님 책상은 크기가 고정이고 90도씩 돌릴 수 있다(의자 쪽에 막대). 이름표 상자는 크기를 바꿀 수 있다.
// 좌표는 0~1000 단위(서버와 같음), 10 단위로 맞춘다.
const SNAP = 10;
const MIN = 40;

interface AdminTeacher { id: number; name: string; office_id: number }
type Drag = { idx: number; mode: "move" | "resize"; px: number; py: number; orig: Seat } | null;

const snap = (v: number) => Math.round(v / SNAP) * SNAP;
const DEFAULT_DESK: DeskSize = { w0: 160, h0: 192, w90: 120, h90: 256 };
const deskWH = (d: DeskSize, rot: Rot) => (rot === 0 || rot === 180 ? { w: d.w0, h: d.h0 } : { w: d.w90, h: d.h90 });
const CHAIR_SIDE: Record<Rot, string> = { 0: "아래", 90: "왼쪽", 180: "위", 270: "오른쪽" };
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function AdminLayoutPage() {
  const [offices, setOffices] = useState<Office[]>([]);
  const [teachers, setTeachers] = useState<AdminTeacher[]>([]);
  const [officeId, setOfficeId] = useState<number | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const [saved, setSaved] = useState<string>("[]");
  const [sel, setSel] = useState<number | null>(null);
  const [desk, setDesk] = useState<DeskSize>(DEFAULT_DESK);
  const [msg, setMsg] = useState<{ tone: "danger" | "success" | "warning"; text: string } | null>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag>(null);
  const dirty = JSON.stringify(seats) !== saved;

  useEffect(() => {
    (async () => {
      try {
        const [o, t] = await Promise.all([get<Office[]>("/offices"), get<AdminTeacher[]>("/admin/teachers")]);
        setOffices(o);
        setTeachers(t);
        if (o[0]) setOfficeId(o[0].id);
      } catch (e) {
        setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "불러오지 못했습니다." });
      }
    })();
  }, []);

  const load = useCallback(async (id: number) => {
    const l = await get<{ seats: Seat[]; desk: DeskSize }>(`/offices/${id}/layout`);
    setDesk(l.desk);
    const s = l.seats.map(({ teacher_id, label, x, y, w, h, rot }) => ({ teacher_id, label, x, y, w, h, rot: rot ?? 0 }));
    setSeats(s);
    setSaved(JSON.stringify(s));
    setSel(null);
  }, []);

  useEffect(() => {
    if (officeId != null) load(officeId).catch(() => setMsg({ tone: "danger", text: "배치를 불러오지 못했습니다." }));
  }, [officeId, load]);

  const officeTeachers = teachers.filter((t) => t.office_id === officeId);
  const placed = new Set(seats.map((s) => s.teacher_id).filter((x): x is number => x != null));
  const unplaced = officeTeachers.filter((t) => !placed.has(t.id));
  const nameOf = (id: number | null) => tName(teachers.find((t) => t.id === id)?.name);

  const update = (idx: number, patch: Partial<Seat>) =>
    setSeats((ss) => ss.map((s, i) => (i === idx ? { ...s, ...patch } : s)));

  const add = (teacher_id: number | null, label = "") => {
    // 비어 있는 자리를 대충 찾는다: 왼쪽 위부터 격자로
    const { w, h } = teacher_id != null ? deskWH(desk, 0) : { w: 150, h: 120 };
    let x = 20, y = 20;
    outer: for (y = 20; y + h <= 1000; y += h + 20) {
      for (x = 20; x + w <= 1000; x += w + 20) {
        if (!seats.some((s) => x < s.x + s.w && s.x < x + w && y < s.y + s.h && s.y < y + h)) break outer;
      }
    }
    if (y + h > 1000) { x = 20; y = 20; }
    setSeats((ss) => [...ss, { teacher_id, label, x, y, w, h, rot: 0 }]);
    setSel(seats.length);
  };

  const onPointerDown = (e: React.PointerEvent, idx: number, mode: "move" | "resize") => {
    e.preventDefault();
    e.stopPropagation();
    (e.target as Element).setPointerCapture(e.pointerId);
    drag.current = { idx, mode, px: e.clientX, py: e.clientY, orig: seats[idx] };
    setSel(idx);
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    const el = canvas.current;
    if (!d || !el) return;
    const r = el.getBoundingClientRect();
    const dx = ((e.clientX - d.px) / r.width) * 1000;
    const dy = ((e.clientY - d.py) / r.height) * 1000;
    const o = d.orig;
    if (d.mode === "move") {
      update(d.idx, { x: clamp(snap(o.x + dx), 0, 1000 - o.w), y: clamp(snap(o.y + dy), 0, 1000 - o.h) });
    } else {
      update(d.idx, { w: clamp(snap(o.w + dx), MIN, 1000 - o.x), h: clamp(snap(o.h + dy), MIN, 1000 - o.y) });
    }
  };
  const onPointerUp = () => (drag.current = null);

  /** 책상을 시계 방향으로 90도. 크기는 고정이라 가로·세로만 바뀌고, 배치도 밖으로 나가지 않게 당긴다. */
  const rotate = (idx: number) => {
    const s = seats[idx];
    if (s.teacher_id == null) return;
    const rot = (((s.rot ?? 0) + 90) % 360) as Rot;
    const { w, h } = deskWH(desk, rot);
    // 가운데를 유지
    const cx = s.x + s.w / 2, cy = s.y + s.h / 2;
    update(idx, { rot, w, h, x: clamp(snap(cx - w / 2), 0, 1000 - w), y: clamp(snap(cy - h / 2), 0, 1000 - h) });
  };

  /** 선생님을 붙이면 책상 크기로, 떼면 지금 크기의 이름표 상자로 */
  const setTeacher = (idx: number, teacher_id: number | null) => {
    const s = seats[idx];
    if (teacher_id == null) return update(idx, { teacher_id, rot: 0 });
    const rot = s.teacher_id != null ? s.rot ?? 0 : 0;
    const { w, h } = deskWH(desk, rot);
    update(idx, { teacher_id, rot, w, h, x: clamp(s.x, 0, 1000 - w), y: clamp(s.y, 0, 1000 - h) });
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (sel == null) return;
    const s = seats[sel];
    const step = e.shiftKey ? 50 : SNAP;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step],
    };
    if (moves[e.key]) {
      e.preventDefault();
      const [dx, dy] = moves[e.key];
      update(sel, { x: clamp(s.x + dx, 0, 1000 - s.w), y: clamp(s.y + dy, 0, 1000 - s.h) });
    } else if (e.key === "r" || e.key === "R") {
      e.preventDefault();
      rotate(sel);
    } else if (e.key === "Delete") {
      setSeats((ss) => ss.filter((_, i) => i !== sel));
      setSel(null);
    }
  };

  const save = async () => {
    if (officeId == null) return;
    setMsg(null);
    try {
      await put(`/admin/offices/${officeId}/layout`, { seats });
      setSaved(JSON.stringify(seats));
      setMsg({ tone: "success", text: "저장했어요. 복도와 교무실 화면에 바로 반영됩니다." });
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "저장하지 못했습니다." });
    }
  };

  const switchOffice = (id: number) => {
    if (dirty) {
      setMsg({ tone: "warning", text: "저장하지 않은 변경이 있어요. 저장하거나 되돌린 뒤 다른 교무실로 가세요." });
      return;
    }
    setMsg(null);
    setOfficeId(id);
  };

  const s = sel != null ? seats[sel] : null;
  return (
    <main className="page wide admin">
      <AdminNav />
      <div className="topbar">
        <h1>교무실 자리 배치</h1>
        <div className="row">
          {dirty && <span className="badge warning">저장 안 됨</span>}
          <button className="btn" disabled={!dirty} onClick={() => officeId != null && load(officeId)}>되돌리기</button>
          <button className="btn primary" disabled={!dirty} onClick={save}>저장</button>
        </div>
      </div>
      <div className="tabs" role="tablist">
        {offices.map((o) => (
          <button key={o.id} role="tab" aria-selected={o.id === officeId} onClick={() => switchOffice(o.id)}>{o.name}</button>
        ))}
      </div>
      {msg && <div className={`banner ${msg.tone}`} role="status">{msg.text}</div>}

      <div className="admin-body">
        <div
          ref={canvas}
          className="seat-canvas admin-canvas"
          tabIndex={0}
          onKeyDown={onKey}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerDown={() => setSel(null)}
          aria-label="배치도. 상자를 끌어 옮깁니다. 책상은 R로 돌리고, 이름표 상자는 오른쪽 아래 모서리로 크기를 바꿉니다. 방향키로 옮기고 Delete로 지웁니다."
        >
          {seats.map((st, i) => (
            <div
              key={i}
              className={`admin-box rot-${st.rot ?? 0}${i === sel ? " selected" : ""}${st.teacher_id == null ? " fixture" : ""}`}
              style={{ left: `${st.x / 10}%`, top: `${st.y / 10}%`, width: `${st.w / 10}%`, height: `${st.h / 10}%` }}
              onPointerDown={(e) => onPointerDown(e, i, "move")}
            >
              <span>{st.teacher_id != null ? nameOf(st.teacher_id) : st.label || "이름표"}</span>
              {st.teacher_id == null ? (
                <span className="admin-handle" onPointerDown={(e) => onPointerDown(e, i, "resize")} aria-hidden />
              ) : (
                <span className="seat-chair" aria-hidden />
              )}
            </div>
          ))}
        </div>

        <aside className="stack admin-side">
          <section className="card stack">
            <h2>배치할 선생님</h2>
            {unplaced.length === 0 && <p className="muted">모두 배치했어요.</p>}
            <div className="row">
              {unplaced.map((t) => (
                <button key={t.id} className="btn" onClick={() => add(t.id)}>+ {tName(t.name)}</button>
              ))}
            </div>
            <button className="btn" onClick={() => add(null, "출입문")}>+ 이름표 상자(출입문, 창문 등)</button>
          </section>

          {s && sel != null && (
            <section className="card stack" aria-label="선택한 상자">
              <h2>선택한 상자</h2>
              <label className="stack">
                <span className="muted">선생님</span>
                <select
                  className="input"
                  value={s.teacher_id ?? ""}
                  onChange={(e) => setTeacher(sel, e.target.value ? Number(e.target.value) : null)}
                >
                  <option value="">(선생님 없음 · 이름표만)</option>
                  {officeTeachers
                    .filter((t) => t.id === s.teacher_id || !placed.has(t.id))
                    .map((t) => <option key={t.id} value={t.id}>{tName(t.name)}</option>)}
                </select>
              </label>
              {s.teacher_id == null && (
                <label className="stack">
                  <span className="muted">이름표</span>
                  <input className="input" maxLength={30} value={s.label} onChange={(e) => update(sel, { label: e.target.value })} />
                </label>
              )}
              {s.teacher_id != null && (
                <div className="row">
                  <button className="btn" onClick={() => rotate(sel)}>↻ 90° 돌리기 (R)</button>
                  <span className="muted">의자 쪽: {CHAIR_SIDE[s.rot ?? 0]}</span>
                </div>
              )}
              <p className="muted">
                위치 {s.x}, {s.y}{s.teacher_id == null ? ` · 크기 ${s.w}×${s.h}` : " · 책상 크기 고정"} (0~1000)
              </p>
              <button className="btn danger" onClick={() => { setSeats((ss) => ss.filter((_, i) => i !== sel)); setSel(null); }}>
                상자 지우기
              </button>
            </section>
          )}
          <p className="muted">배치가 없는 교무실은 복도 화면에서 이름순 격자로 보여요.</p>
        </aside>
      </div>
    </main>
  );
}
