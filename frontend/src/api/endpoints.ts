/**
 * Typed endpoint helpers matching all 11 live `/api/v1` FastAPI routes verbatim.
 */

import { apiFetch } from "./client";
import type { components } from "./schema";

export type HealthResponse = components["schemas"]["HealthResponse"];
export type InputType = components["schemas"]["InputType"];
export type SubmissionStatus = components["schemas"]["SubmissionStatus"];
export type JobStage = components["schemas"]["JobStage"];
export type JobStatus = components["schemas"]["JobStatus"];
export type SubmissionCreateResponse = components["schemas"]["SubmissionCreateResponse"];
export type SubmissionRead = components["schemas"]["SubmissionRead"];
export type SubmissionListResponse = components["schemas"]["SubmissionListResponse"];
export type SubmissionStatusResponse = components["schemas"]["SubmissionStatusResponse"];
export type ClaimRead = components["schemas"]["ClaimRead"];
export type EvidenceRead = components["schemas"]["EvidenceRead"];
export type ReportRead = components["schemas"]["ReportRead"];
export type ReportListResponse = components["schemas"]["ReportListResponse"];
export type ReportVersionSummary = components["schemas"]["ReportVersionSummary"];
export type SourceRead = components["schemas"]["SourceRead"];

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/health", { signal });
}

export interface CreateSubmissionInput {
  inputType: InputType;
  text?: string;
  url?: string;
  file?: File;
}

export function createSubmission(
  input: CreateSubmissionInput,
  signal?: AbortSignal,
): Promise<SubmissionCreateResponse> {
  const form = new FormData();
  form.append("input_type", input.inputType);
  if (input.inputType === "text" && input.text !== undefined) {
    form.append("text", input.text);
  } else if (input.inputType === "url" && input.url !== undefined) {
    form.append("url", input.url);
  } else if ((input.inputType === "pdf" || input.inputType === "image") && input.file) {
    form.append("file", input.file);
  }
  return apiFetch<SubmissionCreateResponse>("/submissions", {
    method: "POST",
    body: form,
    signal,
  });
}

export interface ListSubmissionsParams {
  limit?: number;
  offset?: number;
  status?: SubmissionStatus;
}

export function listSubmissions(
  params: ListSubmissionsParams = {},
  signal?: AbortSignal,
): Promise<SubmissionListResponse> {
  const qs = new URLSearchParams();
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  if (params.status) qs.set("status", params.status);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiFetch<SubmissionListResponse>(`/submissions${suffix}`, { signal });
}

export function getSubmission(
  submissionId: string,
  signal?: AbortSignal,
): Promise<SubmissionRead> {
  return apiFetch<SubmissionRead>(`/submissions/${encodeURIComponent(submissionId)}`, {
    signal,
  });
}

export function getSubmissionStatus(
  submissionId: string,
  signal?: AbortSignal,
): Promise<SubmissionStatusResponse> {
  return apiFetch<SubmissionStatusResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/status`,
    { signal },
  );
}

export function getSubmissionClaims(
  submissionId: string,
  signal?: AbortSignal,
): Promise<ClaimRead[]> {
  return apiFetch<ClaimRead[]>(
    `/submissions/${encodeURIComponent(submissionId)}/claims`,
    { signal },
  );
}

export function getSubmissionReport(
  submissionId: string,
  signal?: AbortSignal,
): Promise<ReportRead> {
  return apiFetch<ReportRead>(
    `/submissions/${encodeURIComponent(submissionId)}/report`,
    { signal },
  );
}

export function listSubmissionReports(
  submissionId: string,
  signal?: AbortSignal,
): Promise<ReportListResponse> {
  return apiFetch<ReportListResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/reports`,
    { signal },
  );
}

export function reverifySubmission(
  submissionId: string,
  signal?: AbortSignal,
): Promise<SubmissionCreateResponse> {
  return apiFetch<SubmissionCreateResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/reverify`,
    { method: "POST", signal },
  );
}

export function getReport(
  reportId: string,
  signal?: AbortSignal,
): Promise<ReportRead> {
  return apiFetch<ReportRead>(`/reports/${encodeURIComponent(reportId)}`, {
    signal,
  });
}

export function getSource(
  sourceId: string,
  signal?: AbortSignal,
): Promise<SourceRead> {
  return apiFetch<SourceRead>(`/sources/${encodeURIComponent(sourceId)}`, {
    signal,
  });
}
