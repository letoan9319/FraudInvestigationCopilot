export class ApiError extends Error {
  constructor(status, message, suggestions) {
    super(message);
    this.status = status;
    this.suggestions = suggestions;
  }
}

async function request(path, body, signal) {
  const response = await fetch("/api/v1" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const suggestions = Array.isArray(error.suggestions)
      ? error.suggestions.filter(item => typeof item === "string")
      : [];
    throw new ApiError(response.status, error.message ?? "Không thể tải dữ liệu.", suggestions);
  }
  return response.json();
}

export const api = {
  enter: signal => request("/session", {}, signal),
  workspace: signal => request("/workspace", undefined, signal),
  view: (id, revision, signal) => request(
    `/alerts/${encodeURIComponent(id)}?snapshot_revision=${encodeURIComponent(revision)}`, undefined, signal,
  ),
  investigate: body => request("/investigations", body),
  report: body => request("/reports", body),
  start: () => request("/simulations", { scenario_id: "LIVE_POLICE" }),
  reset: () => request("/reset", {}),
};
