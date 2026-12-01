import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import type { Seat, TeacherStatus } from "../api/types";
import { noteText, statusView, tName } from "./common";
import "./seatmap.css";

/** 배치 좌표계: 0~1000, 캔버스 비율 16:10(서버 layout.CANVAS_ASPECT와 같음). */
const ASPECT = 1.6;
/** fill 모드에서 화면을 채우려고 가로·세로를 서로 다르게 늘리는 최대 배율. */
const MAX_STRETCH = 2.4;
/** fill 모드에서 자리 둘레에 남기는 여백(배치 좌표 단위). */
const CROP_PAD = 16;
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

// 모든 선생님의 글자 크기를 같게(사용자 지시 2026-12-01): 가장 작은 상자에 들어가는 가장 큰 크기 하나를 이름에, 그 비율로 상태에 쓴다.
const BADGE_RATIO = 0.68; // 상태 글자 / 이름 글자
const STATUS_LONG = 10; // '재실 · 응답 어려움'(가장 긴 상태 글자 수)
const STATUS_SPLIT = 6; // 두 줄로 나눴을 때 가장 긴 줄('응답 어려움')

interface Fit {
  fs: number;
  oneLine: boolean;
}

/** 한 상자(안쪽 w×h px)에 이름 글자 nameLen개와 가장 긴 상태를 담을 때의 글자 크기. 상태를 한 줄로 두는 쪽과 두 줄로 나누는 쪽 중 큰 쪽. */
function fitBox(w: number, h: number, nameLen: number): Fit {
  const byName = w / (nameLen + 0.9);
  const one = Math.min(byName, w / ((STATUS_LONG * 0.95 + 1.1) * BADGE_RATIO), (h - 6) / (1.1 + 1.25 * BADGE_RATIO));
  const two = Math.min(byName, w / ((STATUS_SPLIT * 0.95 + 1.1) * BADGE_RATIO), (h - 8) / (1.1 + 2.5 * BADGE_RATIO));
  return one >= two ? { fs: one, oneLine: true } : { fs: two, oneLine: false };
}

/** 모든 상자에 맞는 하나의 글자 크기와, 상자별 상태 줄 수. */
function uniformFit(boxes: { id: number; w: number; h: number; nameLen: number }[]): { fs: number; oneLine: Map<number, boolean> } {
  const oneLine = new Map<number, boolean>();
  let fs = 72;
  for (const b of boxes) {
    const f = fitBox(Math.max(1, b.w), Math.max(1, b.h), b.nameLen);
    oneLine.set(b.id, f.oneLine);
    fs = Math.min(fs, f.fs);
  }
  return { fs: Math.max(9, Math.floor(fs * 10) / 10), oneLine };
}

/**
 * 교무실 자리 배치도. 부모(세로 flex)가 준 공간에 스크롤 없이 한 번에 맞춰 그린다.
 * 좌표는 0~1000 단위라 화면 크기에 비례하고, 글자 크기도 배치도 폭(--u)에 비례한다.
 * 배치가 없으면 이름순 격자를 공간에 맞게 나눈다.
 * fill이면 빈 둘레를 잘라 자리가 있는 곳만 그리고, 화면 비율에 맞게 조금 늘려 공간을 최대한 채운다(키오스크, 2026-12-01).
 */
