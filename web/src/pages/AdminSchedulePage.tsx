import { useEffect, useRef, useState } from "react";
import { ApiError, get, post } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import "./admin.css";

// 시간표·교시·학사일정 CSV 올리기·내려받기(사용자 지시 2026-12-01). 형식은 CLI 가져오기와 같다(PLAN 10).
// 올리면 먼저 바뀌는 내용을 보여 주고, "반영"을 눌러야 저장한다. 반영하면 선생님 재실이 바로 다시 계산된다.
type Kind = "timetable" | "periods" | "calendar";
interface Result { applied: boolean; added: string[]; changed: string[]; removed: string[]; notes: string[] }
interface UnknownName { name: string; suggestions: { id: number; name: string }[] }
interface RosterLite { offices: { id: number; name: string; active: boolean }[]; teachers: { id: number; name: string; active: boolean; timetable_name?: string | null }[] }
interface HwpxResult { csv: string; unknown: UnknownName[]; classes: string[]; teachers: number; lessons: number; blank_cells: number; warnings: string[] }

const KINDS: { kind: Kind; title: string; file: string; desc: string; example: string; tips: string[] }[] = [
  {
    kind: "timetable",
    title: "선생님 시간표",
    file: "시간표.csv",
    desc: "선생님 한 줄에 요일 칸이 있는 표입니다. 칸에는 그 요일에 수업하는 교시 번호를 적고, 괄호 안에 수업하는 곳을 적을 수 있습니다.",
    example: "선생님,월,화,수,목,금\n홍길동,1(1-1:국어) 3(2-5),2(1-3),,5 6,\n김철수,,4,1 2,,3(과학실:화학)",
    tips: [
      "번호는 띄어쓰기나 쉼표로 나눕니다(1 3 또는 1,3). 수업이 없으면 비워 둡니다.",
      "괄호 안의 곳(1-1 등)은 수업 중일 때 화면에 '1-1 수업 중'으로 보입니다. 적지 않아도 됩니다.",
      "곳 뒤에 쌍점(:)과 과목을 적으면 학급 전자칠판 시간표에 과목이 나옵니다(예: 1(1-1:국어), 곳 없이 3(:수학)).",
      "내려받으면 명단의 모든 선생님이 들어 있어 그대로 채우면 됩니다.",
      "파일에 없는 선생님·칸의 수업은 지워집니다. 선생님은 명단 화면에 먼저 있어야 합니다.",
      "학교의 학급별 시간표 한글 파일(.hwpx)을 그대로 올려도 됩니다. 선생님별로 바꿔서 미리 보여 줍니다.",
    ],
  },
  {
    kind: "periods",
    title: "교시표(하루 시간)",
    file: "교시표.csv",
    desc: "하루의 교시와 쉬는 시간입니다. 요일이 같은 시간표면 한 줄로 묶습니다.",
    example: "요일,교시,시작,끝\n월~금,조회,08:30,09:00\n월~금,1,09:00,09:50\n월~금,쉬는 시간,09:50,10:00\n월~금,점심,12:50,13:40\n수,7,15:40,16:30",
    tips: [
      "교시가 숫자면 수업, '점심'은 점심, '방과 후'는 방과 후, 그 밖의 이름(조회, 쉬는 시간)은 쉬는 시간입니다.",
      "요일은 월, 월~금, 월수금, 평일처럼 적습니다. 시각은 24시간제(13:40)입니다.",
      "칸을 더하거나 빼도 선생님 시간표는 같은 교시 번호를 그대로 따라갑니다.",
    ],
  },
  {
    kind: "calendar",
    title: "학사일정(휴일·요일 바꿈)",
    file: "학사일정.csv",
    desc: "평소와 다르게 운영하는 날만 적습니다. 휴일은 하루 종일 '부재'로 보입니다.",
    example: "날짜,운영\n2027-05-05,휴일\n2027-05-08,월요일 시간표",
    tips: [
      "운영에는 '휴일' 또는 '○요일 시간표'를 적습니다(토요일 수업일, 요일 바꿈 등).",
      "날짜는 2027-05-05처럼 적습니다. 주말은 적지 않아도 쉬는 날입니다.",
    ],
  },
];

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function saveText(text: string, name: string) {
  const url = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** 엑셀에서 저장한 CSV는 UTF-8이 아니라 CP949(EUC-KR)인 경우가 많아서 둘 다 받는다. */
async function readText(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf);
  } catch {
    return new TextDecoder("euc-kr").decode(buf);
  }
}

