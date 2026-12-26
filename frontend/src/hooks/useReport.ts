import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import {
  getReport,
  getSubmissionReport,
  type ReportRead,
} from "../api/endpoints";
import { isValidReportData, type ReportDataPayload } from "../api/reportTypes";

export type ReportAvailability =
  | "idle"
  | "loading"
  | "completed"
  | "partial"
  | "temporarily_unavailable"
  | "not_found"
  | "invalid_payload";

export interface ReportHookState {
  availability: ReportAvailability;
  report: ReportRead | null;
  data: ReportDataPayload | null;
  error: ApiError | null;
}

/**
 * Loads a submission's latest report (or a specific immutable report ID) and
 * distinguishes explicit availability/integrity states so malformed or missing
 * reports are never rendered as successful verifications.
 */
export function useReport(
  params: { submissionId?: string; reportId?: string },
  enabled = true,
  refreshKey = 0,
): ReportHookState {
  const { submissionId, reportId } = params;
  const [state, setState] = useState<ReportHookState>({
    availability: "idle",
    report: null,
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!enabled || (!submissionId && !reportId)) {
      return;
    }
    let cancelled = false;
    const controller = new AbortController();

    setState((prev) => ({ ...prev, availability: "loading", error: null }));

    const run = async () => {
      try {
        const rep = reportId
          ? await getReport(reportId, controller.signal)
          : await getSubmissionReport(submissionId as string, controller.signal);
        if (cancelled) return;

        if (!isValidReportData(rep.report_data)) {
          setState({
            availability: "invalid_payload",
            report: rep,
            data: null,
            error: new ApiError({
              status: 200,
              code: "INVALID_REPORT_PAYLOAD",
              message: "Report payload is missing required verification fields.",
            }),
          });
          return;
        }

        const availability: ReportAvailability =
          rep.report_data.verification_mode === "partial" ? "partial" : "completed";
        setState({
          availability,
          report: rep,
          data: rep.report_data,
          error: null,
        });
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
                message: "Unable to load verification report.",
              });
        setState({
          availability:
            apiErr.status === 404 ? "not_found" : "temporarily_unavailable",
          report: null,
          data: null,
          error: apiErr,
        });
      }
    };

    void run();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [submissionId, reportId, enabled, refreshKey]);

  return state;
}
