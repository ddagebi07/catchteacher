import { useCallback, useEffect, useState } from "react";
import { ApiError, get, post } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import { JoinCodeCard } from "../components/JoinCodeCard";
import { tName } from "../components/common";
import "./admin.css";

// 기기 등록 코드 발급과 기기 목록·폐기(사용자 지시 2026-12-01). 코드는 이 화면에서 한 번만 보인다.
type Target = "teacher" | "kiosk" | "board" | "admin" | "classroom";
interface Room { id: number; label: string; active: boolean }
interface Named { id: number; name: string; active: boolean; office_id?: number }
interface Roster { offices: Named[]; teachers: Named[] }
interface Issued { code: string; expires_at: string; target: Target; for_name: string }
interface DeviceRow {
  id: number; kind: string; label: string; owner: string; created_at: string; last_seen_at: string | null;
  state: "active" | "revoked" | "expired"; is_me: boolean;
}

const TARGETS: { k: Target; label: string; page: string; where: string }[] = [
  { k: "teacher", label: "선생님 PC·휴대폰", page: "/teacher", where: "선생님 기기" },
  { k: "kiosk", label: "복도 화면", page: "/kiosk", where: "복도 기기(토스프론트)" },
  { k: "board", label: "교무실 공용 화면", page: "/board", where: "교무실 공용 화면(스탠바이미)" },
  { k: "classroom", label: "학급 전자칠판", page: "/classroom", where: "학급 전자칠판(칠판 앱)" },
  { k: "admin", label: "관리자", page: "/admin", where: "새 관리자 기기" },
];
const KIND_LABEL: Record<string, string> = {
  teacher_web: "선생님 웹", teacher_app: "선생님 앱", teacher_agent: "선생님 노트북", kiosk: "복도 화면",
  board: "교무실 공용 화면", office_monitor: "교무실 모니터", student_web: "학생 웹", admin: "관리자", classroom: "학급 전자칠판",
};
const fmt = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" }) : "-";