export function AdminSchedulePage() {
  return (
    <main className="page wide admin">
      <AdminNav />
      <div className="topbar"><h1>시간표</h1></div>
      <p className="muted">
        지금 내용을 내려받아 엑셀에서 고친 뒤 다시 올리면 됩니다(엑셀의 CSV 저장 그대로 됩니다). 올리면 바뀌는 내용을 먼저 보여 주고, '반영'을 눌러야 저장합니다.
        근무 시간의 수업 교시는 '수업 중', 그 밖은 '재실', 근무 시간 밖·주말·휴일은 '부재'로 자동으로 바뀝니다.
      </p>
      <div className="csv-grid">
        {KINDS.map((k) => <CsvCard key={k.kind} {...k} />)}
      </div>
    </main>
  );
}

function CsvCard({ kind, title, file, desc, example, tips }: { kind: Kind; title: string; file: string; desc: string; example: string; tips: string[] }) {
  const [content, setContent] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [preview, setPreview] = useState<Result | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ tone: "danger" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  // 학급별 시간표 hwpx(시간표 카드만): 원본은 다시 변환할 때만 쓰고 서버에 저장하지 않는다
  const hwpxData = useRef<string | null>(null);
  const [hwpxInfo, setHwpxInfo] = useState<HwpxResult | null>(null);
  const [homeroom, setHomeroom] = useState(true);

  const reset = () => {
    setContent(null);
    setPreview(null);
    setFileName("");
    hwpxData.current = null;
    setHwpxInfo(null);
    if (input.current) input.current.value = "";
  };

  const send = async (text: string, dryRun: boolean) => {
    setBusy(true);
    setErrors([]);
    setMsg(null);
    try {
      const r = await post<Result>(`/admin/csv/${kind}`, { content: text, dry_run: dryRun });
      if (dryRun) setPreview(r);
      else {
        reset();
        setMsg({ tone: "success", text: `반영했어요. 추가 ${r.added.length}, 변경 ${r.changed.length}, 삭제 ${r.removed.length}.` });
      }
    } catch (e) {
      setPreview(null);
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "처리하지 못했습니다." });
      setErrors(e instanceof ApiError ? e.details ?? [] : []);
    } finally {
      setBusy(false);
    }
  };

  const convertHwpx = async (data: string, useHomeroom: boolean) => {
    setBusy(true);
    setErrors([]);
    setMsg(null);
    setPreview(null);
    try {
      const r = await post<HwpxResult>("/admin/csv/timetable/hwpx", { data, homeroom_for_blank: useHomeroom });
      setHwpxInfo(r);
      setContent(r.csv);
      setBusy(false);
      await send(r.csv, true);
    } catch (e) {
      setHwpxInfo(null);
      setMsg({ tone: "danger", text: e instanceof ApiError ? e.message : "처리하지 못했습니다." });
      setErrors(e instanceof ApiError ? e.details ?? [] : []);
      setBusy(false);
    }
  };

  const pick = async (f: File | undefined) => {
    if (!f) return;
    if (kind === "timetable" && /\.hwpx$/i.test(f.name)) {
      setFileName(f.name);
      hwpxData.current = toBase64(await f.arrayBuffer());
      await convertHwpx(hwpxData.current, homeroom);
      return;
    }
    hwpxData.current = null;
    setHwpxInfo(null);
    const text = await readText(f);
    setFileName(f.name);
    setContent(text);
    await send(text, true);
  };

  const download = async () => {
    setMsg(null);
    try {
      const res = await fetch(`/api/admin/csv/${kind}`, { credentials: "same-origin" });
      if (!res.ok) throw new Error();
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = file;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setMsg({ tone: "danger", text: "내려받지 못했습니다." });
    }
  };

  const nothing = preview && !preview.added.length && !preview.changed.length && !preview.removed.length;
  return (
    <section className="card stack" aria-label={title}>
      <h2>{title}</h2>
      <p className="muted">{desc}</p>
      <CsvExample text={example} />
      <ul className="csv-tips">{tips.map((t, i) => <li key={i}>{t}</li>)}</ul>
      <div className="row">
        <button className="btn" onClick={download}>⬇ 지금 내용 내려받기</button>
        <label className="btn csv-pick">
          ⬆ {kind === "timetable" ? "CSV·한글 파일 올리기" : "CSV 올리기"}
          <input ref={input} type="file" accept={kind === "timetable" ? ".csv,text/csv,.hwpx" : ".csv,text/csv"} disabled={busy} onChange={(e) => pick(e.target.files?.[0])} />
        </label>
      </div>
      {kind === "timetable" && (
        <label className="row csv-option">
          <input
            type="checkbox"
            checked={homeroom}
            disabled={busy}
            onChange={(e) => {
              setHomeroom(e.target.checked);
              if (hwpxData.current) convertHwpx(hwpxData.current, e.target.checked);
            }}
          />
          한글 파일에서 선생님이 없는 칸(창체 등)은 그 학급 담임 선생님 수업으로 보기
        </label>
      )}
      {hwpxInfo && (
        <div className="banner success" role="status">
          학급 {hwpxInfo.classes.length}개에서 선생님 {hwpxInfo.teachers}명, 수업 {hwpxInfo.lessons}칸을 읽었어요
          {hwpxInfo.blank_cells > 0 && ` (선생님이 없는 칸 ${hwpxInfo.blank_cells}개${homeroom ? "는 담임 수업으로" : "는 수업 없음으로"})`}.{" "}
          <button className="btn" onClick={() => saveText(hwpxInfo.csv, "시간표(한글 파일에서).csv")}>바꾼 CSV 내려받기</button>
        </div>
      )}
      {hwpxInfo?.warnings.map((w, i) => <div key={i} className="banner warning">{w}</div>)}
      {hwpxInfo && hwpxInfo.unknown.length > 0 && (
        <NameMatcher
          unknown={hwpxInfo.unknown}
          busy={busy}
          onDone={async (text) => {
            setMsg({ tone: "success", text });
            if (hwpxData.current) await convertHwpx(hwpxData.current, homeroom);
          }}
          onError={(text) => setMsg({ tone: "danger", text })}
        />
      )}
      {msg && <div className={`banner ${msg.tone}`} role="status">{msg.text}</div>}
      {errors.length > 0 && (
        <ul className="csv-errors">{errors.map((x, i) => <li key={i}>{x}</li>)}</ul>
      )}
      {preview && content != null && (
        <div className="stack">
          <b>{fileName} 미리 보기</b>
          {nothing ? (
            <p className="muted">지금 내용과 같아요. 바뀌는 것이 없습니다.</p>
          ) : (
            <>
              <DiffList label="추가" tone="success" items={preview.added} />
              <DiffList label="변경" tone="warning" items={preview.changed} />
              <DiffList label="삭제" tone="danger" items={preview.removed} />
            </>
          )}
          {preview.notes.map((n, i) => <div key={i} className="banner warning">{n}</div>)}
          <div className="row">
            <button className="btn primary" disabled={busy || !!nothing} onClick={() => send(content, false)}>반영</button>
            <button className="btn" disabled={busy} onClick={reset}>취소</button>
          </div>
        </div>
      )}
    </section>
  );
}

