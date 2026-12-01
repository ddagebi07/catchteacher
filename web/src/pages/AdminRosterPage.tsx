import { useCallback, useEffect, useState } from "react";
import { ApiError, get, patch, post, put } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import { tName } from "../components/common";
import "./admin.css";

// 교무실·선생님 명단 관리(사용자 지시 2026-12-01). 지우지 않고 끄기만 한다(지난 기록 보존).
interface OfficeRow { id: number; name: string; active: boolean; teacher_count: number; location?: string | null }
interface Absence { weekday: number; from_period_no: number | null }
interface TeacherRow { id: number; name: string; office_id: number; active: boolean; is_admin: boolean; timetable_name?: string | null; absences: Absence[] }
interface PeriodChoice { weekday: number; period_no: number; label: string; start_time: string }
interface Roster { offices: OfficeRow[]; teachers: TeacherRow[]; periods: PeriodChoice[] }
type Msg = { tone: "danger" | "success"; text: string } | null;

export function AdminRosterPage() {
  const [roster, setRoster] = useState<Roster | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [filter, setFilter] = useState<number | "off" | null>(null);

  const load = useCallback(async () => setRoster(await get<Roster>("/admin/roster")), []);
  useEffect(() => {
    load().catch(() => setMsg({ tone: "danger", text: "명단을 불러오지 못했습니다." }));
  }, [load]);

  /** 서버가 바뀐 명단 전체를 돌려준다. 실패하면 이유를 보여 준다. */
  const run = async (fn: () => Promise<Roster>, ok: string) => {
    setMsg(null);
    try {
      setRoster(await fn());
      setMsg({ tone: "success", text: ok });
      return true;
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "처리하지 못했습니다." });
      return false;
    }
  };

  if (!roster) return <main className="page wide admin"><AdminNav /><p className="muted">불러오는 중…</p></main>;
  const activeOffices = roster.offices.filter((o) => o.active);
  const current = filter ?? activeOffices[0]?.id ?? "off";
  const shown = roster.teachers.filter((t) => (current === "off" ? !t.active : t.active && t.office_id === current));

  return (
    <main className="page wide admin">
      <AdminNav />
      <div className="topbar"><h1>교무실·선생님 명단</h1></div>
      {msg && <div className={`banner ${msg.tone}`} role="status">{msg.text}</div>}

      <div className="roster-body">
        <section className="card stack" aria-label="교무실">
          <h2>교무실</h2>
          {roster.offices.map((o) => (
            <OfficeItem key={`${o.id}-${o.name}-${o.active}-${o.location ?? ""}`} o={o} run={run} />
          ))}
          <AddOffice run={run} />
        </section>

        <section className="card stack" aria-label="선생님">
          <h2>선생님</h2>
          <p className="muted">화면에는 이름 뒤에 T가 붙어 보여요. 이름은 T 없이 적으세요.</p>
          <div className="tabs" role="tablist">
            {activeOffices.map((o) => (
              <button key={o.id} role="tab" aria-selected={current === o.id} onClick={() => setFilter(o.id)}>
                {o.name} {o.teacher_count}
              </button>
            ))}
            <button role="tab" aria-selected={current === "off"} onClick={() => setFilter("off")}>꺼진 선생님</button>
          </div>
          {shown.length === 0 && <p className="muted">선생님이 없어요.</p>}
          {shown.map((t) => (
            <TeacherItem key={`${t.id}-${t.name}-${t.office_id}-${t.active}-${t.is_admin}-${t.timetable_name ?? ""}-${JSON.stringify(t.absences)}`} t={t} offices={activeOffices} periods={roster.periods} run={run} />
          ))}
          {current !== "off" && <AddTeacher officeId={current} offices={activeOffices} run={run} />}
          <p className="muted">
            새 선생님 기기 등록 코드는 위 "기기 등록" 메뉴에서 만들어요.
          </p>
        </section>
      </div>
    </main>
  );
}

type Run = (fn: () => Promise<Roster>, ok: string) => Promise<boolean>;

