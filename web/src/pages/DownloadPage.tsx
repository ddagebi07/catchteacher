import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api, isServerDown, WAIT_MESSAGE } from "../api/client";
import "./download.css";

type Latest = { build: number; version: string; sha256: string; size: number; url: string; updated_at?: string | null };

const STEPS: { title: string; body: string }[] = [
  { title: "내려받기", body: "위의 파란 버튼을 눌러 CatchTeacher.exe를 받으세요. 브라우저가 '위험한 파일'이라고 물으면 '유지'를 눌러 주세요." },
  { title: "실행하기", body: "받은 파일을 두 번 누르면 됩니다. 'Windows의 PC 보호' 창이 뜨면 '추가 정보'를 누른 뒤 '실행'을 눌러 주세요. 처음 한 번만 나와요." },
  { title: "내 이름과 학교 코드 넣기", body: "'처음 한 번만 연결해 주세요' 창에 선생님 이름과 학교 관리자에게 받은 학교 등록 코드를 넣고 '연결'을 누르세요. 같은 이름이 여러 분이면 교무실을 보고 고르면 됩니다." },
  { title: "작은 동그라미 찾기", body: "작업표시줄 오른쪽에 파랑·빨강·회색 동그라미가 생깁니다. 안 보이면 ^ 를 눌러 숨겨진 아이콘을 열고, 동그라미를 끌어서 밖에 두세요." },
];

function sizeText(bytes: number): string {
  return `${(bytes / 1024 / 1024).toFixed(1)}MB`;
}

function dateText(iso?: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", timeZone: "Asia/Seoul" });
}

export function DownloadPage() {
  const [info, setInfo] = useState<Latest | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "none" | "down">("loading");

  useEffect(() => {
    let alive = true;
    api<Latest>("GET", "/agent/latest")
      .then((d) => alive && (setInfo(d), setState("ready")))
      .catch((e) => alive && setState(isServerDown(e) ? "down" : "none"));
    return () => {
      alive = false;
    };
  }, []);

  return (
    <main className="page stack download">
      <header className="stack">
        <h1>선생님 호출 PC 프로그램</h1>
        <p className="muted">학생이 부르면 내 컴퓨터 화면에 바로 알려 드려요. 로그인 없이 받을 수 있어요.</p>
      </header>

      <section className="card stack get">
        {state === "ready" && info ? (
          <>
            <a className="btn primary block big" href={info.url} download>
              Windows용 내려받기
            </a>
            <p className="muted center">
              버전 {info.version} · {sizeText(info.size)}
              {info.updated_at ? ` · ${dateText(info.updated_at)}` : ""}
            </p>
          </>
        ) : state === "loading" ? (
          <p className="muted center">불러오는 중이에요…</p>
        ) : state === "down" ? (
          <div className="banner warning">{WAIT_MESSAGE}</div>
        ) : (
          <div className="banner warning">아직 내려받을 수 있는 파일이 없어요. 잠시 뒤에 다시 열어 보세요.</div>
        )}
      </section>

      <section className="card stack">
        <h2>설치는 이렇게 하세요</h2>
        <ol className="steps">
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <span className="num" aria-hidden="true">{i + 1}</span>
              <div>
                <strong>{s.title}</strong>
                <p>{s.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="card stack">
        <h2>설치한 뒤에는</h2>
        <ul className="plain">
          <li>컴퓨터를 켜면 저절로 시작되고, 새 버전이 나오면 알아서 업데이트돼요.</li>
          <li>호출이 오면 화면 오른쪽 아래에 알림이 떠요. '지금 나감', 'N분 뒤 나가기', '어려움' 중 하나를 누르세요.</li>
          <li>동그라미를 누르면 상태(재실·방해금지·부재)를 바꾸고, 사용 안내를 다시 볼 수 있어요(설정 탭 → 사용 안내 보기).</li>
        </ul>
      </section>

      {info && (
        <details className="card verify">
          <summary>파일이 맞는지 확인하고 싶을 때</summary>
          <p className="muted">내려받은 파일의 SHA-256 값이 아래와 같으면 이 서버에서 받은 그대로예요.</p>
          <code>{info.sha256}</code>
        </details>
      )}

      <footer className="muted center">
        <Link to="/">처음 화면으로</Link>
      </footer>
    </main>
  );
}
