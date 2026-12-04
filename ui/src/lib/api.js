// Thin client for the NeuraHack API (see docs/API_CONTRACT.md). Every error is {detail: {error, message}}.
import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
  } catch {
    throw new ApiError(0, "network", "The server can't be reached.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const d = body?.detail || {};
    throw new ApiError(res.status, d.error || "error", d.message || `Request failed (${res.status}).`);
  }
  return body;
}

export const api = {
  queue: () => request("/api/queue"),
  status: () => request("/api/status"),
  map: () => request("/api/map"),
  dma: (id) => request(`/api/dma/${encodeURIComponent(id)}`),
  explain: (id, lang) => request(`/api/dma/${encodeURIComponent(id)}/explain?lang=${lang === "bn" ? "bn" : "en"}`),
  createCase: (body) => request("/api/cases", { method: "POST", body: JSON.stringify(body) }),
  transition: (caseId, body) =>
    request(`/api/cases/${encodeURIComponent(caseId)}/transition`, { method: "POST", body: JSON.stringify(body) }),
  replay: (scenario) => request(`/api/replay/${scenario}`, { method: "POST" }),
  reset: () => request("/api/reset", { method: "POST" }),
};

// Fetches now and every `ms`; keeps the last good data when a refresh fails.
export function usePoll(fn, ms, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const load = useCallback(async () => {
    try {
      const data = await fnRef.current();
      setState({ data, error: null, loading: false });
    } catch (error) {
      setState((s) => ({ data: s.data, error, loading: false }));
    }
  }, []);
  useEffect(() => {
    setState({ data: null, error: null, loading: true });
    load();
    if (!ms) return undefined;
    const t = setInterval(load, ms);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, ms, ...deps]);
  return { ...state, reload: load };
}
