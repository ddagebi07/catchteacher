export type DeviceKind =
  | "teacher_agent" | "teacher_web" | "teacher_app" | "student_web" | "office_monitor" | "kiosk" | "board" | "admin" | "classroom";
export type PresenceStatus = "PRESENT" | "IN_CLASS" | "AWAY";
export type CallMode = "FREE" | "DND";
export type CallCategory = "question" | "consult" | "submit" | "etc";
/** 학교가 정한 규칙(관리 화면 '학교·학급'). 검사는 서버가 다시 한다. */
export interface Rules {
  /** 학번 정규식 */
  student_id_pattern: string;
  /** 학번 자릿수. 서버 설정으로 규칙을 직접 적은 학교는 null(자릿수를 모름) */
  student_id_length: number | null;
  categories: { code: CallCategory; label: string; enabled: boolean }[];
}
export type CallStatus =
  | "PENDING" | "ACCEPTED_NOW" | "ACCEPTED_LATER" | "DECLINED" | "CANCELLED" | "EXPIRED" | "UNAVAILABLE";

export interface Me {
  device_kind: DeviceKind;
  label: string;
  student_id?: string | null;
  teacher?: { id: number; name: string; office_id: number } | null;
  office?: { id: number; name: string } | null;
  can_admin?: boolean;
  classroom?: { id: number; grade: number; class_no: number; label: string } | null;
  /** 이 기기의 학교(한 서버에 여러 학교) */
  school?: { id: number; name: string } | null;
  /** 서버 운영자 기기(학교 추가 화면) */
  operator?: boolean;
}

export interface Office { id: number; name: string; location?: string | null }

/** 주요 업무(키오스크 '업무로 찾기') */
export interface Duty { id: number; category: string; name: string; teacher_ids: number[] }

export interface TeacherStatus {
  id: number;
  name: string;
  office_id: number;
  status: PresenceStatus;
  call_mode: CallMode;
  callable: boolean;
  /** 교사가 쓴 상태 메시지(예: 회의 중, 13시 복귀). 없으면 빈 문자열 */
  note?: string;
  note_until?: string | null;
  /** 수업 중일 때 수업하는 곳(시간표, 예: 1-1). 없으면 null */
  class_place?: string | null;
  /** 쉬는 시간이고 바로 앞 교시에 수업이 있었던 선생님(재실이지만 아직 안 돌아오셨을 수 있음). 서버가 정한다 */
  after_class?: boolean;
}

/** GET/PUT /teacher/presence */
export interface MyPresence {
  status: PresenceStatus;
  source: "manual" | "schedule" | "agent" | "hours" | "lunch" | "absence";
  call_mode: CallMode;
  callable: boolean;
  /** 직접 바꾼 재실이 끝나는 시각(다음 교시 경계). 시간표대로면 null */
  presence_expires_at?: string | null;
}

/** rot: 교사 책상 방향(시계 방향). 의자 쪽 0=아래, 90=왼쪽, 180=위, 270=오른쪽 */
export type Rot = 0 | 90 | 180 | 270;
export interface Seat {
  id?: number; teacher_id: number | null; label: string; x: number; y: number; w: number; h: number; rot?: Rot;
}
/** 교사 책상 고정 크기(0~1000 단위). 서버가 정한다. */
export interface DeskSize { w0: number; h0: number; w90: number; h90: number }

export interface CallInfo {
  id: string;
  teacher_id: number;
  teacher_name?: string;
  office_id?: number;
  category: CallCategory;
  /** 학교가 정한 용건 이름 */
  category_label: string;
  status: CallStatus;
  created_at: string;
  expires_at: string;
  responded_at: string | null;
  later_minutes?: number | null; // ACCEPTED_LATER일 때 'N분 뒤 나감'
  student_id?: string | null;
  reachable?: boolean;
}

export interface Snapshot {
  server_time: string;
  device_kind: DeviceKind;
  rules: Rules;
  // kiosk / student / admin
  home_office_id?: number | null;
  offices?: Office[];
  teachers?: TeacherStatus[];
  layouts?: Record<string, Seat[]>;
  duties?: Duty[];
  calls: CallInfo[];
  // board
  office?: Office | null;
  /** 음성 안내를 만드는 곳. polly면 서버 음성, 실패하면 브라우저 음성 */
  tts_engine?: "browser" | "polly";
  // teacher
  teacher?: TeacherStatus | null;
  /** 미리 줄선 학생(먼저 온 순). 확인을 누르거나 자정이 지나면 지워진다 */
  waitlist?: WaitlistItem[];
}

export interface WaitlistItem {
  id: number;
  student_id: string;
  created_at: string;
}

export const RESULT_LABEL: Record<CallStatus, string> = {
  PENDING: "기다리는 중",
  ACCEPTED_NOW: "지금 나갑니다",
  ACCEPTED_LATER: "잠시 뒤에 나갑니다",
  DECLINED: "지금은 어려워요",
  CANCELLED: "취소됨",
  EXPIRED: "응답이 없었어요",
  UNAVAILABLE: "지금은 호출을 받을 수 없어요",
};

/** 호출 결과 문구. '몇 분 뒤 나감'은 선생님이 정한 분을 넣는다(사용자 지시 2026-12-01). */
export function resultLabel(c: { status: CallStatus; later_minutes?: number | null }): string {
  if (c.status === "ACCEPTED_LATER") return `${c.later_minutes ?? 5}분 후에 나갑니다`;
  return RESULT_LABEL[c.status];
}
