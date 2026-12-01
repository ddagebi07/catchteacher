import { useEffect, useState } from "react";
import { useLocation } from "react-router";

// 새 버전 자동 반영(사용자 지시 2026-12-01). 서버에 새 웹이 배포되면 index.html의 스크립트 파일 이름(내용 해시)이 바뀐다.
// 1분마다 index.html을 캐시 없이 읽어 지금 쓰는 스크립트와 다르면, 쓰는 중이 아닐 때 저절로 새로 고친다.
// - 열린 창(.sheet)이 있거나, 입력 칸에 커서가 있거나, 최근 20초 안에 누른 적이 있으면 기다린다.
// - 관리 화면은 고치던 내용이 사라질 수 있어 새로 고치지 않고 안내만 띄운다.
const CHECK_MS = 60_000;
const IDLE_MS = 20_000;

function scriptSrc(html: string): string | null {
  const m = html.match(/<script[^>]*type="module"[^>]*src="([^"]+)"/) ?? html.match(/<script[^>]*src="([^"]+)"[^>]*type="module"/);
  return m ? m[1] : null;
}

function currentSrc(): string | null {
  const el = document.querySelector<HTMLScriptElement>('script[type="module"][src]');
  return el?.getAttribute("src") ?? null;
}

async function newVersionAvailable(): Promise<boolean> {
  const mine = currentSrc();
  if (!mine) return false;
  try {
    const r = await fetch("/", { cache: "no-store", headers: { Accept: "text/html" } });
    if (!r.ok) return false;
    const theirs = scriptSrc(await r.text());
    return theirs != null && theirs !== mine;
  } catch {
    return false;
  }
}

function busy(lastTouch: number): boolean {
  if (Date.now() - lastTouch < IDLE_MS) return true;
  if (document.querySelector(".sheet")) return true;
  const a = document.activeElement;
  return !!a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.tagName === "SELECT");
}

export function UpdateWatcher() {
  const [pending, setPending] = useState(false);
  const admin = useLocation().pathname.startsWith("/admin");

  useEffect(() => {
    if (pending) return;
    let stop = false;
    const check = async () => {
      if (!stop && (await newVersionAvailable())) setPending(true);
    };
    const t = window.setInterval(check, CHECK_MS);
    const onVisible = () => document.visibilityState === "visible" && check();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stop = true;
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [pending]);

  useEffect(() => {
    if (!pending || admin) return;
    let lastTouch = 0;
    const touch = () => (lastTouch = Date.now());
    window.addEventListener("pointerdown", touch);
    window.addEventListener("keydown", touch);
    const t = window.setInterval(() => {
      if (!busy(lastTouch)) window.location.reload();
    }, 2000);
    return () => {
      window.removeEventListener("pointerdown", touch);
      window.removeEventListener("keydown", touch);
      window.clearInterval(t);
    };
  }, [pending, admin]);

  if (!pending || !admin) return null;
  return (
    <div className="banner warning update-banner" role="status">
      새 버전이 있어요. 저장할 것을 저장한 뒤 새로 고쳐 주세요.
      <button type="button" className="btn primary" onClick={() => window.location.reload()}>
        새로 고침
      </button>
    </div>
  );
}