export function SeatMap({
  seats,
  teachers,
  onPick,
  big = false,
  fill = false,
}: {
  seats: Seat[];
  teachers: TeacherStatus[];
  onPick?: (t: TeacherStatus) => void;
  big?: boolean;
  fill?: boolean;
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
    const u = Math.min(cellW / 100, cellH / 60);
    const gridFit = uniformFit(teachers.map((t) => ({ id: t.id, w: cellW - 8 - 4, h: cellH - 8 - 4, nameLen: tName(t.name).length })));
    const style = {
      gridTemplateColumns: `repeat(${cols}, 1fr)`,
      gridTemplateRows: `repeat(${rows}, 1fr)`,
      "--u": `${u}px`,
      "--fs": `${gridFit.fs}px`,
    } as CSSProperties;
    return (
      <div ref={box.ref} className="seat-fit">
        {ready && (
          <div className={`seat-grid${big ? " big" : ""}`} style={style}>
            {teachers.map((t) => (
              <TeacherBox key={t.id} t={t} onPick={onPick} big={big} fill oneLine={gridFit.oneLine.get(t.id)} />
            ))}
            {teachers.length === 0 && <p className="muted">등록된 선생님이 없습니다.</p>}
          </div>
        )}
      </div>
    );
  }

  // 그릴 영역(배치 좌표). 기본은 전체 0~1000, fill이면 자리가 있는 곳만.
  let x0 = 0, y0 = 0, x1 = 1000, y1 = 1000;
  if (fill) {
    x0 = Math.max(0, Math.min(...seats.map((s) => s.x)) - CROP_PAD);
    y0 = Math.max(0, Math.min(...seats.map((s) => s.y)) - CROP_PAD);
    x1 = Math.min(1000, Math.max(...seats.map((s) => s.x + s.w)) + CROP_PAD);
    y1 = Math.min(1000, Math.max(...seats.map((s) => s.y + s.h)) + CROP_PAD);
  }
  const bw = Math.max(1, x1 - x0);
  const bh = Math.max(1, y1 - y0);
  // 영역의 실제 가로:세로(세로 1단위는 가로 1단위의 1/ASPECT 길이)
  const regionAspect = (ASPECT * bw) / bh;
  const boxAspect = box.h > 0 ? box.w / box.h : regionAspect;
  const aspect = fill ? Math.min(regionAspect * MAX_STRETCH, Math.max(regionAspect / MAX_STRETCH, boxAspect)) : regionAspect;
  const w = Math.min(box.w, box.h * aspect);
  const h = w / aspect;
  // 글자 단위: 가로·세로 중 덜 늘어난 쪽에 맞춘다
  const u = Math.min(w / bw, (h * ASPECT) / bh);
  // 상자 안쪽 크기(칸 여백 2.5u×2, 상자 안 여백 4px×2를 뺀다)로 모두에 맞는 글자 크기를 한 번에 정한다.
  const fit = uniformFit(
    seats.flatMap((s) => {
      const t = s.teacher_id != null ? byId.get(s.teacher_id) : undefined;
      if (!t) return [];
      return [{ id: t.id, w: (s.w / bw) * w - 5 * u - 8, h: (s.h / bh) * h - 5 * u - 8, nameLen: tName(t.name).length }];
    }),
  );
  const canvasStyle = { width: `${w}px`, height: `${h}px`, "--u": `${u}px`, "--fs": `${fit.fs}px` } as CSSProperties;
  const pos = (s: Seat) => ({
    left: `${((s.x - x0) / bw) * 100}%`,
    top: `${((s.y - y0) / bh) * 100}%`,
    width: `${(s.w / bw) * 100}%`,
    height: `${(s.h / bh) * 100}%`,
  });
  return (
    <div ref={box.ref} className="seat-fit">
      {ready && (
        <div className={`seat-canvas${big ? " big" : ""}`} style={canvasStyle} role="group" aria-label="교무실 자리 배치">
          {seats.map((s, i) => {
            const style = pos(s);
            const t = s.teacher_id != null ? byId.get(s.teacher_id) : undefined;
            if (!t) {
              return (
                <div key={s.id ?? i} className="seat fixture" style={style}>
                  <span style={{ "--n": s.label.length + 0.6 } as CSSProperties}>{s.label}</span>
                </div>
              );
            }
            return (
              <div key={s.id ?? i} className={`seat-slot rot-${s.rot ?? 0}`} style={style}>
                <TeacherBox t={t} onPick={onPick} big={big} fill oneLine={fit.oneLine.get(t.id)} />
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
  oneLine,
}: {
  t: TeacherStatus;
  onPick?: (t: TeacherStatus) => void;
  big?: boolean;
  fill?: boolean;
  oneLine?: boolean;
}) {
  const v = statusView(t);
  const cls = `seat teacher tone-${v.tone}${fill ? " fill" : ""}${big ? " big" : ""}`;
  // 글자는 상자 크기에 맞춰 줄어든다(--n: 글자 수 기준 폭). '재실 · 응답 어려움'은 두 줄로 나눠 잘리지 않게 한다.
  const name = tName(t.name);
  // 글자 크기는 배치도 전체가 같고(--fs), 상자가 넓으면 상태를 한 줄로, 좁으면 두 줄로 나눈다.
  const lines = oneLine ? [v.text] : v.text.split(" · ");
  const body = (
    <>
      <span className="seat-name">{name}</span>
      {lines.map((l) => (
        <span key={l} className={`badge ${v.tone}`}>{l}</span>
      ))}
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
