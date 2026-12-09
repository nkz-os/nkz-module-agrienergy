import { API_ORIGIN } from './apiOrigin';

/** Same-site cookie auth request against the platform API origin. */
export function fetchWithAuth(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${API_ORIGIN}${path}`, {
    credentials: 'include',
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  });
}
