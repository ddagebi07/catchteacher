import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError, get, isServerDown, post } from "../api/client";
import type { DeviceKind, Me } from "../api/types";

/**
 * 이 화면을 쓸 수 있는 기기인지 확인하고, 아니면 1회용 코드로 등록하게 한다(PLAN 4.3).
 * 코드는 관리자가 CLI로 발급한다: pair-code teacher|kiosk|board|admin
 * 서버가 업데이트·재시작 중이라 닿지 않으면 오류 대신 '잠시만 기다려 주세요'를 보여 주고 5초마다 저절로 다시 시도한다(사용자 지시 2026-12-01).
 */
const RETRY_MS = 5_000;
const USUAL_WAIT_MS = 3 * 60_000;
export function DeviceGate({
  kinds,
  allow,
  title,
  hint,
  byName,
  children,
}: {
  kinds: DeviceKind[];
  /** kinds 밖의 기기라도 들여보낼 조건(예: 관리자 권한을 받은 선생님). */
  allow?: (me: Me) => boolean;
  title: string;
  hint: string;
  /** 선생님 화면: 성명(한글)과 학교 등록 코드로도 등록할 수 있다(사용자 승인 2026-12-29). 한글이 있으면 성명, 아니면 1회용 코드로 본다. */
  byName?: boolean;
  children: (me: Me) => ReactNode;
}) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [code, setCode] = useState("");
  const [schoolCode, setSchoolCode] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  // 같은 이름의 선생님이 여럿일 때 고르게 한다
  const [choices, setChoices] = useState<{ teacher_id: number; name: string; office: string }[] | null>(null);
  // 서버가 닿지 않기 시작한 시각(null이면 정상)
  const [downSince, setDownSince] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setMe(await get<Me>("/me"));
      setDownSince(null);
    } catch (e) {
      if (isServerDown(e)) {
        setDownSince((d) => d ?? Date.now());
        return;
      }
      setDownSince(null);
      if (e instanceof ApiError && e.status === 401) setMe(null);
      else {
        setErr(e instanceof ApiError ? e.message : "확인하지 못했습니다.");
        setMe(null);
      }
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 기다리는 동안 저절로 다시 시도
  useEffect(() => {
    if (downSince == null) return;
    const t = window.setInterval(load, RETRY_MS);
    return () => window.clearInterval(t);
  }, [downSince, load]);

  if (downSince != null) return <ServerWait since={downSince} />;
  if (me === undefined) return <div className="page muted">불러오는 중…</div>;
  if (me && (kinds.includes(me.device_kind) || allow?.(me))) return <>{children(me)}</>;

  const isName = byName === true && /[\u3131-\u318e\uac00-\ud7a3]/.test(code);
  const submit = async (e: React.FormEvent | null, teacherId?: number) => {
    e?.preventDefault();
    setBusy(true);
    setErr("");
    try {
      if (isName) {
        await post("/devices/pair-by-name", { name: code.trim(), school_code: schoolCode, label: title, client: "web", ...(teacherId ? { teacher_id: teacherId } : {}) });
      } else {
        await post("/devices/pair", { code, label: title, client: "web" });
      }
      setCode("");
      setSchoolCode("");
      setChoices(null);
      await load();
    } catch (e2) {
      if (isServerDown(e2)) setDownSince(Date.now());
      else if (e2 instanceof ApiError && e2.code === "ambiguous_name" && e2.choices?.length) setChoices(e2.choices);
      else setErr(e2 instanceof ApiError ? e2.message : "등록하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };
  const isCode = (s: string) => s.replace(/[-\s]/g, "").length === 8;
  const ready = isName ? code.trim().length >= 2 && isCode(schoolCode) : isCode(code);

  return (
    <main className="page">
      <div className="topbar"><h1>{title} 등록</h1></div>
      <form className="card stack" onSubmit={(e) => submit(e)}>
        {me && <div className="banner warning">이 기기는 다른 용도({me.device_kind})로 등록되어 있습니다. 새 코드를 넣으면 바뀝니다.</div>}
        <p className="muted">{hint}</p>
        <label className="stack">
          <span>{byName ? "선생님 성명 (또는 1회용 등록 코드 8자리)" : "등록 코드 8자리"}</span>
          <input
            className="input"
            value={code}
            onChange={(e) => {
              setCode(byName ? e.target.value : e.target.value.toUpperCase());
              setChoices(null);
            }}
            maxLength={byName ? 30 : 9}
            autoComplete="off"
            autoCapitalize={byName ? "none" : "characters"}
            placeholder={byName ? "예: 홍길동" : "ABCD-EFGH"}
            aria-label={byName ? "성명 또는 등록 코드" : "등록 코드"}
          />
        </label>
        {isName && (
          <label className="stack">
            <span>학교 등록 코드 8자리</span>
            <input className="input" value={schoolCode} maxLength={9} autoComplete="off" autoCapitalize="characters" placeholder="ABCD-EFGH"
              onChange={(e) => { setSchoolCode(e.target.value.toUpperCase()); setChoices(null); }} />
          </label>
        )}
        {choices && (
          <div className="stack" role="group" aria-label="같은 이름의 선생님">
            <p className="muted">같은 이름의 선생님이 여러 분 계세요. 본인을 골라 주세요.</p>
            {choices.map((c) => (
              <button type="button" key={c.teacher_id} className="btn block" disabled={busy} onClick={() => submit(null, c.teacher_id)}>
                {c.name} · {c.office}
              </button>
            ))}
          </div>
        )}
        {err && <div className="banner danger" role="alert">{err}</div>}
        <button className="btn primary" disabled={busy || !ready}>{byName ? "연결" : "등록"}</button>
      </form>
    </main>
  );
}

/** 서버를 기다리는 화면. 기술 용어 없이, 얼마나 걸리는지 알려 준다. */
function ServerWait({ since }: { since: number }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);
  const waited = now - since;
  const long = waited > USUAL_WAIT_MS;
  const left = Math.max(0, Math.ceil((USUAL_WAIT_MS - waited) / 60_000));
  return (
    <main className="page server-wait" role="status" aria-live="polite">
      <div className="server-wait-spinner" aria-hidden />
      <h1>잠시만 기다려 주세요…</h1>
      {!long ? (
        <p className="muted">서버를 준비하는 중이에요(새 버전으로 바꾸는 중일 수 있어요). 보통 3분 안에 끝나요{left > 0 ? ` (약 ${left}분 남음)` : ""}. 끝나면 저절로 열려요.</p>
      ) : (
        <p className="muted">생각보다 오래 걸리고 있어요. 계속 다시 연결하는 중이에요. 10분 넘게 이 화면이면 관리자에게 알려 주세요.</p>
      )}
    </main>
  );
}
