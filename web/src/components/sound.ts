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

// 받침이 있으면 "으로", 없거나 ㄹ이면 "로"
const CATEGORY_WITH_PARTICLE: Record<string, string> = {
  question: "질문으로", consult: "상담으로", submit: "제출로", etc: "용건으로",
};

/** "예시교사1 선생님, 학번 1 0 2 0 3 학생이 질문으로 찾습니다." 학번은 한 자리씩 읽는다. */
export function announcementText(c: { teacher_name?: string; student_id?: string | null; category: string }): string {
  const who = c.student_id ? `학번 ${c.student_id.split("").join(" ")} 학생이` : "학생이";
  return `${c.teacher_name ?? ""} 선생님, ${who} ${CATEGORY_WITH_PARTICLE[c.category] ?? ""} 찾습니다.`;
}
