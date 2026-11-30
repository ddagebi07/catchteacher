// 알림음. 브라우저는 사용자 조작 전 소리를 막을 수 있어서, 막히면 "소리 켜기" 버튼을 보여 준다.
let ctx: AudioContext | null = null;

function getCtx(): AudioContext | null {
  const AC = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AC) return null;
  if (!ctx) ctx = new AC();
  return ctx;
}

export function soundReady(): boolean {
  return getCtx()?.state === "running";
}

/** 사용자 조작 없이 켜지는지 시험한다. 1초 안에 running이 아니면 false. */
export async function tryUnlock(): Promise<boolean> {
  const c = getCtx();
  if (!c) return false;
  try {
    await Promise.race([c.resume(), new Promise((r) => setTimeout(r, 1000))]);
  } catch {
    /* 무시 */
  }
  return c.state === "running";
}

export function chime(times = 2): boolean {
  const c = getCtx();
  if (!c || c.state !== "running") return false;
  for (let i = 0; i < times; i++) {
    const t0 = c.currentTime + i * 0.45;
    for (const [freq, dt] of [[880, 0], [1320, 0.15]] as const) {
      const o = c.createOscillator();
      const g = c.createGain();
      o.type = "sine";
      o.frequency.value = freq;
      g.gain.setValueAtTime(0.0001, t0 + dt);
      g.gain.exponentialRampToValueAtTime(0.35, t0 + dt + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + dt + 0.35);
      o.connect(g);
      g.connect(c.destination);
      o.start(t0 + dt);
      o.stop(t0 + dt + 0.4);
    }
  }
  return true;
}

// ── 음성 안내(TTS): 브라우저 내장 speechSynthesis. 언제 읽을지는 서버가 정한다(call.announce). ──
export function ttsSupported(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
}

function koreanVoice(): SpeechSynthesisVoice | undefined {
  return window.speechSynthesis.getVoices().find((v) => v.lang.toLowerCase().startsWith("ko"));
}

/** 한국어 음성이 있는지. 목록이 늦게 오는 브라우저가 있어 최대 1.5초 기다린다. */
export async function hasKoreanVoice(): Promise<boolean> {
  if (!ttsSupported()) return false;
  if (koreanVoice()) return true;
  await new Promise<void>((r) => {
    const t = setTimeout(r, 1500);
    window.speechSynthesis.addEventListener("voiceschanged", () => { clearTimeout(t); r(); }, { once: true });
  });
  return !!koreanVoice();
}

export function speak(text: string): boolean {
  if (!ttsSupported()) return false;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "ko-KR";
  const v = koreanVoice();
  if (v) u.voice = v;
  u.rate = 0.9;
  window.speechSynthesis.speak(u);
  return true;
}

const DIGIT_KO = ["공", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"];

/**
 * 학번 읽기(사용자 지정 2026-11-30): 앞 세 자리는 한 자리씩, 4·5번째는 붙여서.
 * 10203 → "일 공 이 공삼", 30113 → "삼 공 일 일삼". 숫자 대신 한글로 넘겨 TTS가 "만이백삼"처럼 읽지 않게 한다.
 */
export function studentIdSpeech(id: string): string {
  const ko = id.split("").map((d) => DIGIT_KO[Number(d)] ?? d);
  return [...ko.slice(0, 3), ko.slice(3).join("")].filter(Boolean).join(" ");
}

/** "예시교사1 선생님, 일 공 이 공삼 학생이 복도에 있습니다." */
export function announcementText(c: { teacher_name?: string; student_id?: string | null }): string {
  const who = c.student_id ? `${studentIdSpeech(c.student_id)} 학생이` : "학생이";
  return `${c.teacher_name ?? ""} 선생님, ${who} 복도에 있습니다.`;
}
