import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ApiError, get, post } from "../api/client";
import type { DeviceKind, Me } from "../api/types";

/**
 * 이 화면을 쓸 수 있는 기기인지 확인하고, 아니면 1회용 코드로 등록하게 한다(PLAN 4.3).
 * 코드는 관리자가 CLI로 발급한다: pair-code teacher|kiosk|board|admin
 */
export function DeviceGate({
  kinds,
  allow,
  title,
  hint,
  children,
}: {
  kinds: DeviceKind[];
  /** kinds 밖의 기기라도 들여보낼 조건(예: 관리자 권한을 받은 선생님). */
  allow?: (me: Me) => boolean;
  title: string;
  hint: string;
  children: (me: Me) => ReactNode;
}) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [code, setCode] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setMe(await get<Me>("/me"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setMe(null);
      else {
        setErr(e instanceof ApiError ? e.message : "서버에 연결할 수 없습니다.");
        setMe(null);
      }
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (me === undefined) return <div className="page muted">불러오는 중…</div>;
  if (me && (kinds.includes(me.device_kind) || allow?.(me))) return <>{children(me)}</>;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      await post("/devices/pair", { code, label: title, client: "web" });
      setCode("");
      await load();
    } catch (e2) {
      setErr(e2 instanceof ApiError ? e2.message : "등록하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="page">
      <div className="topbar"><h1>{title} 등록</h1></div>
      <form className="card stack" onSubmit={submit}>
        {me && <div className="banner warning">이 기기는 다른 용도({me.device_kind})로 등록되어 있습니다. 새 코드를 넣으면 바뀝니다.</div>}
        <p className="muted">{hint}</p>
        <label className="stack">
          <span>등록 코드 8자리</span>
          <input
            className="input"
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            maxLength={9}
            autoComplete="off"
            autoCapitalize="characters"
            placeholder="ABCD-EFGH"
            aria-label="등록 코드"
          />
        </label>
        {err && <div className="banner danger" role="alert">{err}</div>}
        <button className="btn primary" disabled={busy || code.replace(/[-\s]/g, "").length !== 8}>등록</button>
      </form>
    </main>
  );
}
