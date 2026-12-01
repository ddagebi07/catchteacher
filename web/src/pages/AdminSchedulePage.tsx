import { useRef, useState } from "react";
import { ApiError, post } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import "./admin.css";

// 시간표·교시·학사일정 CSV 올리기·내려받기(사용자 지시 2026-12-01). 형식은 CLI 가져오기와 같다(PLAN 10).
// 올리면 먼저 바뀌는 내용을 보여 주고, "반영"을 눌러야 저장한다. 반영하면 선생님 재실이 바로 다시 계산된다.
type Kind = "timetable" | "periods" | "calendar";
interface Result { applied: boolean; added: string[]; changed: string[]; removed: string[]; notes: string[] }

const KINDS: { kind: Kind; title: string; file: string; desc: string; example: string; tips: string[] }[] = [
  {
    kind: "timetable",
    title: "선생님 시간표",
    file: "시간표.csv",
    desc: "선생님 한 줄에 요일 칸이 있는 표입니다. 칸에는 그 요일에 수업하는 교시 번호를 적습니다.",
    example: "선생님,월,화,수,목,금\n홍길동,1 3,2,,5 6,\n김철수,,4,1 2,,3",
    tips: [
      "번호는 띄어쓰기나 쉼표로 나눕니다(1 3 또는 1,3). 수업이 없으면 비워 둡니다.",
      "내려받으면 명단의 모든 선생님이 들어 있어 그대로 채우면 됩니다.",
      "파일에 없는 선생님·칸의 수업은 지워집니다. 선생님은 명단 화면에 먼저 있어야 합니다.",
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

  const reset = () => {
    setContent(null);
    setPreview(null);
    setFileName("");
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

  const pick = async (f: File | undefined) => {
    if (!f) return;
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
          ⬆ CSV 올리기
          <input ref={input} type="file" accept=".csv,text/csv" disabled={busy} onChange={(e) => pick(e.target.files?.[0])} />
        </label>
      </div>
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
