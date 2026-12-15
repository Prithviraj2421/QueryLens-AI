export type ApiErrorKind = "network" | "rate_limited" | "http" | "invalid_response";

/** Typed transport-level error. Application outcomes (refused, timeout...) are NOT errors: they arrive as 200 AskResponse. */
export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | null;
  readonly retryAfterS: number | null;

  constructor(kind: ApiErrorKind, message: string, status: number | null = null, retryAfterS: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
    this.retryAfterS = retryAfterS;
  }
}

export function toApiError(e: unknown): ApiError {
  if (e instanceof ApiError) return e;
  return new ApiError("network", e instanceof Error ? e.message : "Unexpected error");
}
