import { useEffect, useMemo, useRef, useState } from "react";
import { post } from "../api/client";
import { useLive } from "../api/live";
import {
  type BoardView, type DaySlot, type StudentCall, elapsed, hhmm, remain, scopeText,
} from "../api/eboard";
import { ConnBanner } from "../components/common";
import "./classroom.css";

/**
 * 학급 전자칠판 화면(docs/EBOARD_PLAN.md 7.1). 명세 6.3 배치: Header / Timetable / Main / Announcement / Schedule / Notification.
 * - 모드: full(전체 배치) / ticker(한 줄 띠). Android 앱(classroom-android)이 '다른 앱 위 표시' 창에 이 화면을 띄우고,
 *   window.CatchBoard.setMode로 창 크기를 바꾼다. 일반 브라우저에서는 full만 쓴다.
 * - 판정(교시, 호출 단계, 공지 만료)은 서버가 한다. 초 단위 표시만 서버 시각 차이를 보정해 여기서 센다.
 * - 전자칠판은 잠그지 않는다(사용자 지시 2026-12-01).
 */

type Mode = "full" | "ticker";
interface Bridge {
  setMode?(mode: Mode): void;
  overlayGranted?(): boolean;
  appVersion?(): string;
}
declare global {
  interface Window { CatchBoard?: Bridge }
}

const STATUS_EVERY_MS = 30_000;
const ROTATE_MS = 8_000;
const PAGE = 3;
const TZ = "Asia/Seoul";

function useNow(offsetMs: number) {
  const [now, setNow] = useState(() => Date.now() + offsetMs);
  useEffect(() => {
    setNow(Date.now() + offsetMs);
    const t = window.setInterval(() => setNow(Date.now() + offsetMs), 1000);
    return () => window.clearInterval(t);
  }, [offsetMs]);
  return now;
}

export function ClassroomPage() {
  const { snap, conn } = useLive();
  const view = snap as unknown as BoardView | null;
  const bridge = window.CatchBoard;
  const offset = useMemo(() => (view ? new Date(view.server_time).getTime() - Date.now() : 0), [view]);
  const now = useNow(offset);

  // 수업 전에는 전체 시간표(full), 그 밖에는 띠(ticker). 선생님이 펼치거나 접으면 다음 교시 경계까지 그대로.
  const phase = view?.day.phase;
  const [manual, setManual] = useState<Mode | null>(null);
  useEffect(() => setManual(null), [phase, view?.day.current?.period_no]);
  const auto: Mode = !bridge ? "full" : phase === "before" ? "full" : "ticker";
  const mode = manual ?? auto;
  useEffect(() => bridge?.setMode?.(mode), [bridge, mode]);

  // 상태 보고(관리 화면의 칠판 목록)
  const modeRef = useRef(mode);
  modeRef.current = mode;
  useEffect(() => {
    const send = () =>
      post("/classroom/status", {
        mode: modeRef.current,
        overlay_ok: bridge?.overlayGranted?.() ?? false,
        app_version: (bridge?.appVersion?.() ?? "web").slice(0, 30),
        screen: `${window.innerWidth}x${window.innerHeight}`.slice(0, 30),
      }).catch(() => undefined);
    send();
    const t = window.setInterval(send, STATUS_EVERY_MS);
    return () => window.clearInterval(t);
  }, [bridge, mode]);

  if (!view) return <div className="cb-loading">불러오는 중…</div>;
  if (!view.classroom) return <div className="cb-loading">이 칠판의 학급이 정해지지 않았습니다. 관리자에게 알려 주세요.</div>;

  // 공지는 ends_at이 지나면 스스로 숨긴다(연결이 끊겨도 지난 공지를 보이지 않음).
  const notices = view.announcements.filter((a) => new Date(a.ends_at).getTime() > now);
  const calls = view.student_calls.filter((c) => c.status === "PENDING" || c.status === "COMING");
  const coming = (c: StudentCall) => post(`/classroom/student-calls/${c.id}/coming`).catch(() => undefined);

  return mode === "ticker" ? (
    <Ticker view={view} now={now} notices={notices} calls={calls} onComing={coming} onExpand={() => setManual("full")} conn={conn} />
  ) : (
    <Full view={view} now={now} notices={notices} calls={calls} onComing={coming}
      onCollapse={bridge ? () => setManual("ticker") : undefined} conn={conn} />
  );
}

