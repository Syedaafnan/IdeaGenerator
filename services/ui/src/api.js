// All calls go to the gateway (M1). The address comes from /config.js at runtime.

const TOKEN_KEY = "idea.token";

export function apiBase() {
  const cfg = (typeof window !== "undefined" && window.APP_CONFIG) || {};
  return (cfg.apiBase || "/api").replace(/\/$/, "");
}

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // private mode: the token then lives only until the page is closed
  }
}

export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // nothing to clear
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Turn the different shapes of "detail" into one readable line. */
export function detailText(data, fallback) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const where = Array.isArray(d.loc) ? d.loc.filter((p) => p !== "body").join(".") : "";
        return where ? `${where}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  return fallback;
}

export async function request(method, path, body) {
  const token = getToken();
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(apiBase() + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    if (response.status === 401 && token) {
      clearToken();
      window.dispatchEvent(new Event("auth-expired"));
    }
    throw new ApiError(response.status, detailText(data, `Request failed (${response.status})`));
  }
  return data;
}

const enc = encodeURIComponent;

export const api = {
  config: () => request("GET", "/config"),
  signup: (email, password) => request("POST", "/auth/signup", { email, password }),
  login: (email, password) => request("POST", "/auth/login", { email, password }),
  getProfile: () => request("GET", "/profile"),
  putProfile: (profile) => request("PUT", "/profile", profile),
  listIdeas: () => request("GET", "/ideas"),
  saveIdea: (idea) => request("POST", "/ideas", idea),
  history: (limit = 50) => request("GET", `/history?limit=${limit}`),
  compare: (a, b) => request("GET", `/compare?a=${enc(a)}&b=${enc(b)}`),
  startDiscover: (body) => request("POST", "/runs/discover", body),
  startValidate: (body) => request("POST", "/runs/validate", body),
  getRun: (id) => request("GET", `/runs/${enc(id)}`),
  approval: (id, approve) => request("POST", `/runs/${enc(id)}/approval`, { approve }),
  answers: (id, answers) => request("POST", `/runs/${enc(id)}/answers`, { answers }),
  // A challenge starts a new validation run that carries the objection. It returns {run_id}.
  challenge: (id, body) => request("POST", `/runs/${enc(id)}/challenge`, body),
  // Saves a finished validation: the idea as a new version with its six scores, and a history row.
  // The gateway reads the verdict and the scores from the orchestrator, only the idea is sent.
  recordRun: (id, body) => request("POST", `/runs/${enc(id)}/record`, body),
};
