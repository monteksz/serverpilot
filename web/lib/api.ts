import type { TokenPair } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "";
const PREFIX = "/api/v1";

export class ApiError extends Error {
  status: number;
  code: string;
  detail?: unknown;

  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const TOKEN_KEY = "serverpilot.tokens";

export interface StoredTokens {
  access: string;
  refresh: string;
}

export function loadTokens(): StoredTokens | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(TOKEN_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as StoredTokens;
  } catch {
    return null;
  }
}

export function saveTokens(tokens: StoredTokens | null): void {
  if (typeof window === "undefined") return;
  if (!tokens) {
    window.localStorage.removeItem(TOKEN_KEY);
    return;
  }
  window.localStorage.setItem(TOKEN_KEY, JSON.stringify(tokens));
}

let refreshInFlight: Promise<StoredTokens | null> | null = null;

async function refreshTokens(): Promise<StoredTokens | null> {
  const current = loadTokens();
  if (!current?.refresh) return null;
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const response = await fetch(`${BASE}${PREFIX}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: current.refresh }),
      });
      if (!response.ok) {
        saveTokens(null);
        return null;
      }
      const data = (await response.json()) as TokenPair;
      const tokens = { access: data.access_token, refresh: data.refresh_token };
      saveTokens(tokens);
      return tokens;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  auth?: boolean;
  retryOnUnauthorized?: boolean;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, query, auth = true, retryOnUnauthorized = true } = options;
  const url = new URL(`${BASE}${PREFIX}${path}`, typeof window === "undefined" ? "http://localhost" : window.location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (auth) {
    const tokens = loadTokens();
    if (tokens?.access) headers.Authorization = `Bearer ${tokens.access}`;
  }
  const finalUrl = BASE ? `${url.origin}${url.pathname}${url.search}` : `${url.pathname}${url.search}`;
  const response = await fetch(finalUrl, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });

  if (response.status === 401 && auth && retryOnUnauthorized) {
    const refreshed = await refreshTokens();
    if (refreshed) {
      return request<T>(path, { ...options, retryOnUnauthorized: false });
    }
    if (typeof window !== "undefined") {
      saveTokens(null);
      if (!window.location.pathname.startsWith("/login")) {
        window.location.href = "/login";
      }
    }
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  const payload = text ? JSON.parse(text) : null;

  if (!response.ok) {
    const error = payload?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? response.statusText,
      error?.detail,
    );
  }
  return payload as T;
}

export const api = {
  login: (email: string, password: string) =>
    request<TokenPair>("/auth/login", { method: "POST", body: { email, password }, auth: false }),
  register: (email: string, password: string, fullName?: string) =>
    request<TokenPair>("/auth/register", {
      method: "POST",
      body: { email, password, full_name: fullName },
      auth: false,
    }),
  me: () => request("/auth/me"),
  logout: (refreshToken: string) =>
    request<void>("/auth/logout", { method: "POST", body: { refresh_token: refreshToken } }),
};