interface PartProps {
  view: BoardView;
  now: number;
  notices: BoardView["announcements"];
  calls: StudentCall[];
  onComing: (c: StudentCall) => void;
  conn: ReturnType<typeof useLive>["conn"];
}

function Countdown({ view, now }: { view: BoardView; now: number }) {
  const d = view.day;
  if (!d.span_end) return null;
  const end = new Date(d.span_end).getTime();
  const start = d.span_start ? new Date(d.span_start).getTime() : null;
  const ratio = start != null && end > start ? Math.max(0, Math.min(1, (end - now) / (end - start))) : null;
  const label = d.phase === "class" ? "끝까지" : "다음 수업까지";
  return (
    <div className="cb-count">
      <span className="cb-count-label">{label}</span>
      <strong className="cb-count-time">{remain(end - now)}</strong>
      {ratio != null && (
        <div className="cb-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio * 100)}
          aria-label={`${label} 남은 비율`}>
          <div className="cb-bar-fill" style={{ width: `${ratio * 100}%` }} />
        </div>
      )}
    </div>
  );
}

const lessonText = (s: DaySlot | null) =>
  s ? [`${s.label}`, s.subject, s.teacher_name, s.place].filter(Boolean).join(" · ") : "";

function phaseTitle(view: BoardView): string {
  const d = view.day;
  switch (d.phase) {
    case "class": return lessonText(d.current);
    case "break": return "쉬는 시간";
    case "lunch": return "점심시간";
    case "before": return "수업 전";
    case "after": return "오늘 수업이 끝났어요";
    default: return "오늘은 수업이 없어요";
  }
}

function CallCard({ c, now, onComing, compact }: { c: StudentCall; now: number; onComing: (c: StudentCall) => void; compact?: boolean }) {
  const isComing = c.status === "COMING";
  return (
    <div className={`cb-call ${isComing ? "coming" : ""} ${compact ? "compact" : ""}`} role="alert">
      <div className="cb-call-who">
        <strong className="cb-call-id">{c.student_id}</strong>
        <span>{c.place_label}(으)로 와 주세요</span>
      </div>
      <div className="cb-call-meta">
        {c.caller_name}T · {hhmm(c.created_at)} · {elapsed(now - new Date(c.created_at).getTime())}
      </div>
      {isComing ? (
        <span className="badge success">곧 갈게요 · {hhmm(c.responded_at)}</span>
      ) : (
        <button className="btn primary cb-call-btn" onClick={() => onComing(c)}>곧 갈게요</button>
      )}
    </div>
  );
}

function useRotation(count: number) {
  const [start, setStart] = useState(0);
  useEffect(() => {
    if (count <= PAGE) { setStart(0); return; }
    const t = window.setInterval(() => setStart((s) => (s + PAGE >= count ? 0 : s + PAGE)), ROTATE_MS);
    return () => window.clearInterval(t);
  }, [count]);
  return Math.min(start, Math.max(0, count - 1));
}

