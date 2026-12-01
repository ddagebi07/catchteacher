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
// 여러 상자 선택: Shift·Ctrl 클릭, 빈 곳에서 끌어 사각형으로 고르기, Ctrl+A. 고른 상자는 한 묶음으로 움직인다.
// 달라붙기: 다른 상자의 왼쪽·가운데·오른쪽(위·가운데·아래) 선에 가까워지면 붙고 안내선을 보여 준다. Alt를 누르면 격자로만 맞춘다.
const SNAP = 10;
const MIN = 40;
const NEAR = 12;

interface AdminTeacher { id: number; name: string; office_id: number }
type Drag = { idx: number; mode: "move" | "resize"; px: number; py: number; origs: [number, Seat][] } | null;
type Marquee = { x0: number; y0: number; x1: number; y1: number; base: number[] };
interface Guides { x: number[]; y: number[] }

/** 한 축에서 묶음의 시작·가운데·끝을 targets에 붙인다. 가까운 선이 없으면 시작점을 격자에 맞춘다. */
function snapAxis(lo: number, hi: number, targets: number[], useObjects: boolean): { delta: number; line: number | null } {
  if (useObjects) {
    let best: { delta: number; line: number } | null = null;
    for (const c of [lo, (lo + hi) / 2, hi]) {
      for (const t of targets) {
        const d = t - c;
        if (Math.abs(d) <= NEAR && (!best || Math.abs(d) < Math.abs(best.delta))) best = { delta: d, line: t };
      }
    }
    if (best) return best;
  }
  return { delta: snap(lo) - lo, line: null };
}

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
  const [sel, setSel] = useState<number[]>([]);
  const [guides, setGuides] = useState<Guides>({ x: [], y: [] });
  const [marquee, setMarquee] = useState<Marquee | null>(null);
  const [desk, setDesk] = useState<DeskSize>(DEFAULT_DESK);
  const [msg, setMsg] = useState<{ tone: "danger" | "success" | "warning"; text: string } | null>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag>(null);
  const marqueeRef = useRef<Marquee | null>(null);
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
    setSel([]);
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
    setSel([seats.length]);
  };

  const unitsOf = (e: React.PointerEvent) => {
    const r = canvas.current!.getBoundingClientRect();
    return { x: ((e.clientX - r.left) / r.width) * 1000, y: ((e.clientY - r.top) / r.height) * 1000 };
  };

  const onPointerDown = (e: React.PointerEvent, idx: number, mode: "move" | "resize") => {
    e.preventDefault();
    e.stopPropagation();
    canvas.current?.focus();
    (e.target as Element).setPointerCapture(e.pointerId);
    let next = [idx];
    if (mode === "move") {
      if (e.shiftKey || e.ctrlKey || e.metaKey) {
        // 고른 상자에 더하거나 뺀다. 뺄 때는 끌기를 시작하지 않는다.
        if (sel.includes(idx)) {
          setSel(sel.filter((i) => i !== idx));
          return;
        }
        next = [...sel, idx];
      } else if (sel.includes(idx)) {
        next = sel; // 이미 고른 묶음을 잡으면 묶음 그대로 옮긴다
      }
    }
    setSel(next);
    drag.current = { idx, mode, px: e.clientX, py: e.clientY, origs: next.map((i) => [i, seats[i]]) };
  };

  const onCanvasDown = (e: React.PointerEvent) => {
    canvas.current?.focus();
    canvas.current?.setPointerCapture(e.pointerId);
    const { x, y } = unitsOf(e);
    const base = e.shiftKey || e.ctrlKey || e.metaKey ? sel : [];
    if (!base.length) setSel([]);
    const m = { x0: x, y0: y, x1: x, y1: y, base };
    marqueeRef.current = m;
    setMarquee(m);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const el = canvas.current;
    if (!el) return;
    const mq = marqueeRef.current;
    if (mq) {
      const { x, y } = unitsOf(e);
      const m = { ...mq, x1: x, y1: y };
      marqueeRef.current = m;
      setMarquee(m);
      const [l, r] = [Math.min(m.x0, m.x1), Math.max(m.x0, m.x1)];
      const [t, b] = [Math.min(m.y0, m.y1), Math.max(m.y0, m.y1)];
      const hit = seats.flatMap((s, i) => (s.x < r && l < s.x + s.w && s.y < b && t < s.y + s.h ? [i] : []));
      setSel([...new Set([...m.base, ...hit])]);
      return;
    }
    const d = drag.current;
    if (!d) return;
    const r = el.getBoundingClientRect();
    const dx = ((e.clientX - d.px) / r.width) * 1000;
    const dy = ((e.clientY - d.py) / r.height) * 1000;
    if (d.mode === "resize") {
      const o = d.origs[0][1];
      update(d.idx, { w: clamp(snap(o.w + dx), MIN, 1000 - o.x), h: clamp(snap(o.h + dy), MIN, 1000 - o.y) });
      return;
    }
    // 묶음 전체의 바깥 상자를 기준으로 움직이고, 다른(고르지 않은) 상자의 선에 붙인다.
    const moving = new Set(d.origs.map(([i]) => i));
    const lo = { x: Math.min(...d.origs.map(([, s]) => s.x)), y: Math.min(...d.origs.map(([, s]) => s.y)) };
    const hi = { x: Math.max(...d.origs.map(([, s]) => s.x + s.w)), y: Math.max(...d.origs.map(([, s]) => s.y + s.h)) };
    const others = seats.filter((_, i) => !moving.has(i));
    const free = !e.altKey;
    const xs = [0, 500, 1000, ...others.flatMap((s) => [s.x, s.x + s.w / 2, s.x + s.w])];
    const ys = [0, 500, 1000, ...others.flatMap((s) => [s.y, s.y + s.h / 2, s.y + s.h])];
    const sx = snapAxis(lo.x + dx, hi.x + dx, xs, free);
    const sy = snapAxis(lo.y + dy, hi.y + dy, ys, free);
    // 서버는 정수만 받는다. 가운데 선에 붙일 때 .5가 생기므로 반올림한다.
    const mx = Math.round(clamp(dx + sx.delta, -lo.x, 1000 - hi.x));
    const my = Math.round(clamp(dy + sy.delta, -lo.y, 1000 - hi.y));
    const at = new Map(d.origs);
    setSeats((ss) => ss.map((s, i) => (at.has(i) ? { ...s, x: at.get(i)!.x + mx, y: at.get(i)!.y + my } : s)));
    // 맞춰진 선만 안내선으로 보여 준다(경계에 막혀 어긋났으면 숨김)
    const lit = (line: number | null, a: number, b: number) =>
      line != null && [a, (a + b) / 2, b].some((c) => Math.abs(c - line) < 1) ? [line] : [];
    setGuides({ x: lit(sx.line, lo.x + mx, hi.x + mx), y: lit(sy.line, lo.y + my, hi.y + my) });
  };
  const onPointerUp = () => {
    drag.current = null;
    marqueeRef.current = null;
    setMarquee(null);
    setGuides({ x: [], y: [] });
  };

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

  const removeSelected = () => {
    const gone = new Set(sel);
    setSeats((ss) => ss.filter((_, i) => !gone.has(i)));
    setSel([]);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A")) {
      e.preventDefault();
      setSel(seats.map((_, i) => i));
      return;
    }
    if (e.key === "Escape") return setSel([]);
    if (!sel.length) return;
    const step = e.shiftKey ? 50 : SNAP;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step],
    };
    if (moves[e.key]) {
      e.preventDefault();
      const [dx, dy] = moves[e.key];
      const picked = sel.map((i) => seats[i]);
      const mx = clamp(dx, -Math.min(...picked.map((s) => s.x)), 1000 - Math.max(...picked.map((s) => s.x + s.w)));
      const my = clamp(dy, -Math.min(...picked.map((s) => s.y)), 1000 - Math.max(...picked.map((s) => s.y + s.h)));
      const chosen = new Set(sel);
      setSeats((ss) => ss.map((s, i) => (chosen.has(i) ? { ...s, x: s.x + mx, y: s.y + my } : s)));
    } else if ((e.key === "r" || e.key === "R") && sel.length === 1) {
      e.preventDefault();
      rotate(sel[0]);
    } else if (e.key === "Delete") {
      removeSelected();
    }
  };

  const save = async () => {
    if (officeId == null) return;
    setMsg(null);
    try {
      // 어떤 경로로든 소수가 섞여도 정수로 보낸다(서버 검사: 0~999)
      const whole = seats.map((q) => ({ ...q, x: Math.round(q.x), y: Math.round(q.y), w: Math.round(q.w), h: Math.round(q.h) }));
      await put(`/admin/offices/${officeId}/layout`, { seats: whole });
      setSeats(whole);
      setSaved(JSON.stringify(whole));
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

  const one = sel.length === 1 ? sel[0] : null;
  const s = one != null ? seats[one] : null;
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
          onPointerDown={onCanvasDown}
          aria-label="배치도. 상자를 끌어 옮깁니다. Shift 클릭이나 빈 곳에서 끌어 여러 상자를 고르면 함께 움직입니다. 책상은 R로 돌리고, 이름표 상자는 오른쪽 아래 모서리로 크기를 바꿉니다. 방향키로 옮기고 Delete로 지웁니다."
        >
          {seats.map((st, i) => (
            <div
              key={i}
              className={`admin-box rot-${st.rot ?? 0}${sel.includes(i) ? " selected" : ""}${st.teacher_id == null ? " fixture" : ""}`}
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
          {guides.x.map((x) => <span key={`gx${x}`} className="admin-guide v" style={{ left: `${x / 10}%` }} aria-hidden />)}
          {guides.y.map((y) => <span key={`gy${y}`} className="admin-guide h" style={{ top: `${y / 10}%` }} aria-hidden />)}
          {marquee && (
            <span
              className="admin-marquee"
              style={{
                left: `${Math.min(marquee.x0, marquee.x1) / 10}%`, top: `${Math.min(marquee.y0, marquee.y1) / 10}%`,
                width: `${Math.abs(marquee.x1 - marquee.x0) / 10}%`, height: `${Math.abs(marquee.y1 - marquee.y0) / 10}%`,
              }}
              aria-hidden
            />
          )}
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

          {sel.length > 1 && (
            <section className="card stack" aria-label="고른 상자 묶음">
              <h2>{sel.length}개 고름</h2>
              <p className="muted">끌거나 방향키로 한꺼번에 옮겨요. Esc로 선택을 풀어요.</p>
              <button className="btn danger" onClick={removeSelected}>고른 {sel.length}개 지우기</button>
            </section>
          )}
          {s && one != null && (
            <section className="card stack" aria-label="선택한 상자">
              <h2>선택한 상자</h2>
              <label className="stack">
                <span className="muted">선생님</span>
                <select
                  className="input"
                  value={s.teacher_id ?? ""}
                  onChange={(e) => setTeacher(one, e.target.value ? Number(e.target.value) : null)}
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
                  <input className="input" maxLength={30} value={s.label} onChange={(e) => update(one, { label: e.target.value })} />
                </label>
              )}
              {s.teacher_id != null && (
                <div className="row">
                  <button className="btn" onClick={() => rotate(one)}>↻ 90° 돌리기 (R)</button>
                  <span className="muted">의자 쪽: {CHAIR_SIDE[s.rot ?? 0]}</span>
                </div>
              )}
              <p className="muted">
                위치 {s.x}, {s.y}{s.teacher_id == null ? ` · 크기 ${s.w}×${s.h}` : " · 책상 크기 고정"} (0~1000)
              </p>
              <button className="btn danger" onClick={() => { removeSelected(); }}>
                상자 지우기
              </button>
            </section>
          )}
          <p className="muted">여러 상자는 Shift 클릭이나 빈 곳에서 끌어 고르면 함께 움직여요. 다른 상자 선에 가까워지면 달라붙고, Alt를 누르면 격자로만 맞춰요.</p>
          <p className="muted">배치가 없는 교무실은 복도 화면에서 이름순 격자로 보여요.</p>
        </aside>
      </div>
    </main>
  );
}
