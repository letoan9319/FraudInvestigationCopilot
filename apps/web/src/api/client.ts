import type { components } from "./schema";

type Schema = components["schemas"];
export type Workspace = Schema["Workspace"];
export type CaseView = Schema["CaseView"];
export type Graph = Schema["Graph"];
export type Plan = Schema["Plan"];
export type Report = Schema["Report"];

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

async function request<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store", signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new ApiError(response.status, error.message ?? "Không thể tải dữ liệu.");
  }
  return response.json();
}

export const api = {
  enter: () => request<Workspace>("/session", {}),
  workspace: (signal?: AbortSignal) => request<Workspace>("/workspace", undefined, signal),
  view: (id: string, revision: string, signal?: AbortSignal) =>
    request<CaseView>(`/alerts/${encodeURIComponent(id)}?snapshot_revision=${encodeURIComponent(revision)}`, undefined, signal),
  investigate: (body: Schema["Ask"]) => request<Schema["Investigation"]>("/investigations", body),
  report: (body: Schema["ReportRequest"]) => request<Report>("/reports", body),
  start: () => request<Workspace>("/simulations", { scenario_id: "LIVE_POLICE" }),
  reset: () => request<Workspace>("/reset", {}),
};
