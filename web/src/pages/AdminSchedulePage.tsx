import { useRef, useState } from "react";
import { ApiError, post } from "../api/client";
import { AdminNav } from "../components/AdminNav";
import "./admin.css";

// 시간표·교시·학사일정 CSV 올리기·내려받기(사용자 지시 2026-12-01). 형식은 CLI 가져오기와 같다(PLAN 10).
// 올리면 먼저 바뀌는 내용을 보여 주고, "반영"을 눌러야 저장한다. 반영하면 선생님 재실이 바로 다시 계산된다.
type Kind = "timetable" | "periods" | "calendar";
interface Result { applied: boolean; added: string[]; changed: string[]; removed: string[]; notes: string[] }

const KINDS: { kind: Kind; title: string; desc: string; example: string }[] = [
  {
    kind: "timetable",
    title: "선생님 시간표",
    desc: "선생님별 수업 칸. 수업 시간에는 자동으로 '수업 중', 그 밖의 근무 시간에는 '재실'로 바뀝니다. 파일에 없는 칸은 지워집니다.",
    example: "teacher,weekday,period\n홍길동,1,2   ← 월요일(1) 순번 2(1교시)",
  },
  {
    kind: "periods",
    title: "교시(하루 시간 칸)",
    desc: "요일별 교시와 쉬는 시간·점심·방과 후. kind는 class, break, lunch, after 중 하나. period는 그날의 순번입니다.",
    example: "weekday,period,kind,label,start,end\n1,2,class,1교시,09:00,09:50",
  },
  {
    kind: "calendar",
    title: "학사일정(휴일·요일 바꿈)",
    desc: "휴일은 하루 종일 '부재'. use_weekday는 그날을 지정한 요일 시간표로 운영합니다(토요일 수업일 등).",
    example: "date,type,use_weekday\n2027-05-05,holiday,\n2027-05-08,use_weekday,1",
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
        내려받아 엑셀에서 고친 뒤 다시 올리면 됩니다. 요일은 1=월 … 7=일, 시각은 24시간제(09:00)로 적습니다.
        근무 시간 밖과 주말은 '부재'로 보입니다. 선생님이 교사 화면에서 직접 바꾸면 다음 교시까지 그 값이 먼저입니다.
      </p>
      <div className="csv-grid">
        {KINDS.map((k) => <CsvCard key={k.kind} {...k} />)}
      </div>
    </main>
  );
}

function CsvCard({ kind, title, desc, example }: { kind: Kind; title: string; desc: string; example: string }) {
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
      a.download = `${kind}.csv`;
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
      <pre className="csv-example">{example}</pre>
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
