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

// 더 자연스러운 음성을 먼저 고른다. 기기마다 있는 음성이 달라서 이름으로 점수를 매긴다.
// Edge의 "Online (Natural)" 음성과 Chrome의 "Google 한국의"는 신경망 음성이라 가장 자연스럽다.
const VOICE_RANK: [RegExp, number][] = [
  [/natural|neural/i, 50],
  [/online/i, 30],
  [/google/i, 25],
  [/yuna|유나|sunhi|선희|injoon|인준|hyunsu|seoyeon|jimin/i, 15],
  [/premium|enhanced|고품질/i, 10],
  [/compact|espeak/i, -40],
];

function voiceScore(v: SpeechSynthesisVoice): number {
  let s = 0;
  for (const [re, n] of VOICE_RANK) if (re.test(v.name)) s += n;
  if (v.lang.toLowerCase() === "ko-kr") s += 2;
  return s;
}

function koreanVoice(): SpeechSynthesisVoice | undefined {
  const ko = window.speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith("ko"));
  return ko.sort((a, b) => voiceScore(b) - voiceScore(a))[0];
}

/** 지금 쓰는 음성 이름(화면 안내용). */
export function voiceName(): string | null {
  return ttsSupported() ? koreanVoice()?.name ?? null : null;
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
  const synth = window.speechSynthesis;
  // 쌓여 있던 안내를 지우고 이번 것만 한 번 읽는다.
  synth.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "ko-KR";
  const v = koreanVoice();
  if (v) u.voice = v;
  u.rate = v && voiceScore(v) >= 25 ? 1 : 0.9;
  synth.speak(u);
  return true;
}

// ── 서버 음성(AWS Polly mp3): 알림음과 같은 AudioContext로 재생해 자동 재생 허용이 같이 적용된다. ──
/** 받아서 디코딩한다. 실패하면 null(그때는 브라우저 음성으로 읽는다). */
export async function fetchServerAudio(path: string): Promise<AudioBuffer | null> {
  const c = getCtx();
  if (!c) return null;
  try {
    const res = await fetch(`/api${path}`, { credentials: "same-origin" });
    if (!res.ok) return null;
    return await c.decodeAudioData(await res.arrayBuffer());
  } catch {
    return null;
  }
}

/** 재생을 시작하면 true. */
export function playBuffer(buf: AudioBuffer | null): boolean {
  const c = getCtx();
  if (!c || !buf || c.state !== "running") return false;
  const src = c.createBufferSource();
  src.buffer = buf;
  src.connect(c.destination);
  src.start();
  return true;
}

/** 서버 음성을 쓸 수 있으면 그것으로, 아니면 브라우저 음성으로 한 번 읽는다. delayMs 뒤(알림음 다음)에 시작. */
export function announce(text: string, serverPath: string | null, delayMs = 900): void {
  const audio = serverPath ? fetchServerAudio(serverPath) : Promise.resolve(null);
  const startAt = Date.now() + delayMs;
  audio.then((buf) => {
    window.setTimeout(() => {
      if (!playBuffer(buf)) speak(text);
    }, Math.max(0, startAt - Date.now()));
  });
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
