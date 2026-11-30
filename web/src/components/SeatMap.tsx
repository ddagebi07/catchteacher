import type { Seat, TeacherStatus } from "../api/types";
import { noteText, statusView, tName } from "./common";
import "./seatmap.css";

/**
 * 교무실 자리 배치도. 좌표는 0~1000 단위라 화면 크기에 비례해 그린다.
 * 배치가 없으면 이름순 격자로 보여 준다.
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
  const byId = new Map(teachers.map((t) => [t.id, t]));
  if (seats.length === 0) {
    return (
      <div className={`seat-grid${big ? " big" : ""}`}>
        {teachers.map((t) => (
          <TeacherBox key={t.id} t={t} onPick={onPick} big={big} />
        ))}
        {teachers.length === 0 && <p className="muted">등록된 선생님이 없습니다.</p>}
      </div>
    );
  }
  return (
    <div className="seat-canvas" role="group" aria-label="교무실 자리 배치">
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