function OfficeItem({ o, run }: { o: OfficeRow; run: Run }) {
  const [name, setName] = useState(o.name);
  const [loc, setLoc] = useState(o.location ?? "");
  const changed = (name.trim() !== o.name && name.trim() !== "") || loc.trim() !== (o.location ?? "");
  return (
    <div className={`roster-row${o.active ? "" : " off"}`}>
      <input className="input" maxLength={50} value={name} aria-label="교무실 이름" onChange={(e) => setName(e.target.value)} />
      <input className="input roster-alias" maxLength={50} value={loc} placeholder="위치(예: 2층)" aria-label="교무실 위치"
        title="키오스크 '업무로 찾기'에서 'O교무실(2층)의 OOOT께 방문하세요'처럼 안내할 때 써요." onChange={(e) => setLoc(e.target.value)} />
      <span className="muted">{o.active ? `${o.teacher_count}명` : "꺼짐"}</span>
      <button className="btn" disabled={!changed}
        onClick={() => run(() => patch(`/admin/offices/${o.id}`, { name: name.trim(), location: loc.trim() }), "저장했어요.")}>저장</button>
      <button className={`btn${o.active ? " danger" : ""}`}
        onClick={() => run(() => patch(`/admin/offices/${o.id}`, { active: !o.active }), o.active ? "교무실을 껐어요." : "교무실을 켰어요.")}>
        {o.active ? "끄기" : "켜기"}
      </button>
    </div>
  );
}

function AddOffice({ run }: { run: Run }) {
  const [name, setName] = useState("");
  return (
    <form className="roster-row" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => post("/admin/offices", { name: name.trim() }), `${name.trim()}을(를) 추가했어요.`)) setName("");
    }}>
      <input className="input" maxLength={50} value={name} placeholder="새 교무실 이름" aria-label="새 교무실 이름" onChange={(e) => setName(e.target.value)} />
      <button className="btn primary" disabled={!name.trim()}>교무실 추가</button>
    </form>
  );
}

