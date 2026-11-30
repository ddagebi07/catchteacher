export type DeviceKind =
  | "teacher_agent" | "teacher_web" | "teacher_app" | "student_web" | "office_monitor" | "kiosk" | "board" | "admin";
export type PresenceStatus = "PRESENT" | "IN_CLASS" | "AWAY";
export type CallMode = "FREE" | "DND";
export type CallCategory = "question" | "consult" | "submit" | "etc";
export type CallStatus =
  | "PENDING" | "ACCEPTED_NOW" | "ACCEPTED_LATER" | "DECLINED" | "CANCELLED" | "EXPIRED" | "UNAVAILABLE";

export interface Me {
  device_kind: DeviceKind;
  label: string;
  student_id?: string | null;
  teacher?: { id: number; name: string; office_id: number } | null;
  office?: { id: number; name: string } | null;
}

export interface Office { id: number; name: string }

export interface TeacherStatus {
  id: number;
  name: string;
  office_id: number;
  status: PresenceStatus;
  call_mode: CallMode;
  callable: boolean;
  unresponsive: boolean;
}

export interface Seat { id?: number; teacher_id: number | null; label: string; x: number; y: number; w: number; h: number }

export interface CallInfo {
  id: string;
  teacher_id: number;
  teacher_name?: string;
  office_id?: number;
  category: CallCategory;
  status: CallStatus;
  created_at: string;
  expires_at: string;
  responded_at: string | null;
  student_id?: string | null;
  reachable?: boolean;
}

export interface Snapshot {
  server_time: string;
  device_kind: DeviceKind;
  // kiosk / student / admin
  home_office_id?: number | null;
  offices?: Office[];
  teachers?: TeacherStatus[];
  layouts?: Record<string, Seat[]>;
  calls: CallInfo[];
  // board
  office?: Office | null;
  // teacher
  teacher?: TeacherStatus | null;
}

export const CATEGORY_LABEL: Record<CallCategory, string> = {
  question: "질문",
  consult: "상담",
  submit: "제출",
  etc: "기타",
};

export const RESULT_LABEL: Record<CallStatus, string> = {
  PENDING: "기다리는 중",
  ACCEPTED_NOW: "지금 나갑니다",
  ACCEPTED_LATER: "5분 후에 나갑니다",
  DECLINED: "지금은 어려워요",
  CANCELLED: "취소됨",
  EXPIRED: "응답이 없었어요",
  UNAVAILABLE: "지금은 호출을 받을 수 없어요",
};
