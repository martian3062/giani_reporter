/** Dashboard sign-in (email allow-list, session cookie set by the API). */

const API_URL = (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");

export class AuthError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    let message = response.status === 401 ? "Sign in required" : `Request failed with ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      /* non-JSON */
    }
    throw new AuthError(message, response.status);
  }
  return (await response.json()) as T;
}

export interface Me {
  email: string;
  accounts_configured: boolean;
}

export const authApi = {
  me: () => call<Me>("/auth/me"),
  login: (email: string, password: string) =>
    call<{ email: string }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => call<{ ok: boolean }>("/auth/logout", { method: "POST" }),
};

/** Send the browser to the login page, remembering where it was. */
export const goToLogin = () => {
  if (window.location.pathname.startsWith("/login")) return;
  const next = encodeURIComponent(window.location.pathname + window.location.search);
  window.location.assign(`/login?next=${next}`);
};