export function AdminDevicesPage() {
  const [roster, setRoster] = useState<Roster | null>(null);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [devices, setDevices] = useState<DeviceRow[]>([]);
  const [target, setTarget] = useState<Target>("teacher");
  const [pick, setPick] = useState<number | "">("");
  const [issued, setIssued] = useState<Issued | null>(null);
  const [msg, setMsg] = useState<{ tone: "danger" | "success"; text: string } | null>(null);
  const [showOld, setShowOld] = useState(false);
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    const [r, d, c] = await Promise.all([get<Roster>("/admin/roster"), get<DeviceRow[]>("/admin/devices"), get<Room[]>("/admin/classrooms")]);
    setRoster(r);
    setRooms(c);
    setDevices(d);
  }, []);
  useEffect(() => {
    load().catch(() => setMsg({ tone: "danger", text: "불러오지 못했습니다." }));
  }, [load]);

  const choices = !roster ? [] : target === "teacher"
    ? roster.teachers.filter((t) => t.active).map((t) => ({ id: t.id, name: tName(t.name) }))
    : target === "admin" ? [] : target === "classroom" ? rooms.filter((c) => c.active).map((c) => ({ id: c.id, name: c.label }))
    : roster.offices.filter((o) => o.active).map((o) => ({ id: o.id, name: o.name }));

  const issue = async () => {
    setMsg(null);
    setIssued(null);
    setCopied(false);
    try {
      const body = target === "teacher" ? { target, teacher_id: pick } : target === "admin" ? { target }
        : target === "classroom" ? { target, classroom_id: pick } : { target, office_id: pick };
      setIssued(await post<Issued>("/admin/pair-codes", body));
      setDevices(await get<DeviceRow[]>("/admin/devices"));
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "코드를 만들지 못했습니다." });
    }
  };

  const revoke = async (id: number) => {
    setMsg(null);
    try {
      setDevices(await post<DeviceRow[]>(`/admin/devices/${id}/revoke`));
      setMsg({ tone: "success", text: "기기를 폐기했어요. 그 기기는 다시 코드를 넣어야 쓸 수 있어요." });
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "폐기하지 못했습니다." });
    } finally {
      setConfirmId(null);
    }
  };

  const shown = devices.filter((d) => showOld || d.state === "active");
  const issuedTarget = issued ? TARGETS.find((x) => x.k === issued.target)! : null;

  return (
    <main className="page wide admin">
      <AdminNav />
      <div className="topbar"><h1>기기 등록</h1></div>
      {msg && <div className={`banner ${msg.tone}`} role="status">{msg.text}</div>}

      <div className="roster-body">
        <div className="stack">
        <JoinCodeCard />
        <section className="card stack" aria-label="등록 코드 만들기">
          <h2>등록 코드 만들기</h2>
          <div className="tabs" role="tablist">
            {TARGETS.map((x) => (
              <button key={x.k} role="tab" aria-selected={target === x.k}
                onClick={() => { setTarget(x.k); setPick(""); setIssued(null); }}>{x.label}</button>
            ))}
          </div>
          {target !== "admin" && (
            <select className="input" value={pick} aria-label={target === "teacher" ? "선생님" : target === "classroom" ? "학급" : "교무실"}
              onChange={(e) => setPick(e.target.value ? Number(e.target.value) : "")}>
              <option value="">{target === "teacher" ? "선생님 고르기" : target === "classroom" ? "학급 고르기" : "교무실 고르기"}</option>
              {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
          <button className="btn primary" disabled={target !== "admin" && pick === ""} onClick={issue}>코드 만들기</button>

          {issued && issuedTarget && (
            <div className="pair-result" role="status" aria-live="polite">
              <div className="muted">{issued.for_name} · {issuedTarget.where}</div>
              <div className="pair-code">{issued.code}</div>
              <ol className="pair-steps">
                {issued.target === "teacher" ? (
                  <li>선생님 PC의 <b>선생님 호출</b> 프로그램 등록 창에 넣거나, 휴대폰에서 <b>{location.origin}/teacher</b> 를 열어 넣습니다. 코드 하나로 기기 하나만 등록돼요.</li>
                ) : (
                  <li>{issuedTarget.where}에서 <b>{location.origin}{issuedTarget.page}</b> 을 엽니다.</li>
                )}
                <li>이 코드를 넣고 등록을 누릅니다.</li>
              </ol>
              <div className="muted">한 번만 쓸 수 있고 {fmt(issued.expires_at)}에 만료돼요. 이 화면을 떠나면 다시 볼 수 없어요.</div>
              <button className="btn" onClick={async () => {
                try { await navigator.clipboard.writeText(issued.code); setCopied(true); } catch { setCopied(false); }
              }}>{copied ? "복사했어요" : "코드 복사"}</button>
            </div>
          )}
        </section>
        </div>

        <section className="card stack" aria-label="등록된 기기">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h2>등록된 기기</h2>
            <label className="row muted">
              <input type="checkbox" checked={showOld} onChange={(e) => setShowOld(e.target.checked)} /> 폐기·만료 포함
            </label>
          </div>
          {shown.length === 0 && <p className="muted">등록된 기기가 없어요.</p>}
          {shown.map((d) => (
            <div key={d.id} className={`roster-row${d.state === "active" ? "" : " off"}`}>
              <div style={{ flex: 1, minWidth: 160 }}>
                <div><b>{KIND_LABEL[d.kind] ?? d.kind}</b> · {d.owner || d.label}{d.is_me && <span className="badge primary"> 이 기기</span>}</div>
                <div className="muted">
                  등록 {fmt(d.created_at)} · 마지막 접속 {fmt(d.last_seen_at)}
                  {d.state !== "active" && ` · ${d.state === "revoked" ? "폐기됨" : "만료됨"}`}
                </div>
              </div>
              {d.state === "active" && !d.is_me && (
                confirmId === d.id ? (
                  <>
                    <button className="btn danger" onClick={() => revoke(d.id)}>정말 폐기</button>
                    <button className="btn" onClick={() => setConfirmId(null)}>취소</button>
                  </>
                ) : (
                  <button className="btn" onClick={() => setConfirmId(d.id)}>폐기</button>
                )
              )}
            </div>
          ))}
          <p className="muted">잃어버리거나 바꾼 기기는 폐기하세요. 폐기하면 그 기기는 바로 연결이 끊겨요.</p>
        </section>
      </div>
    </main>
  );
}
