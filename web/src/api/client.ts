// 서버 API 호출. 오류는 서버의 {"error": {code, message, retry_after}} 형식을 그대로 쓴다(PLAN 5).

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public retryAfter?: number,
    public details?: string[],
    public choices?: { teacher_id: number; name: string; office: string }[],
  ) {
    super(message);
  }
}

/** 서버가 잠시 멈춘 상태(업데이트·재시작 중, 연결 끊김). 화면은 오류 대신 '잠시만 기다려 주세요'로 보여 주고 다시 시도한다. */
export const WAIT_MESSAGE = "잠시만 기다려 주세요. 서버를 준비하고 있어요.";
export function isServerDown(e: unknown): boolean {
  return !(e instanceof ApiError) || e.status === 0 || e.status === 502 || e.status === 503 || e.status === 504;
}

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", WAIT_MESSAGE);
  }
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    // 업데이트로 서버가 재시작하는 동안 앞단(Caddy)이 HTML 오류 페이지를 준다
    throw new ApiError(res.ok ? 502 : res.status, "unavailable", WAIT_MESSAGE);
  }
  if (!res.ok && (res.status === 502 || res.status === 503 || res.status === 504) && !data?.error) {
    throw new ApiError(res.status, "unavailable", WAIT_MESSAGE);
  }
  if (!res.ok) {
    const e = data?.error ?? {};
    throw new ApiError(res.status, e.code ?? "error", e.message ?? "요청을 처리할 수 없습니다.", e.retry_after, e.details, e.choices);
  }
  return data as T;
}

export const get = <T,>(p: string) => api<T>("GET", p);
export const post = <T,>(p: string, b?: unknown) => api<T>("POST", p, b ?? {});
export const put = <T,>(p: string, b: unknown) => api<T>("PUT", p, b);
export const patch = <T,>(p: string, b: unknown) => api<T>("PATCH", p, b);
