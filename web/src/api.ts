import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {}

/** Every request goes to the local server that served this page. */
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const raw = body instanceof Blob;
  const headers: Record<string, string> = { "X-Fine-Print": "1" };
  if (body !== undefined && !raw) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers,
      body: raw ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Fine Print is not answering. Check that it is still running on this computer.");
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(problem(data, response.status));
  return data as T;
}

function problem(data: unknown, status: number): string {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]) {
    const first = detail[0] as { loc?: unknown[]; msg?: string };
    return `${String(first.loc?.at(-1) ?? "Value")}: ${first.msg ?? "is not valid"}`;
  }
  return `Something went wrong (${status}). Try again.`;
}

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
  set: (value: T) => void;
}

/** Load a path, and keep the old data on screen while it reloads. */
export function useApi<T>(path: string): Loaded<T> {
  const [state, setState] = useState<{ path: string; data: T | null; error: string | null }>({
    path,
    data: null,
    error: null,
  });
  const latest = useRef(0);
  const reload = useCallback(() => {
    const mine = ++latest.current;
    api<T>(path).then(
      (data) => mine === latest.current && setState({ path, data, error: null }),
      (e: Error) => mine === latest.current && setState((old) => ({ path, data: old.path === path ? old.data : null, error: e.message })),
    );
  }, [path]);
  useEffect(reload, [reload]);
  const set = useCallback((data: T) => setState({ path, data, error: null }), [path]);
  const current = state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : null, reload, set };
}

/** Start a download from this server without leaving the page. */
export function download(path: string): void {
  const link = document.createElement("a");
  link.href = `/api/${path}`;
  link.download = "";
  document.body.append(link);
  link.click();
  link.remove();
}
