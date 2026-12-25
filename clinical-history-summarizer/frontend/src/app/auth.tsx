"use client";

import { useState, useSyncExternalStore } from "react";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

// The token lives in sessionStorage, so closing the tab signs you out.
const KEY = "chs_token";
const listeners = new Set<() => void>();

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

const readToken = () => sessionStorage.getItem(KEY) ?? "";

function setToken(token: string) {
  if (token) sessionStorage.setItem(KEY, token);
  else sessionStorage.removeItem(KEY);
  listeners.forEach((listener) => listener());
}

/** fetch() against the API with the login token. A 401 returns to the sign-in screen. */
export async function apiFetch(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${readToken()}`);
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (res.status === 401) setToken("");
  return res;
}

function LoginForm() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const signIn = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await fetch(`${API_URL}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) setError(typeof data.detail === "string" ? data.detail : "Sign in failed.");
      else setToken(data.token);
    } catch {
      setError("Cannot reach the server.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex flex-1 items-center justify-center p-6">
      <form onSubmit={signIn} className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-8 shadow-sm text-slate-900">
        <h1 className="text-xl font-semibold">Clinical History Summarizer</h1>
        <label className="block text-sm font-medium">
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
          />
        </label>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        <button type="submit" disabled={busy} className="w-full rounded-lg bg-slate-900 px-3 py-2 text-white disabled:opacity-50">
          {busy ? "Signing in..." : "Sign in"}
        </button>
      </form>
    </main>
  );
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  // null during server rendering, before the browser's storage can be read.
  const token = useSyncExternalStore<string | null>(subscribe, readToken, () => null);
  if (token === null) return null;
  return token ? children : <LoginForm />;
}

export const signOut = () => setToken("");
