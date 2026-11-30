import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import type { Seat, TeacherStatus } from "../api/types";
import { noteText, statusView, tName } from "./common";
import "./seatmap.css";

/** 배치 좌표계: 0~1000, 캔버스 비율 16:10(서버 layout.CANVAS_ASPECT와 같음). */
const ASPECT = 1.6;
/** 배치가 없을 때 격자 칸의 가로:세로 목표 비율. */
const CELL_ASPECT = 1.5;

/** 부모가 준 공간의 크기. 화면이 바뀌면 다시 잰다. */
function useBoxSize() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, ...size };
}

/** 칸 n개를 w×h 안에 가장 크게 넣는 열 수. */
function bestColumns(n: number, w: number, h: number) {
  let best = 1;
  let bestSize = 0;
  for (let c = 1; c <= n; c++) {
    const rows = Math.ceil(n / c);
    const size = Math.min(w / c / CELL_ASPECT, h / rows);
    if (size > bestSize) {
      bestSize = size;
      best = c;
    }
  }
  return { cols: best, rows: Math.ceil(n / best) };
}

/**
 * 교무실 자리 배치도. 부모(세로 flex)가 준 공간에 스크롤 없이 한 번에 맞춰 그린다.
 * 좌표는 0~1000 단위라 화면 크기에 비례하고, 글자 크기도 배치도 폭(--u)에 비례한다.
 * 배치가 없으면 이름순 격자를 공간에 맞게 나눈다.
 */
export function SeatMap({
  seats,
  teachers,
  onPick,
  big = false,
}: {
  seats: Seat[];
  teachers: TeacherStatus[];
  onPick?: (t: TeacherStatus) => void;
  big?: boolean;
}) {
  const box = useBoxSize();
  const byId = new Map(teachers.map((t) => [t.id, t]));
  const ready = box.w > 0 && box.h > 0;

  if (seats.length === 0) {
    const n = Math.max(1, teachers.length);
    const { cols, rows } = bestColumns(n, box.w, box.h);
    const cellH = box.h / rows;
    const cellW = box.w / cols;
    // 칸 크기에 맞춘 글자 단위(배치도의 --u와 같은 뜻: 1000단위 폭 기준 1단위의 px)
    const u = Math.min(cellW / 160, cellH / 120);
    const style = {
      gridTemplateColumns: `repeat(${cols}, 1fr)`,
      gridTemplateRows: `repeat(${rows}, 1fr)`,
      "--u": `${u}px`,
    } as CSSProperties;
    return (
      <div ref={box.ref} className="seat-fit">
        {ready && (
          <div className={`seat-grid${big ? " big" : ""}`} style={style}>
            {teachers.map((t) => (
              <TeacherBox key={t.id} t={t} onPick={onPick} big={big} fill />
            ))}
            {teachers.length === 0 && <p className="muted">등록된 선생님이 없습니다.</p>}
          </div>
        )}
      </div>
    );
  }

  const w = Math.min(box.w, box.h * ASPECT);
  const h = w / ASPECT;
  const canvasStyle = { width: `${w}px`, height: `${h}px`, "--u": `${w / 1000}px` } as CSSProperties;
  return (
    <div ref={box.ref} className="seat-fit">
      {ready && (
        <div className={`seat-canvas${big ? " big" : ""}`} style={canvasStyle} role="group" aria-label="교무실 자리 배치">
          {seats.map((s, i) => {
            const style = { left: `${s.x / 10}%`, top: `${s.y / 10}%`, width: `${s.w / 10}%`, height: `${s.h / 10}%` };
            const t = s.teacher_id != null ? byId.get(s.teacher_id) : undefined;
            if (!t) {
              return (
                <div key={s.id ?? i} className="seat fixture" style={style}>
                  <span>{s.label}</span>
                </div>
              );
            }
            return (
              <div key={s.id ?? i} className={`seat-slot rot-${s.rot ?? 0}`} style={style}>
                <TeacherBox t={t} onPick={onPick} big={big} fill />
                <span className="seat-chair" aria-hidden />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function TeacherBox({
  t,
  onPick,
  big,
  fill,
}: {
  t: TeacherStatus;
  onPick?: (t: TeacherStatus) => void;
  big?: boolean;
  fill?: boolean;
}) {
  const v = statusView(t);
  const cls = `seat teacher tone-${v.tone}${fill ? " fill" : ""}${big ? " big" : ""}`;
  const body = (
    <>
      <span className="seat-name">{tName(t.name)}</span>
      <span className={`badge ${v.tone}`}>{v.text}</span>
      {t.note && <span className="seat-note">{t.note}</span>}
    </>
  );
  if (!onPick) return <div className={cls}>{body}</div>;
  return (
    <button type="button" className={cls} onClick={() => onPick(t)} aria-label={`${tName(t.name)}, ${v.text}${t.note ? `, ${noteText(t)}` : ""}`}>
      {body}
    </button>
  );
}
