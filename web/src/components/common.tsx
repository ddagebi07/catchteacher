import { useEffect, useState, type ReactNode } from "react";
import type { ConnState } from "../api/live";
import type { TeacherStatus } from "../api/types";

/** 상태는 색과 글자를 함께 쓴다(PLAN 6). */
export function statusView(t: Pick<TeacherStatus, "status" | "call_mode" | "unresponsive"> & { class_place?: string | null }): {
  text: string;
  tone: "success" | "primary" | "neutral" | "danger" | "warning";
} {
  // 시간표에 수업하는 곳이 있으면 '1-1 수업 중'(사용자 지시 2026-12-01)
  if (t.status === "IN_CLASS") return { text: t.class_place ? `${t.class_place} 수업 중` : "수업 중", tone: "primary" };
  if (t.status === "AWAY") return { text: "부재", tone: "neutral" };
  if (t.call_mode === "DND") return { text: "재실 · 호출불가", tone: "danger" };
  if (t.unresponsive) return { text: "재실 · 응답 어려움", tone: "warning" };
  return { text: "재실", tone: "success" };
}

/** 화면에 보이는 선생님 이름: 이름 뒤에 T(사용자 지정 2026-12-01). 음성 안내는 "선생님"으로 읽는다. */
export const tName = (name: string | undefined | null) => (name ? `${name}T` : "");

/** 상태 메시지와 자동 해제 시각. "회의 중 · 13:00까지" */
export function noteText(t: Pick<TeacherStatus, "note" | "note_until">): string {
  if (!t.note) return "";
  if (!t.note_until) return t.note;
  const until = new Date(t.note_until).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" });
  return `${t.note} · ${until}까지`;
}

export function StatusBadge({ t }: { t: Pick<TeacherStatus, "status" | "call_mode" | "unresponsive"> & { class_place?: string | null } }) {
  const v = statusView(t);
  return <span className={`badge ${v.tone}`}>{v.text}</span>;
}

export function ConnBanner({ conn }: { conn: ConnState }) {
  if (conn === "live" || conn === "connecting") return null;
  if (conn === "polling") return <div className="banner warning">다시 연결하는 중이에요. 그동안 화면은 10초마다 새로 고쳐져요.</div>;
  return <div className="banner warning" role="status">잠시만 기다려 주세요. 다시 연결하는 중이에요. 화면의 정보가 조금 늦을 수 있어요.</div>;
}

export function Sheet({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        {children}
      </div>
    </div>
  );
}

export function useClock(intervalMs = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), intervalMs);
    return () => window.clearInterval(t);
  }, [intervalMs]);
  return now;
}

export function elapsed(fromIso: string, now: Date) {
  const s = Math.max(0, Math.floor((now.getTime() - new Date(fromIso).getTime()) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** 화면 시계. 항상 24시간제, 학교 시각(서울). */
export function clockText(d: Date) {
  return d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" });
}

export function hhmm(iso: string) {
  // 학교 시각(서울)으로. 기기 시간대 설정이 틀려도 같게 보인다.
  return new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" });
}

/** 학번 규칙(사용자 지시 2026-12-01): 학년 1~3, 반 01~10, 번호 01~30. 서버의 STUDENT_ID_REGEX 기본값과 같다. */
export const validStudentId = (id: string) => /^[1-3](0[1-9]|10)(0[1-9]|[12]\d|30)$/.test(id);

/** 01012345678 → 010-1234-5678 */
export function phoneText(p: string): string {
  const d = p.replace(/\D/g, "");
  if (d.length === 11) return `${d.slice(0, 3)}-${d.slice(3, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `${d.slice(0, 3)}-${d.slice(3, 6)}-${d.slice(6)}`;
  return d;
}
