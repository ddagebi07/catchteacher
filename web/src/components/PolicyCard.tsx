import { useEffect, useState } from "react";
import { ApiError, get, put } from "../api/client";
import type { Rules } from "../api/types";

// 학교별 규칙(사용자 지시 2026-12-29). 비워 둔 칸은 서버 기본값을 따른다. 저장하면 화면과 알림에 바로 적용된다.
interface IdFormat { grade_digits: number; class_digits: number; number_digits: number; grade_max: number; class_max: number; number_max: number }
type NumKey =
  | "call_ttl_s" | "escalation_step_s" | "call_cooldown_s" | "call_daily_limit" | "teacher_pending_max"
  | "lunch_ask_after_min" | "class_notice_lead_min" | "student_call_fallback_s" | "student_call_ttl_s" | "retention_days";
type Tts = "immediate" | "unreachable" | "off";
type Policy = { [K in NumKey]: number | null } & {
  work_start: string | null; work_end: string | null; board_tts_mode: Tts | null;
  student_id: IdFormat | null; categories: Rules["categories"] | null;
};
interface View { values: Policy; defaults: Policy }

const NUMBERS: { title: string; rows: { k: NumKey; label: string; unit: string; min: number; max: number; hint?: string }[] }[] = [
  { title: "학생이 선생님을 호출할 때", rows: [
    { k: "call_ttl_s", label: "응답이 없으면 호출을 끝내기", unit: "초 뒤", min: 30, max: 1800 },
    { k: "escalation_step_s", label: "PC에서 응답이 없으면 교무실 화면에 띄우기", unit: "초 뒤", min: 5, max: 600 },
    { k: "call_cooldown_s", label: "같은 선생님을 다시 호출하기까지", unit: "초", min: 0, max: 3600 },
    { k: "call_daily_limit", label: "학생 한 명이 하루에 호출", unit: "번까지", min: 1, max: 100 },
    { k: "teacher_pending_max", label: "선생님 한 분께 동시에 기다리는 호출", unit: "건까지", min: 1, max: 50 },
  ] },
  { title: "선생님 PC 알림", rows: [
    { k: "class_notice_lead_min", label: "수업 시작 전에 알리기", unit: "분 전", min: 0, max: 30, hint: "0이면 끔" },
    { k: "lunch_ask_after_min", label: "점심에 PC를 쓰면 호출 허용 묻기", unit: "분 뒤", min: 0, max: 60, hint: "0이면 끔" },
  ] },
  { title: "선생님이 학생을 부를 때", rows: [
    { k: "student_call_fallback_s", label: "학생 기기에서 응답이 없으면 칠판에 띄우기", unit: "초 뒤", min: 5, max: 600 },
    { k: "student_call_ttl_s", label: "부른 것을 자동으로 끝내기", unit: "초 뒤", min: 60, max: 3600 },
  ] },
  { title: "기록 보관", rows: [
    { k: "retention_days", label: "호출·예약 기록을 자동으로 지우기", unit: "일 뒤", min: 30, max: 1095 },
  ] },
];
const ID_PARTS = [{ k: "grade", label: "학년" }, { k: "class", label: "반" }, { k: "number", label: "번호" }] as const;
const TTS: { v: Tts; label: string }[] = [
  { v: "immediate", label: "교무실 화면에 뜰 때 한 번 읽기" }, { v: "unreachable", label: "선생님 기기가 연결되지 않았을 때만 읽기" }, { v: "off", label: "읽지 않기" },
];
const idExample = (f: IdFormat) =>
  ID_PARTS.map(({ k }) => String(Math.min(k === "grade" ? 1 : k === "class" ? 2 : 3, f[`${k}_max`])).padStart(f[`${k}_digits`], "0")).join("");
/** 자릿수로 쓸 수 있는 가장 큰 값 */
const cap = (digits: number) => 10 ** digits - 1;

