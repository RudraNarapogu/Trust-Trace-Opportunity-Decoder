import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import {
  getSubmissionStatus,
  type SubmissionStatus,
  type SubmissionStatusResponse,
} from "../api/endpoints";

const BASE_INTERVAL_MS = 1500;
const MAX_BACKOFF_MS = 15000;
const TERMINAL_STATUSES = new Set<SubmissionStatus>([
  "completed",
  "partial",
  "failed",
]);

export interface PollingState {
  data: SubmissionStatusResponse | null;
  error: ApiError | null;
  isPolling: boolean;
  lastUpdated: Date | null;
  consecutiveErrors: number;
  isNotFound: boolean;
}

/**
 * Resilient submission status poller:
 * - Starts at 1.5s interval
 * - Stops immediately on `completed`, `partial`, or `failed`
 * - Uses exponential backoff (capped at 15s) on network errors, 429, or 5xx
 * - Aborts in-flight requests cleanly on unmount or submissionId change
 * - Retains last successful snapshot when transient connectivity drops
 */
export function useSubmissionPolling(
  submissionId: string | undefined,
  enabled = true,
  refreshKey = 0,
): PollingState {
  const [state, setState] = useState<PollingState>({
    data: null,
    error: null,
    isPolling: Boolean(submissionId && enabled),
    lastUpdated: null,
    consecutiveErrors: 0,
    isNotFound: false,
  });
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!submissionId || !enabled) {
      setState((prev) => ({ ...prev, isPolling: false }));
      return;
    }

    let cancelled = false;
    let errors = 0;
    const controller = new AbortController();

    const clearTimer = () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };

    const schedule = (delayMs: number) => {
      clearTimer();
      if (!cancelled) {
        timerRef.current = window.setTimeout(() => {
          void tick();
        }, delayMs);
      }
    };

    const tick = async () => {
      try {
        const res = await getSubmissionStatus(submissionId, controller.signal);
        if (cancelled) return;
        errors = 0;
        const done = TERMINAL_STATUSES.has(res.status);
        setState({
          data: res,
          error: null,
          isPolling: !done,
          lastUpdated: new Date(),
          consecutiveErrors: 0,
          isNotFound: false,
        });
        if (!done) {
          schedule(BASE_INTERVAL_MS);
        }
      } catch (err) {
        if (cancelled || (err instanceof DOMException && err.name === "AbortError")) {
          return;
        }
        const apiErr =
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "UNKNOWN_ERROR",
                message: "Unexpected polling error.",
              });

        if (apiErr.status === 404) {
          setState((prev) => ({
            ...prev,
            error: apiErr,
            isPolling: false,
            isNotFound: true,
          }));
          return;
        }

        errors += 1;
        setState((prev) => ({
          ...prev,
          error: apiErr,
          isPolling: apiErr.isRetryable,
          consecutiveErrors: errors,
        }));

        if (apiErr.isRetryable) {
          const delay = Math.min(BASE_INTERVAL_MS * 2 ** errors, MAX_BACKOFF_MS);
          schedule(delay);
        }
      }
    };

    setState((prev) => ({ ...prev, isPolling: true, error: null }));
    void tick();

    return () => {
      cancelled = true;
      clearTimer();
      controller.abort();
    };
  }, [submissionId, enabled, refreshKey]);

  return state;
}
