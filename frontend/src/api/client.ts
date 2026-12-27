/**
 * Standardized API client handling TrustTrace's runtime ErrorResponse envelope
 * (`app/core/exceptions.py`), undeclared HTTP statuses (400/404/409/413/415/429/5xx),
 * X-Request-ID tracing, and AbortSignal cancellation.
 */

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
    request_id?: string | null;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string | null;
  readonly isRetryable: boolean;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    requestId?: string | null;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? {};
    this.requestId = params.requestId ?? null;
    this.isRetryable =
      params.status === 0 || params.status === 429 || params.status >= 500;
  }
}

const configuredOrigin = (
  import.meta.env.VITE_API_BASE_URL as string | undefined
)
  ?.trim()
  .replace(/\/+$/, "");

export const API_BASE = configuredOrigin
  ? `${configuredOrigin}/api/v1`
  : "/api/v1";

function parseErrorPayload(
  status: number,
  body: unknown,
  headerRequestId: string | null,
): ApiError {
  if (typeof body === "object" && body !== null && "error" in body) {
    const err = (body as ApiErrorEnvelope).error;
    if (err && typeof err.message === "string" && typeof err.code === "string") {
      return new ApiError({
        status,
        code: err.code,
        message: err.message,
        details: err.details,
        requestId: err.request_id ?? headerRequestId,
      });
    }
  }
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    return new ApiError({
      status,
      code: "VALIDATION_ERROR",
      message:
        typeof detail === "string" ? detail : "Request validation failed.",
      details: { detail },
      requestId: headerRequestId,
    });
  }
  return new ApiError({
    status,
    code: status >= 500 ? "SERVER_ERROR" : `HTTP_${status}`,
    message: `Request failed with HTTP ${status}.`,
    requestId: headerRequestId,
  });
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError({
      status: 0,
      code: "NETWORK_ERROR",
      message: "Unable to reach the TrustTrace API. Check that the backend is running.",
    });
  }

  const headerRequestId = response.headers.get("X-Request-ID");
  let payload: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    throw parseErrorPayload(response.status, payload, headerRequestId);
  }
  return payload as T;
}
