import { useEffect, useState } from "react";
import { ApiError, api, get, post } from "../api/client";

// 학교 등록 코드(사용자 승인 2026-12-29): 여는 동안 선생님들이 이름과 이 코드로 스스로 등록한다. 코드는 열 때 한 번만 보인다.
const HOURS = [{ h: 2, label: "2시간" }, { h: 24, label: "하루" }, { h: 72, label: "3일" }, { h: 168, label: "7일" }];
const when = (iso: string) =>
  new Date(iso).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Seoul" });

export function JoinCodeCard() {
  const [until, setUntil] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [hours, setHours] = useState(24);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    get<{ expires_at: string | null }>("/admin/join-code").then((r) => setUntil(r.expires_at)).catch(() => undefined);
  }, []);

  const run = async (f: () => Promise<void>) => {
    setErr("");
    setCopied(false);
    try { await f(); } catch (e) { setErr(e instanceof ApiError ? e.message : "처리하지 못했습니다."); }
  };
  const open = () => run(async () => {
    const r = await post<{ code: string; expires_at: string }>("/admin/join-code", { hours });
    setCode(r.code);
    setUntil(r.expires_at);
  });
  const close = () => run(async () => {
    await api("DELETE", "/admin/join-code");
    setCode("");
    setUntil(null);
  });

  return (
    <section className="card stack" aria-label="선생님 한꺼번에 등록">
      <h2>선생님 한꺼번에 등록</h2>
      <p className="muted">코드를 열고 선생님들께 알려 주세요. 선생님은 PC 프로그램이나 휴대폰에서 이름과 이 코드로 스스로 등록해요. 학생에게 보이지 않게 해 주세요.</p>
      {until && <p><span className="badge success">열려 있음</span> {when(until)}까지</p>}
      {code && (
        <div className="pair-result" role="status" aria-live="polite">
          <div className="muted">학교 등록 코드</div>
          <div className="pair-code">{code}</div>
          <div className="muted">이 화면을 떠나면 다시 볼 수 없어요. 잊었으면 새로 여세요.</div>
          <button className="btn" onClick={async () => {
            try { await navigator.clipboard.writeText(code); setCopied(true); } catch { setCopied(false); }
          }}>{copied ? "복사했어요" : "코드 복사"}</button>
        </div>
      )}
      <div className="row">
        <select className="input" value={hours} aria-label="여는 시간" onChange={(e) => setHours(Number(e.target.value))}>
          {HOURS.map((x) => <option key={x.h} value={x.h}>{x.label} 동안</option>)}
        </select>
        <button className="btn primary" onClick={open}>{until ? "새 코드로 바꾸기" : "코드 열기"}</button>
        {until && <button className="btn" onClick={close}>지금 닫기</button>}
      </div>
      {err && <div className="banner danger" role="alert">{err}</div>}
      <p className="muted">관리자 권한이 있는 선생님의 휴대폰은 아래 '등록 코드 만들기'의 1회용 코드로 등록해요.</p>
    </section>
  );
}
