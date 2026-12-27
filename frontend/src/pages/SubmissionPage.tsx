import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { getSubmission, type SubmissionRead } from "../api/endpoints";
import { TemporalBadge, VerdictBadge } from "../components/Badges";
import { ClaimAccordion } from "../components/ClaimAccordion";
import { DomainPanel } from "../components/DomainPanel";
import { ErrorState } from "../components/ErrorState";
import { EvidenceTimeline } from "../components/EvidenceTimeline";
import { ModeBanner } from "../components/ModeBanner";
import { RiskBreakdownTable } from "../components/RiskBreakdownTable";
import { ScoreTriple } from "../components/ScoreTriple";
import { StageProgress } from "../components/StageProgress";
import { StudentReportSummary } from "../components/StudentReportSummary";
import { buildStudentExplanation } from "../explanation/studentExplanation";
import { useReport } from "../hooks/useReport";
import { useSubmissionPolling } from "../hooks/useSubmissionPolling";
import { formatUtcTimestamp, VERDICT_META } from "../utils/format";

export function SubmissionPage() {
  const { submissionId } = useParams<{ submissionId: string }>();
  const [refreshKey, setRefreshKey] = useState(0);
  const [viewMode, setViewMode] = useState<"student" | "technical">("student");
  const [submission, setSubmission] = useState<SubmissionRead | null>(null);
  const [metaError, setMetaError] = useState<ApiError | null>(null);

  const polling = useSubmissionPolling(submissionId, Boolean(submissionId), refreshKey);
  const status = polling.data?.status;
  const shouldLoadReport = status === "completed" || status === "partial";
  const reportState = useReport({ submissionId }, shouldLoadReport, refreshKey);

  useEffect(() => {
    if (!submissionId) return;
    let cancelled = false;
    const controller = new AbortController();
    setMetaError(null);

    getSubmission(submissionId, controller.signal)
      .then((res) => {
        if (!cancelled) setSubmission(res);
      })
      .catch((err: unknown) => {
        if (cancelled || (err instanceof DOMException && err.name === "AbortError")) return;
        if (err instanceof ApiError) setMetaError(err);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [submissionId, refreshKey]);

  const retry = () => setRefreshKey((k) => k + 1);

  if (!submissionId) {
    return (
      <ErrorState
        title="Missing submission ID"
        message="Return to the submission form to start a new verification."
      />
    );
  }

  if (polling.isNotFound || metaError?.status === 404) {
    return (
      <div className="space-y-4">
        <ErrorState
          title="Submission not found"
          message={`No investigation was found for ID "${submissionId}". It may have been removed or the URL may be incorrect.`}
          code={polling.error?.code ?? metaError?.code}
          requestId={polling.error?.requestId ?? metaError?.requestId}
        />
        <Link
          to="/"
          className="inline-block rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
        >
          Start New Investigation
        </Link>
      </div>
    );
  }

  const reportData = reportState.data;
  const verdictMeta = reportData ? VERDICT_META[reportData.verdict] : null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Link to="/" className="text-xs font-medium text-sky-700 hover:underline">
            ← New Investigation
          </Link>
          <h1 className="mt-1 text-xl font-bold tracking-tight text-slate-900">
            Investigation Report
          </h1>
          <p className="mt-0.5 font-mono text-xs text-slate-500">
            Submission ID: {submissionId}
            {submission && (
              <>
                {" · "}Input: <span className="uppercase">{submission.input_type}</span>
                {" · "}Submitted: {formatUtcTimestamp(submission.created_at)}
              </>
            )}
          </p>
        </div>
      </div>

      {!shouldLoadReport && <StageProgress polling={polling} />}

      {status === "failed" && (
        <div className="space-y-3">
          <ErrorState
            title="Verification could not be completed"
            message="No verification report was generated because extraction or processing failed. TrustTrace never substitutes a fabricated result."
            tone="error"
          />
          <Link
            to="/"
            className="inline-block rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
          >
            Submit a corrected opportunity
          </Link>
        </div>
      )}

      {shouldLoadReport && reportState.availability === "loading" && (
        <div
          role="status"
          className="rounded-lg border border-slate-200 bg-white p-6 text-center text-sm text-slate-600"
        >
          Loading verification report…
        </div>
      )}

      {shouldLoadReport && reportState.availability === "not_found" && (
        <ErrorState
          title="Report not available yet"
          message="This submission completed processing, but no stored report was found."
          code={reportState.error?.code}
          requestId={reportState.error?.requestId}
          onRetry={retry}
        />
      )}

      {shouldLoadReport && reportState.availability === "temporarily_unavailable" && (
        <ErrorState
          title="Report temporarily unavailable"
          message={
            reportState.error?.message ??
            "Could not load the verification report due to a temporary server or network error."
          }
          code={reportState.error?.code}
          requestId={reportState.error?.requestId}
          onRetry={retry}
          tone="warning"
        />
      )}

      {shouldLoadReport && reportState.availability === "invalid_payload" && (
        <ErrorState
          title="Report integrity check failed"
          message={
            reportState.error?.message ??
            "The returned report payload is incomplete or malformed and will not be displayed."
          }
          code={reportState.error?.code}
          onRetry={retry}
        />
      )}

      {reportData && reportState.report && (
        <>
          <StudentReportSummary
            explanation={buildStudentExplanation(reportData)}
            viewMode={viewMode}
            onViewModeChange={setViewMode}
            reportVersion={reportState.report.version}
            engineVersion={reportData.engine_version}
            extractionMethod={reportData.extraction_method}
          />

          {viewMode === "student" ? (
            <ClaimAccordion claims={reportData.claims} technicalMode={false} />
          ) : (
            <>
              <ModeBanner
                mode={reportData.verification_mode}
                notice={reportData.simulation_notice}
                isSimulated={reportData.is_simulated}
                discovery={reportData.discovery}
              />

              <section className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs">
                <div className="flex flex-wrap items-center gap-2.5">
                  <VerdictBadge verdict={reportData.verdict} />
                  <TemporalBadge status={reportData.temporal_status} />
                  <span className="ml-auto font-mono text-xs text-slate-500">
                    Report v{reportState.report.version} · Engine {reportData.engine_version}
                    {reportData.extraction_method && ` · ${reportData.extraction_method}`}
                  </span>
                </div>
                {verdictMeta && (
                  <p className="mt-2.5 text-sm text-slate-700">{verdictMeta.summary}</p>
                )}
                <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-800">
                  <strong className="font-semibold">Recommendation:</strong>{" "}
                  {reportData.recommendation}
                </div>
                <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-slate-600">
                  <span>
                    Official confirmations:{" "}
                    <strong className="text-slate-900">
                      {reportData.verification_summary.official_confirmations.length}
                    </strong>
                  </span>
                  <span>
                    Claims corroborated solely by independent sources:{" "}
                    <strong className="text-slate-900">
                      {reportData.verification_summary.independent_corroborations.length}
                    </strong>
                  </span>
                  <span>
                    Contradictions:{" "}
                    <strong className="text-slate-900">
                      {reportData.verification_summary.contradictions.length}
                    </strong>
                  </span>
                  <span>
                    Unverified claims:{" "}
                    <strong className="text-slate-900">
                      {reportData.verification_summary.insufficient_evidence_claims.length}
                    </strong>
                  </span>
                  <span>
                    Independent groups:{" "}
                    <strong className="text-slate-900">
                      {reportData.verification_summary.independent_group_count}
                    </strong>
                  </span>
                  {reportData.verification_summary.syndicated_duplicate_count > 0 && (
                    <span>
                      Syndicated duplicates:{" "}
                      <strong className="text-slate-900">
                        {reportData.verification_summary.syndicated_duplicate_count}
                      </strong>
                    </span>
                  )}
                  {reportData.verification_summary.stale_evidence_count > 0 && (
                    <span className="text-amber-800">
                      Stale citations:{" "}
                      <strong>{reportData.verification_summary.stale_evidence_count}</strong>
                    </span>
                  )}
                </div>
              </section>

              <ScoreTriple
                riskScore={reportData.risk_score}
                evidenceConfidence={reportData.evidence_confidence}
                verificationCompleteness={reportData.verification_completeness}
                completenessBreakdown={reportData.completeness_breakdown}
              />

              <ClaimAccordion claims={reportData.claims} technicalMode={true} />

              <div className="grid gap-4 lg:grid-cols-2">
                <DomainPanel domain={reportData.domain_observation} />
                <RiskBreakdownTable items={reportData.score_breakdown} />
              </div>

              <EvidenceTimeline data={reportData} />

              {submission?.original_text && (
                <details className="rounded-lg border border-slate-200 bg-white p-4 text-xs shadow-xs">
                  <summary className="cursor-pointer select-none font-semibold text-slate-800">
                    Original Submitted Text (rendered safely as plain text)
                  </summary>
                  <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] text-slate-700">
                    {submission.original_text}
                  </pre>
                </details>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
