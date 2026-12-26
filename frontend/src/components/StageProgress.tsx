import type { PollingState } from "../hooks/useSubmissionPolling";
import type { JobStage } from "../api/endpoints";
import { formatUtcTimestamp } from "../utils/format";

/**
 * Displays ONLY the actual stages emitted by `backend/app/workers/runner.py`:
 * `extraction` -> `verification` -> `reporting`.
 * Never invents intermediate progress bars or completion ETAs.
 */
const EMITTED_STAGES: ReadonlyArray<{ key: JobStage; label: string; description: string }> = [
  {
    key: "extraction",
    label: "Content Extraction",
    description: "Validates input and extracts readable text from text, URL, PDF, or image.",
  },
  {
    key: "verification",
    label: "Claim & Evidence Verification",
    description: "Extracts claims, discovers independent sources, checks domains, and evaluates risk.",
  },
  {
    key: "reporting",
    label: "Report Generation",
    description: "Persists the versioned verification report and source citations.",
  },
];

function stageIndex(stage: JobStage | null | undefined): number {
  if (!stage) return -1;
  if (stage === "ingestion" || stage === "extraction" || stage === "normalization") return 0;
  if (stage === "reporting") return 2;
  return 1;
}

export function StageProgress({ polling }: { polling: PollingState }) {
  const status = polling.data?.status ?? "queued";
  const currentStage = polling.data?.current_stage ?? null;
  const activeIdx = stageIndex(currentStage);
  const failed = status === "failed";
  const completed = status === "completed" || status === "partial";

  return (
    <section
      aria-live="polite"
      className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            {failed
              ? "Verification Failed"
              : completed
                ? status === "partial"
                  ? "Verification Partially Completed"
                  : "Verification Completed"
                : status === "queued"
                  ? "Queued for Processing"
                  : "Verification In Progress"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Status: <span className="font-mono font-medium text-slate-700">{status}</span>
            {currentStage && (
              <>
                {" · "}Stage:{" "}
                <span className="font-mono font-medium text-slate-700">{currentStage}</span>
              </>
            )}
          </p>
        </div>

        <div className="text-right text-xs text-slate-500">
          {polling.lastUpdated && (
            <div>Last updated: {formatUtcTimestamp(polling.lastUpdated.toISOString())}</div>
          )}
          {polling.isPolling && (
            <div className="mt-0.5 inline-flex items-center gap-1.5 text-sky-700">
              <span className="h-2 w-2 animate-pulse rounded-full bg-sky-600" aria-hidden="true" />
              Checking status (no time estimate)
            </div>
          )}
        </div>
      </div>

      <ol className="mt-5 grid gap-3 sm:grid-cols-3">
        {EMITTED_STAGES.map((stage, idx) => {
          const isDone = completed || (!failed && activeIdx > idx);
          const isActive = !completed && !failed && activeIdx === idx;
          const isFailedHere = failed && (activeIdx === idx || (activeIdx === -1 && idx === 0));

          const cardStyle = isFailedHere
            ? "border-red-300 bg-red-50"
            : isDone
              ? "border-emerald-200 bg-emerald-50/70"
              : isActive
                ? "border-sky-300 bg-sky-50"
                : "border-slate-200 bg-slate-50";

          const marker = isFailedHere
            ? "!"
            : isDone
              ? "✓"
              : isActive
                ? "…"
                : String(idx + 1);

          const markerStyle = isFailedHere
            ? "bg-red-600 text-white"
            : isDone
              ? "bg-emerald-600 text-white"
              : isActive
                ? "bg-sky-600 text-white"
                : "bg-slate-200 text-slate-600";

          return (
            <li key={stage.key} className={`rounded-md border p-3 ${cardStyle}`}>
              <div className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${markerStyle}`}
                >
                  {marker}
                </span>
                <span className="text-sm font-medium text-slate-900">{stage.label}</span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                {stage.description}
              </p>
            </li>
          );
        })}
      </ol>

      {polling.error && !polling.isNotFound && (
        <div
          role="status"
          className="mt-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          Temporary connection issue ({polling.error.message}). Showing the last received state
          {polling.isPolling
            ? ` — retrying with backoff (attempt ${polling.consecutiveErrors}).`
            : "."}
        </div>
      )}

      {failed && polling.data?.error_message && (
        <div
          role="alert"
          className="mt-4 rounded-md border border-red-300 bg-red-50 px-3 py-2.5 text-sm text-red-900"
        >
          <strong className="font-semibold">Backend error:</strong>{" "}
          <span className="whitespace-pre-wrap break-words font-mono text-xs">
            {polling.data.error_message}
          </span>
        </div>
      )}
    </section>
  );
}
