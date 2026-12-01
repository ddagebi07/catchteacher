// 학급 전자칠판 자료 형식(docs/EBOARD_PLAN.md 9장). 서버 app/services/classday.py, student_calls.py, announcements.py와 같다.

export type Phase = "before" | "class" | "break" | "lunch" | "after" | "off";

export interface DaySlot {
  period_no: number;
  kind: "class" | "break" | "lunch" | "after";
  label: string;
  start: string;
  end: string;
  subject: string | null;
  teacher_name: string | null;
  place: string | null;
}

export interface DayState {
  phase: Phase;
  current: DaySlot | null;
  next_class: DaySlot | null;
  span_start: string | null;
  span_end: string | null;
  remaining_ratio: number | null;
  total_classes: number;
  last_end: string | null;
  slots: DaySlot[];
}

export interface Announcement {
  id: number;
  title: string;
  body: string;
  author_name: string;
  author_teacher_id: number | null;
  scope: "school" | "grade" | "class";
  grade: number | null;
  class_no: number | null;
  starts_at: string;
  ends_at: string;
  created_at: string;
}

export type StudentCallStatus = "PENDING" | "COMING" | "DONE" | "CANCELLED" | "EXPIRED";

export interface StudentCall {
  id: string;
  student_id: string;
  classroom_id: number;
  grade?: number;
  class_no?: number;
  class_label?: string;
  number: number;
  place_kind: "office" | "place";
  place_id: number | null;
  place_label: string;
  teacher_id: number | null;
  caller_name: string;
  status: StudentCallStatus;
  level: number;
  created_at: string;
  expires_at: string;
  responded_at: string | null;
  responded_via: string | null;
  closed_at: string | null;
}

export interface Meal { meal: string; dishes: string[]; kcal: string }
export interface ScheduleItem { date: string; name: string; kind: string }
export interface SitePublic { service_name: string; school_name: string; board_display: Record<string, unknown> }
export interface ClassroomRef { id: number; grade: number; class_no: number; label: string }

/** 칠판 snapshot(GET /classroom/today, SSE snapshot) */
export interface BoardView {
  server_time: string;
  site: SitePublic;
  classroom: ClassroomRef | null;
  day: DayState;
  announcements: Announcement[];
  student_calls: StudentCall[];
  meal: Meal[];
  schedule: ScheduleItem[];
}

export interface BoardState {
  device_id: number;
  label: string;
  online: boolean;
  last_seen_at: string | null;
  mode: "ticker" | "full" | "off" | null;
  overlay_ok: boolean | null;
  app_version: string | null;
  screen: string | null;
  reported_at: string | null;
}

export interface StaffClassroom extends ClassroomRef { boards: BoardState[]; online: boolean }

export interface StaffMeta {
  site: SitePublic;
  me: { teacher_id: number | null; name: string; can_admin: boolean };
  places: { id: number; name: string }[];
  office_place: string | null;
  classrooms: ClassroomRef[];
}

export const STUDENT_CALL_STATUS: Record<StudentCallStatus, { text: string; tone: "warning" | "success" | "neutral" | "danger" }> = {
  PENDING: { text: "기다리는 중", tone: "warning" },
  COMING: { text: "곧 갈게요", tone: "success" },
  DONE: { text: "왔어요", tone: "neutral" },
  CANCELLED: { text: "취소", tone: "neutral" },
  EXPIRED: { text: "응답 없음", tone: "danger" },
};

const TZ = "Asia/Seoul";
export const hhmm = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: TZ }) : "";

/** 남은 시간 '12분 30초' / '1시간 5분' */
export function remain(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  if (h) return `${h}시간 ${m}분`;
  if (m) return `${m}분 ${String(sec).padStart(2, "0")}초`;
  return `${sec}초`;
}

/** 지난 시간 '3분 전' */
export function elapsed(ms: number): string {
  const m = Math.floor(Math.max(0, ms) / 60000);
  return m < 1 ? "방금" : `${m}분 전`;
}

export const scopeText = (a: Pick<Announcement, "scope" | "grade" | "class_no">) =>
  a.scope === "school" ? "학교 전체" : a.scope === "grade" ? `${a.grade}학년` : `${a.grade}학년 ${a.class_no}반`;
