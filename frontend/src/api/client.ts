// The one HTTP client of the web app. Every API answer is an envelope (spec/api.md):
//   success  {"data": T}
//   failure  {"error": {code, message, hint?, details?}}
// Functions here return T or throw ApiError; nothing else in the app calls fetch for JSON.

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly hint?: string;
  readonly details?: unknown;

  constructor(status: number, code: string, message: string, hint?: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.hint = hint;
    this.details = details;
  }
}

type ErrorEnvelope = { error?: { code?: string; message?: string; hint?: string; details?: unknown } };
export type Query = Record<string, string | number | boolean | null | undefined>;

const BASE = "/api";

export function apiUrl(path: string, query?: Query): string {
  const url = path.startsWith("/api/") || path === "/api" ? path : `${BASE}${path.startsWith("/") ? "" : "/"}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${url}?${text}` : url;
}

async function toError(response: Response): Promise<ApiError> {
  let body: ErrorEnvelope = {};
  try {
    body = (await response.json()) as ErrorEnvelope;
  } catch {
    // not JSON: fall through to the generic message
  }
  const error = body.error ?? {};
  return new ApiError(
    response.status,
    error.code ?? "error",
    error.message ?? "The server could not handle this request.",
    error.hint,
    error.details,
  );
}

const SIGN_IN_GUARD = "content0.signInStartedAt";
const SIGN_IN_GUARD_MS = 30_000;
let signingIn = false;

/**
 * A 401 that names a sign-in address (Zer0 mode, no valid session): go and sign in, then come back here. Once per
 * page, and not again within 30 s of the last try, so a sign-in that cannot hold a session never loops.
 */
function goSignIn(error: ApiError): boolean {
  if (error.status !== 401 || signingIn) return false;
  const details = error.details as { login_url?: unknown } | undefined;
  const loginUrl = typeof details?.login_url === "string" ? details.login_url : null;
  if (!loginUrl || !loginUrl.startsWith("/") || loginUrl.startsWith("//")) return false;
  try {
    const last = Number(window.sessionStorage.getItem(SIGN_IN_GUARD) ?? "0");
    if (Date.now() - last < SIGN_IN_GUARD_MS) return false;
    window.sessionStorage.setItem(SIGN_IN_GUARD, String(Date.now()));
  } catch {
    // storage unavailable: the once-per-page flag still prevents a loop within this page
  }
  signingIn = true;
  const next = `${window.location.pathname}${window.location.search}`;
  window.location.assign(`${loginUrl}${loginUrl.includes("?") ? "&" : "?"}next=${encodeURIComponent(next)}`);
  return true;
}

const RECHECK_HEADER = "X-Content0-Recheck";
let recheckDue = false;

/**
 * The server says Zer0 confirmed this session's role too long ago. The app reloads at its next navigation (the
 * page load re-checks silently with Zer0), never in the middle of what is on screen.
 */
export function sessionRecheckDue(): boolean {
  return recheckDue;
}

async function request<T>(method: string, path: string, options: { query?: Query; json?: unknown; form?: FormData } = {}): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", headers: { Accept: "application/json" } };
  if (options.form) {
    init.body = options.form; // the browser sets the multipart boundary
  } else if (options.json !== undefined) {
    init.body = JSON.stringify(options.json);
    init.headers = { ...init.headers, "Content-Type": "application/json" };
  }
  let response: Response;
  try {
    response = await fetch(apiUrl(path, options.query), init);
  } catch {
    throw new ApiError(0, "network_error", "The server could not be reached.", "Check that content0 is running, then try again.");
  }
  if (response.headers.get(RECHECK_HEADER) === "1") recheckDue = true;
  if (!response.ok) {
    const error = await toError(response);
    goSignIn(error);
    throw error;
  }
  const body = (await response.json()) as { data: T };
  return body.data;
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>("GET", path, { query }),
  post: <T>(path: string, json?: unknown) => request<T>("POST", path, { json: json ?? {} }),
  put: <T>(path: string, json?: unknown) => request<T>("PUT", path, { json: json ?? {} }),
  patch: <T>(path: string, json?: unknown) => request<T>("PATCH", path, { json: json ?? {} }),
  delete: <T>(path: string) => request<T>("DELETE", path),
  /** multipart/form-data (uploads). `method` is PUT for logos. */
  upload: <T>(path: string, form: FormData, method: "POST" | "PUT" = "POST") => request<T>(method, path, { form }),
};

/** The message and hint of any thrown value, fit to show to a person. */
export function describeError(error: unknown): { message: string; hint?: string } {
  if (error instanceof ApiError) return { message: error.message, hint: error.hint };
  return { message: "Something went wrong.", hint: "Try again." };
}

/** `file.url` with `?download=1`: the browser saves it instead of showing it. */
export function downloadUrl(fileUrl: string): string {
  return `${fileUrl}${fileUrl.includes("?") ? "&" : "?"}download=1`;
}