/**
 * 한글 파일에는 있는데 명단에 없는 선생님(사용자 지시 2026-12-01).
 * 이름마다 '새로 추가', '명단의 선생님과 같은 사람(파일에 짧게 적힌 이름 등)', '건너뛰기' 중에서 고른다.
 */
function NameMatcher({ unknown, busy, onDone, onError }: {
  unknown: UnknownName[];
  busy: boolean;
  onDone: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [roster, setRoster] = useState<RosterLite | null>(null);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [office, setOffice] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    get<RosterLite>("/admin/roster").then((r) => {
      setRoster(r);
      setOffice(r.offices.find((o) => o.active)?.id ?? null);
    }).catch(() => onError("명단을 불러오지 못했습니다."));
  }, []);
  // 처음 선택: 같은 사람 같은 선생님이 있으면 연결, 없으면 새로 추가
  const pickOf = (u: UnknownName) => choice[u.name] ?? (u.suggestions[0] ? `link:${u.suggestions[0].id}` : "add");
  const others = (roster?.teachers ?? []).filter((t) => t.active && !t.timetable_name);
  const offices = (roster?.offices ?? []).filter((o) => o.active);
  const adds = unknown.filter((u) => pickOf(u) === "add");

  const apply = async () => {
    const body = {
      add: adds.map((u) => ({ name: u.name, office_id: office })),
      link: unknown.filter((u) => pickOf(u).startsWith("link:")).map((u) => ({ name: u.name, teacher_id: Number(pickOf(u).slice(5)) })),
    };
    setSaving(true);
    try {
      const r = await post<{ added: number; linked: number }>("/admin/csv/timetable/names", body);
      onDone(`명단에 ${r.added}명을 추가하고 ${r.linked}명을 연결했어요. 다시 미리 봅니다.`);
    } catch (e) {
      onError(e instanceof ApiError ? e.message : "명단에 반영하지 못했습니다.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="stack name-matcher">
      <b>명단에 없는 선생님 {unknown.length}명</b>
      <p className="muted">파일의 이름이 명단과 다르면(예: 파일 '티파니', 명단 '티파니 존스') 같은 사람을 고르세요. 다음부터는 저절로 맞춰집니다.</p>
      <table>
        <thead><tr><th>파일의 이름</th><th>명단에서</th></tr></thead>
        <tbody>
          {unknown.map((u) => (
            <tr key={u.name}>
              <td>{u.name}</td>
              <td>
                <select className="input" value={pickOf(u)} aria-label={`${u.name} 처리`}
                  onChange={(e) => setChoice({ ...choice, [u.name]: e.target.value })}>
                  <option value="add">새 선생님으로 추가</option>
                  {u.suggestions.map((s) => <option key={s.id} value={`link:${s.id}`}>같은 사람: {s.name}</option>)}
                  <optgroup label="명단의 다른 선생님과 같은 사람">
                    {others.filter((t) => !u.suggestions.some((s) => s.id === t.id)).map((t) => (
                      <option key={t.id} value={`link:${t.id}`}>{t.name}</option>
                    ))}
                  </optgroup>
                  <option value="skip">건너뛰기</option>
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {adds.length > 0 && (
        <label className="row">
          새로 추가할 {adds.length}명의 교무실
          <select className="input" value={office ?? ""} onChange={(e) => setOffice(Number(e.target.value))}>
            {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
      )}
      <div className="row">
        <button className="btn primary" disabled={busy || saving || !roster || (adds.length > 0 && office == null)} onClick={apply}>
          명단에 반영하고 다시 미리 보기
        </button>
      </div>
    </div>
  );
}

/** 예시를 표로 보여 준다(CSV 그대로보다 읽기 쉽게). */
function CsvExample({ text }: { text: string }) {
  const [head, ...rows] = text.split("\n").map((l) => l.split(","));
  return (
    <div className="csv-example" aria-label="예시">
      <table>
        <thead><tr>{head.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{head.map((_, j) => <td key={j}>{r[j] ?? ""}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function DiffList({ label, tone, items }: { label: string; tone: string; items: string[] }) {
  if (!items.length) return null;
  const MAX = 30;
  return (
    <details open={items.length <= 10}>
      <summary><span className={`badge ${tone}`}>{label} {items.length}</span></summary>
      <ul className="csv-diff">
        {items.slice(0, MAX).map((x, i) => <li key={i}>{x}</li>)}
        {items.length > MAX && <li className="muted">… 외 {items.length - MAX}개</li>}
      </ul>
    </details>
  );
}
