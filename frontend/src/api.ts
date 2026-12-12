const LEGACY_KEY = 'travelcrew:profile-token';
let workflow = crypto.randomUUID();
export function startWorkflow() { workflow = crypto.randomUUID(); }

const PRIVATE_PATH = /^\/api\/(?:profile|trips)(?:\/|$)/;

export type Account = { id: string; email: string; display_name: string };

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export async function requestJson<T>(path: string, payload?: unknown): Promise<{ data: T; requests: number }> {
  const headers = new Headers({ "X-TravelCrew-Workflow": workflow });
  if (payload !== undefined) headers.set('Content-Type', 'application/json');
  const signsIn = path === '/api/auth/register' || path === '/api/auth/login';
  if (signsIn) {
    const legacy = localStorage.getItem(LEGACY_KEY);
    if (legacy && /^[a-f0-9]{64}$/.test(legacy)) headers.set('X-TravelCrew-Legacy', legacy);
  }
  const response = await fetch(path, {
    method: payload === undefined ? 'GET' : 'POST',
    headers,
    credentials: 'same-origin',
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  const body = response.status === 204 ? undefined : await response.json().catch(() => undefined);
  if (!response.ok) {
    if (response.status === 401 && PRIVATE_PATH.test(path)) {
      window.dispatchEvent(new Event('travelcrew:session-expired'));
    }
    const detail = body?.detail;
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join(', ') : detail;
    throw new ApiError(response.status, typeof message === 'string' ? message : 'Nie udało się wykonać zapytania.');
  }
  if (signsIn) localStorage.removeItem(LEGACY_KEY);
  return { data: body as T, requests: Number(response.headers.get('X-SerpApi-Requests') ?? 0) };
}

export async function postJson<T>(path: string, payload: unknown): Promise<T> {
  return (await requestJson<T>(path, payload)).data;
}