function TeacherItem({ t, offices, periods, run }: { t: TeacherRow; offices: OfficeRow[]; periods: PeriodChoice[]; run: Run }) {
  const [name, setName] = useState(t.name);
  const [office, setOffice] = useState(t.office_id);
  const [alias, setAlias] = useState(t.timetable_name ?? "");
  const changed = (name.trim() !== t.name && name.trim() !== "") || office !== t.office_id || alias.trim() !== (t.timetable_name ?? "");
  return (
    <div className={`roster-row${t.active ? "" : " off"}`}>
      <input className="input" maxLength={50} value={name} aria-label="선생님 이름" onChange={(e) => setName(e.target.value)} />
      <span className="muted">{tName(name.trim())}</span>
      {t.active && (
        <input className="input roster-alias" maxLength={50} value={alias} placeholder="시간표 이름"
          title="시간표 파일에 다른 이름(예: 짧은 이름)으로 적혀 있으면 그 이름을 적어요."
          aria-label="시간표 이름" onChange={(e) => setAlias(e.target.value)} />
      )}
      {t.active && (
        <select className="input" value={office} aria-label="교무실" onChange={(e) => setOffice(Number(e.target.value))}>
          {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      )}
      <button className="btn" disabled={!changed}
        onClick={() => run(() => patch(`/admin/teachers/${t.id}`, { name: name.trim(), office_id: office, ...(t.active ? { timetable_name: alias.trim() } : {}) }), "저장했어요.")}>저장</button>
      {t.active && (
        <button className={`btn${t.is_admin ? " primary" : ""}`} aria-pressed={t.is_admin}
          title="관리자 권한을 주면 이 선생님의 교사 화면 기기에서 관리 화면을 열 수 있어요."
          onClick={() => run(() => patch(`/admin/teachers/${t.id}`, { is_admin: !t.is_admin }),
            t.is_admin ? `${tName(t.name)}의 관리자 권한을 뺐어요.` : `${tName(t.name)}에게 관리자 권한을 줬어요. 교사 화면의 '관리' 버튼으로 들어옵니다.`)}>
          {t.is_admin ? "관리자 ✓" : "관리자"}
        </button>
      )}
      <button className={`btn${t.active ? " danger" : ""}`}
        onClick={() => run(() => patch(`/admin/teachers/${t.id}`, { active: !t.active }),
          t.active ? `${tName(t.name)}을(를) 껐어요. 자리 배치에서도 빠졌어요.` : `${tName(t.name)}을(를) 켰어요. 자리 배치에 다시 넣어 주세요.`)}>
        {t.active ? "끄기" : "켜기"}
      </button>
      {t.active && <AbsenceEditor t={t} periods={periods} run={run} />}
    </div>
  );
}

const WEEKDAYS = ["월", "화", "수", "목", "금"];

/** 요일별 결근(사용자 지시 2026-12-01): 어떤 요일은 하루 종일, 또는 몇 교시부터 출근하지 않는 선생님. 그 시간에는 부재중으로 보인다. */
function AbsenceEditor({ t, periods, run }: { t: TeacherRow; periods: PeriodChoice[]; run: Run }) {
  // 요일마다 "" = 출근, "all" = 하루 종일 결근, 숫자 = 그 교시부터 결근
  const initial = (wd: number) => {
    const a = t.absences.find((x) => x.weekday === wd);
    return a ? (a.from_period_no == null ? "all" : String(a.from_period_no)) : "";
  };
  const [vals, setVals] = useState<string[]>(() => WEEKDAYS.map((_, i) => initial(i + 1)));
  const [open, setOpen] = useState(t.absences.length > 0);
  const changed = vals.some((v, i) => v !== initial(i + 1));
  const summary = t.absences.map((a) => `${WEEKDAYS[a.weekday - 1]} ${a.from_period_no == null ? "종일" : `${periods.find((p) => p.weekday === a.weekday && p.period_no === a.from_period_no)?.label ?? "일부"}부터`}`).join(", ");
  const save = () =>
    run(
      () => put(`/admin/teachers/${t.id}/absences`, vals.flatMap((v, i) => (v === "" ? [] : [{ weekday: i + 1, from_period_no: v === "all" ? null : Number(v) }]))),
      "결근 설정을 저장했어요. 그 시간에는 부재중으로 보여요.",
    );
  return (
    <div className="absence-box">
      <button type="button" className="btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        요일별 결근{summary ? ` (${summary})` : ""}
      </button>
      {open && (
        <div className="absence-grid">
          <p className="muted">출근하지 않는 요일을 고르면 그 시간에는 '부재중'으로 보여요. 직접 '재실'을 누르면 그 전환이 우선해요.</p>
          {WEEKDAYS.map((name, i) => (
            <label key={name} className="absence-row">
              <span>{name}요일</span>
              <select className="input" value={vals[i]} aria-label={`${name}요일 결근`}
                onChange={(e) => setVals(vals.map((v, j) => (j === i ? e.target.value : v)))}>
                <option value="">출근</option>
                <option value="all">하루 종일 결근</option>
                {periods.filter((p) => p.weekday === i + 1).map((p) => (
                  <option key={p.period_no} value={String(p.period_no)}>{p.label}({p.start_time})부터 결근</option>
                ))}
              </select>
            </label>
          ))}
          <button type="button" className="btn primary" disabled={!changed} onClick={save}>결근 저장</button>
        </div>
      )}
    </div>
  );
}

function AddTeacher({ officeId, offices, run }: { officeId: number; offices: OfficeRow[]; run: Run }) {
  const [name, setName] = useState("");
  const [office, setOffice] = useState(officeId);
  useEffect(() => setOffice(officeId), [officeId]);
  return (
    <form className="roster-row" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => post("/admin/teachers", { name: name.trim(), office_id: office }), `${tName(name.trim())}을(를) 추가했어요.`)) setName("");
    }}>
      <input className="input" maxLength={50} value={name} placeholder="새 선생님 이름(T 없이)" aria-label="새 선생님 이름" onChange={(e) => setName(e.target.value)} />
      <select className="input" value={office} aria-label="새 선생님 교무실" onChange={(e) => setOffice(Number(e.target.value))}>
        {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
      <button className="btn primary" disabled={!name.trim()}>선생님 추가</button>
    </form>
  );
}
