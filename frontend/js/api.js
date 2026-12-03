// API client: the only file that knows the backend URL and how to call it.

// In production (Render) and with `python -m backend.app`, Flask serves this
// page and the API from the same origin, so requests use relative URLs.
// Only the optional local static server (python -m http.server 8000) needs
// the cross-origin URL of the local Flask backend.
const LOCAL_STATIC_DEV_PORT = "8000";
const LOCAL_API_BASE = "http://127.0.0.1:5050";

function resolveApiBase() {
  if (window.OPTIONLAB_API_BASE !== undefined) return window.OPTIONLAB_API_BASE;
  const isLocalHost = ["localhost", "127.0.0.1"].includes(location.hostname);
  if (isLocalHost && location.port === LOCAL_STATIC_DEV_PORT) return LOCAL_API_BASE;
  return ""; // same origin
}

export const API_BASE = resolveApiBase();

/** Error with a user-facing message and, for validation errors, the offending field. */
export class ApiError extends Error {
  constructor(message, { field = null, status = 0 } = {}) {
    super(message);
    this.name = "ApiError";
    this.field = field;
    this.status = status;
  }
}

async function request(path, { method = "GET", body, signal } = {}) {
  let response;
  try {
    response = await fetch(API_BASE + path, {
      method,
      signal,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new ApiError(`Cannot reach the OptionLab server (${API_BASE || location.origin}). Is the backend running?`);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    // fall through: non-JSON body
  }
  if (!response.ok) {
    const message = data?.error ?? `Server error (HTTP ${response.status})`;
    throw new ApiError(message, { field: data?.field ?? null, status: response.status });
  }
  return data;
}

export const api = {
  health: (opts) => request("/api/health", opts),
  presets: (opts) => request("/api/strategies/presets", opts),
  price: (body, opts) => request("/api/price", { method: "POST", body, ...opts }),
  buildPreset: (body, opts) => request("/api/strategy/preset", { method: "POST", body, ...opts }),
  payoff: (body, opts) => request("/api/strategy/payoff", { method: "POST", body, ...opts }),
  scenario: (body, opts) => request("/api/strategy/scenario", { method: "POST", body, ...opts }),
  simulate: (body, opts) => request("/api/simulate", { method: "POST", body, ...opts }),
};

/**
 * Wraps a request so only the most recent call's result is used.
 * A new call aborts the previous in-flight request; a response that
 * arrives after a newer call started resolves to `null` (stale).
 */
export function latestOnly() {
  let sequence = 0;
  let controller = null;
  return async function run(makeRequest) {
    const id = ++sequence;
    controller?.abort();
    controller = new AbortController();
    try {
      const result = await makeRequest(controller.signal);
      return id === sequence ? result : null;
    } catch (err) {
      if (err.name === "AbortError" || id !== sequence) return null;
      throw err;
    }
  };
}
