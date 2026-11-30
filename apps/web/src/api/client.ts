import type { components } from "./schema";

type Schema = components["schemas"];
export type Workspace = Schema["Workspace"];
export type AlertSummary = Schema["AlertSummary"];
export type CaseView = Schema["CaseView"];
export type Evidence = Schema["Evidence"];
export type Finding = Schema["Finding"];
export type Graph = Schema["Graph"];
export type Plan = Schema["Plan"];
export type Report = Schema["Report"];
export type Investigation = Schema["Investigation"];
export type Explanation = Schema["Explanation"];

export class ApiError extends Error {
  readonly suggestions: string[];
  constructor(readonly status: number, message: string, suggestions: string[] = []) {
    super(message);
    this.suggestions = suggestions;
  }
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
    const suggestions = Array.isArray(error.suggestions)
      ? error.suggestions.filter((item: unknown): item is string => typeof item === "string")
      : [];
    throw new ApiError(response.status, error.message ?? "Không thể tải dữ liệu.", suggestions);
  }
  return response.json();
}

export const api = {
  enter: () => request<Workspace>("/session", {}),
  workspace: (signal?: AbortSignal) => request<Workspace>("/workspace", undefined, signal),
  view: (id: string, revision: string, signal?: AbortSignal) =>
    request<CaseView>(`/alerts/${encodeURIComponent(id)}?snapshot_revision=${encodeURIComponent(revision)}`, undefined, signal),
  investigate: (body: Schema["Ask"], signal?: AbortSignal) =>
    request<Investigation>("/investigations", body, signal),
  explain: (body: Schema["ExplainRequest"], signal?: AbortSignal) =>
    request<Explanation>("/explanations", body, signal),
  report: (body: Schema["ReportRequest"]) => request<Report>("/reports", body),
  start: () => request<Workspace>("/simulations", { scenario_id: "LIVE_POLICE" }),
  reset: () => request<Workspace>("/reset", {}),
};