export function PolicyCard() {
  const [view, setView] = useState<View | null>(null);
  const [v, setV] = useState<Policy | null>(null);
  const [msg, setMsg] = useState<{ tone: "danger" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const show = (r: View) => { setView(r); setV(r.values); };
  useEffect(() => {
    get<View>("/admin/policy").then(show).catch(() => setMsg({ tone: "danger", text: "학교 규칙을 불러오지 못했습니다." }));
  }, []);
  if (!view || !v) return msg ? <section className="card"><p className="banner danger">{msg.text}</p></section> : null;

  const d = view.defaults;
  const change = (patch: Partial<Policy>) => { setV({ ...v, ...patch }); setMsg(null); };
  const cats = v.categories ?? d.categories ?? [];
  const setCat = (i: number, patch: Partial<Rules["categories"][number]>) =>
    change({ categories: cats.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  const id = v.student_id ?? d.student_id;
  const setId = (patch: Partial<IdFormat>) => id && change({ student_id: { ...id, ...patch } });

  const problem = (): string => {
    if ((v.work_start || d.work_start!) >= (v.work_end || d.work_end!)) return "일과 끝 시각은 시작 시각보다 늦어야 해요.";
    for (const g of NUMBERS) for (const r of g.rows) {
      const n = v[r.k];
      if (n != null && (n < r.min || n > r.max)) return `'${r.label}'은(는) ${r.min}~${r.max} 사이로 적어 주세요.`;
    }
    if (v.student_id) for (const p of ID_PARTS) {
      const top = v.student_id[`${p.k}_max`];
      if (top < 1 || top > cap(v.student_id[`${p.k}_digits`])) return `${p.label}의 가장 큰 값을 ${v.student_id[`${p.k}_digits`]}자리에 맞게 적어 주세요.`;
    }
    if (cats.some((c) => !c.label.trim())) return "용건 이름을 적어 주세요.";
    if (!cats.some((c) => c.enabled)) return "용건을 하나 이상 켜 주세요.";
    return "";
  };
  const save = async () => {
    const bad = problem();
    if (bad) return setMsg({ tone: "danger", text: bad });
    setBusy(true);
    try {
      show(await put<View>("/admin/policy", { ...v, categories: v.categories?.map((c) => ({ ...c, label: c.label.trim() })) ?? null }));
      setMsg({ tone: "success", text: "저장했어요. 화면과 알림에 바로 적용돼요." });
    } catch (e) {
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "저장하지 못했습니다." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card stack policy" aria-label="학교 규칙">
      <h1>학교 규칙</h1>
      <p className="muted">비워 두면 흐린 글자로 보이는 기본값을 써요. 교시와 학사일정은 '시간표', 교무실 자리는 '자리 배치'에서 정해요.</p>

      <h2>일과시간</h2>
      <div className="row">
        <input className="input" type="time" aria-label="일과 시작" value={v.work_start ?? d.work_start ?? ""} onChange={(e) => change({ work_start: e.target.value || null })} />
        <span>부터</span>
        <input className="input" type="time" aria-label="일과 끝" value={v.work_end ?? d.work_end ?? ""} onChange={(e) => change({ work_end: e.target.value || null })} />
        <span>까지</span>
      </div>
      <p className="muted">이 시간 밖에는 모든 선생님이 '부재중'으로 보여요.</p>

      <h2>학번</h2>
      {id ? (
        <>
          {ID_PARTS.map((p) => (
            <div key={p.k} className="policy-row">
              <span>{p.label}</span>
              <select className="input" aria-label={`${p.label} 자릿수`} value={id[`${p.k}_digits`]}
                onChange={(e) => {
                  const digits = Number(e.target.value);
                  setId({ [`${p.k}_digits`]: digits, [`${p.k}_max`]: Math.min(id[`${p.k}_max`], cap(digits)) });
                }}>
                <option value={1}>1자리</option><option value={2}>2자리</option>
              </select>
              <span className="muted">가장 큰 값</span>
              <input className="input policy-num" inputMode="numeric" aria-label={`${p.label} 가장 큰 값`} value={id[`${p.k}_max`] || ""}
                onChange={(e) => setId({ [`${p.k}_max`]: Number(e.target.value.replace(/\D/g, "").slice(0, 2)) })} />
            </div>
          ))}
          <p className="muted">학번 {id.grade_digits + id.class_digits + id.number_digits}자리, 예: {idExample(id)}</p>
        </>
      ) : (
        <>
          <p className="muted">서버 설정 파일에 직접 적은 규칙을 쓰고 있어요.</p>
          <button className="btn" onClick={() => change({ student_id: { grade_digits: 1, class_digits: 2, number_digits: 2, grade_max: 3, class_max: 10, number_max: 30 } })}>여기서 정하기</button>
        </>
      )}

      <h2>용건</h2>
      {cats.map((c, i) => (
        <div key={c.code} className="policy-row">
          <input className="input" aria-label={`용건 ${i + 1} 이름`} maxLength={10} value={c.label} onChange={(e) => setCat(i, { label: e.target.value })} />
          <button className="btn" aria-pressed={c.enabled} onClick={() => setCat(i, { enabled: !c.enabled })}>{c.enabled ? "사용" : "끔"}</button>
        </div>
      ))}

      {NUMBERS.map((g) => (
        <div key={g.title} className="stack">
          <h2>{g.title}</h2>
          {g.rows.map((r) => (
            <label key={r.k} className="policy-row">
              <span>{r.label}{r.hint && <span className="muted"> ({r.hint})</span>}</span>
              <input className="input policy-num" inputMode="numeric" value={v[r.k] ?? ""} placeholder={String(d[r.k])}
                onChange={(e) => { const s = e.target.value.replace(/\D/g, "").slice(0, 4); change({ [r.k]: s === "" ? null : Number(s) }); }} />
              <span className="policy-unit">{r.unit}</span>
            </label>
          ))}
        </div>
      ))}

      <h2>교무실 화면 음성</h2>
      <select className="input" aria-label="음성 안내" value={v.board_tts_mode ?? d.board_tts_mode ?? "immediate"} onChange={(e) => change({ board_tts_mode: e.target.value as Tts })}>
        {TTS.map((x) => <option key={x.v} value={x.v}>{x.label}</option>)}
      </select>

      {msg && <p className={`banner ${msg.tone}`} role="status">{msg.text}</p>}
      <button className="btn primary block" disabled={busy} onClick={save}>학교 규칙 저장</button>
    </section>
  );
}