function Full({ view, now, notices, calls, onComing, onCollapse, conn }: PartProps & { onCollapse?: () => void }) {
  const d = view.day;
  const start = useRotation(notices.length);
  const shown = notices.slice(start, start + PAGE);
  const date = new Date(now);
  const dateText = date.toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short", timeZone: TZ });
  const timeText = date.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: TZ });
  const room = view.classroom!;
  return (
    <div className="cb-full">
      <header className="cb-header">
        <div className="cb-brand">
          {view.site.service_name && <span className="cb-service">{view.site.service_name}</span>}
          {view.site.school_name && <span>{view.site.school_name}</span>}
          <strong>{room.grade}학년 {room.class_no}반</strong>
        </div>
        <div className="cb-clock"><span>{dateText}</span><strong>{timeText}</strong></div>
        {onCollapse && <button className="btn" onClick={onCollapse}>접기</button>}
      </header>
      <ConnBanner conn={conn} />
      <div className="cb-grid">
        <section className="card cb-timetable" aria-label="오늘 시간표">
          <h2>오늘 시간표</h2>
          <ol className="cb-lessons">
            {d.slots.filter((s) => s.kind === "class").map((s) => {
              const on = d.current?.period_no === s.period_no;
              return (
                <li key={s.period_no} className={on ? "on" : ""}>
                  <span className="cb-lesson-no">{s.label}</span>
                  <span className="cb-lesson-subject">{s.subject ?? "-"}</span>
                  <span className="muted">{[s.teacher_name, s.place].filter(Boolean).join(" · ")}</span>
                  <span className="muted">{hhmm(s.start)}–{hhmm(s.end)}</span>
                </li>
              );
            })}
          </ol>
          {d.total_classes > 0 && <p className="muted">오늘 {d.total_classes}교시 · {hhmm(d.last_end)} 끝</p>}
        </section>

        <section className="card cb-main" aria-label="지금 수업">
          <p className="muted">{d.phase === "class" ? "지금 수업" : "다음 수업"}</p>
          <h1 className="cb-main-title">{d.phase === "class" ? phaseTitle(view) : lessonText(d.next_class) || phaseTitle(view)}</h1>
          {d.phase !== "class" && d.next_class && <p className="cb-phase">{phaseTitle(view)}</p>}
          <Countdown view={view} now={now} />
        </section>

        <section className="card cb-notices" aria-label="공지사항">
          <div className="cb-section-head">
            <h2>공지사항</h2>
            {notices.length > 0 && (
              <span className="muted">전체 {notices.length}건 중 {start + 1}–{Math.min(start + PAGE, notices.length)}</span>
            )}
          </div>
          {shown.length === 0 ? <p className="muted">공지가 없어요</p> : shown.map((a) => (
            <article key={a.id} className="cb-notice">
              <strong>{a.title}</strong>
              {a.body && <p>{a.body}</p>}
              <span className="muted">{a.author_name}T · {scopeText(a)} · {hhmm(a.starts_at)}</span>
            </article>
          ))}
        </section>

        <section className="card cb-schedule" aria-label="학사일정과 급식">
          <h2>학사일정</h2>
          {view.schedule.length === 0 ? <p className="muted">다가오는 일정이 없어요</p> : (
            <ul className="cb-list">
              {view.schedule.slice(0, 5).map((s, i) => (
                <li key={i}><span className="muted">{s.date.slice(5).replace("-", "/")}</span> {s.name}</li>
              ))}
            </ul>
          )}
          <h2>오늘 급식</h2>
          {view.meal.length === 0 ? <p className="muted">급식 정보가 없어요</p> : view.meal.map((m, i) => (
            <p key={i}><strong>{m.meal}</strong> {m.dishes.join(", ")}</p>
          ))}
        </section>

        <section className="card cb-notify" aria-label="학생 호출">
          <h2>학생 호출</h2>
          {calls.length === 0 ? <p className="muted">호출이 없어요</p> : calls.map((c) => (
            <CallCard key={c.id} c={c} now={now} onComing={onComing} />
          ))}
        </section>
      </div>
    </div>
  );
}

function Ticker({ view, now, notices, calls, onComing, onExpand, conn }: PartProps & { onExpand: () => void }) {
  const d = view.day;
  const timeText = new Date(now).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: TZ });
  const flow = [
    ...notices.map((a) => `📢 ${a.title}`),
    ...view.meal.map((m) => `🍚 ${m.meal}: ${m.dishes.join(", ")}`),
    ...view.schedule.slice(0, 3).map((s) => `📅 ${s.date.slice(5).replace("-", "/")} ${s.name}`),
  ].join("   ·   ");
  return (
    <div className={`cb-ticker ${conn === "live" || conn === "connecting" ? "" : "offline"}`}>
      <strong className="cb-ticker-time">{timeText}</strong>
      <span className="cb-ticker-now">
        {d.phase === "class" ? phaseTitle(view) : `${phaseTitle(view)}${d.next_class ? ` → ${lessonText(d.next_class)}` : ""}`}
      </span>
      <span className="cb-ticker-count"><Countdown view={view} now={now} /></span>
      {calls.length > 0 ? (
        <span className="cb-ticker-calls">
          {calls.map((c) => <CallCard key={c.id} c={c} now={now} onComing={onComing} compact />)}
        </span>
      ) : (
        <span className="cb-ticker-flow" aria-live="off"><span>{flow || " "}</span></span>
      )}
      {conn !== "live" && conn !== "connecting" && <span className="badge warning">연결 끊김</span>}
      <button className="btn cb-ticker-expand" onClick={onExpand}>펼치기</button>
    </div>
  );
}
