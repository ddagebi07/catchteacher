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
