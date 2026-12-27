import type {
  StudentExplanation,
  StudentStatusTone,
} from "../explanation/studentExplanation";

interface StudentReportSummaryProps {
  explanation: StudentExplanation;
  viewMode: "student" | "technical";
  onViewModeChange: (mode: "student" | "technical") => void;
  reportVersion: number;
  engineVersion: string;
  extractionMethod?: string | null;
}

const TONE_BADGE_CLASSES: Record<StudentStatusTone, string> = {
  positive: "border-emerald-200 bg-emerald-50 text-emerald-800",
  caution: "border-amber-200 bg-amber-50 text-amber-800",
  warning: "border-rose-200 bg-rose-50 text-rose-800",
  neutral: "border-slate-200 bg-slate-100 text-slate-700",
  expired: "border-orange-200 bg-orange-50 text-orange-800",
};

export function StudentReportSummary({
  explanation,
  viewMode,
  onViewModeChange,
  reportVersion,
  engineVersion,
  extractionMethod,
}: StudentReportSummaryProps) {
  return (
    <section
      aria-label="TrustTrace Report Summary"
      className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-xs sm:p-6"
    >
      {/* Top row: Label, calm status pill, and Student / Technical toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            TrustTrace Report
          </span>
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${TONE_BADGE_CLASSES[explanation.statusTone]}`}
          >
            {explanation.statusLabel}
          </span>
        </div>

        <div
          role="group"
          aria-label="Report view mode"
          className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-medium"
        >
          <button
            type="button"
            onClick={() => onViewModeChange("student")}
            aria-pressed={viewMode === "student"}
            className={`rounded-md px-3 py-1 transition ${
              viewMode === "student"
                ? "bg-white text-slate-900 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Student View
          </button>
          <button
            type="button"
            onClick={() => onViewModeChange("technical")}
            aria-pressed={viewMode === "technical"}
            className={`rounded-md px-3 py-1 transition ${
              viewMode === "technical"
                ? "bg-white text-slate-900 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Technical View
          </button>
        </div>
      </div>

      {/* Headline & plain summary */}
      <h2 className="mt-3 text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
        {explanation.headline}
      </h2>
      <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
        {explanation.summary}
      </p>

      {explanation.modeNotice && viewMode === "student" && (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
          <strong className="font-semibold">Check limitation: </strong>
          {explanation.modeNotice}
        </div>
      )}

      {viewMode === "student" && (
        <>
          {/* 4-box plain-language breakdown */}
          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
            {/* 1. What looks genuine? */}
            <div className="min-w-0 rounded-lg border border-emerald-200/80 bg-emerald-50/40 p-3.5">
              <h3 className="text-sm font-semibold text-emerald-950">
                What looks genuine?
              </h3>
              {explanation.whatLooksGenuine.length > 0 ? (
                <ul className="mt-2 list-disc space-y-1.5 pl-4 text-sm text-slate-700">
                  {explanation.whatLooksGenuine.map((item, idx) => (
                    <li key={idx} className="break-words">
                      {item}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-sm text-slate-600">
                  No key details could be independently confirmed yet.
                </p>
              )}
            </div>

            {/* 2. What needs attention? */}
            <div className="min-w-0 rounded-lg border border-amber-200/80 bg-amber-50/40 p-3.5">
              <h3 className="text-sm font-semibold text-amber-950">
                What needs attention?
              </h3>
              <ul className="mt-2 list-disc space-y-1.5 pl-4 text-sm text-slate-700">
                {explanation.whatNeedsAttention.map((item, idx) => (
                  <li key={idx} className="break-words">
                    {item}
                  </li>
                ))}
              </ul>
            </div>

            {/* 3. What we couldn't confirm */}
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50/70 p-3.5">
              <h3 className="text-sm font-semibold text-slate-900">
                What we couldn&apos;t confirm
              </h3>
              {explanation.whatWeCouldNotConfirm.length > 0 ? (
                <ul className="mt-2 list-disc space-y-1.5 pl-4 text-sm text-slate-700">
                  {explanation.whatWeCouldNotConfirm.map((item, idx) => (
                    <li key={idx} className="break-words">
                      {item}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-sm text-slate-600">
                  All extracted key details had supporting or conflicting public evidence.
                </p>
              )}
            </div>

            {/* 4. What should you do? */}
            <div className="min-w-0 rounded-lg border border-sky-200/80 bg-sky-50/50 p-3.5">
              <h3 className="text-sm font-semibold text-sky-950">
                What should you do?
              </h3>
              <ul className="mt-2 list-disc space-y-1.5 pl-4 text-sm text-slate-700">
                {explanation.whatYouShouldDo.map((item, idx) => (
                  <li key={idx} className="break-words">
                    {item}
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {/* Plain-English "How much we checked" strip */}
          <div className="mt-4 flex flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <span className="font-semibold text-slate-900">
                What we checked:{" "}
              </span>
              <span>{explanation.checkedCountText}</span>
            </div>
            <div>
              <span className="font-semibold text-slate-900">
                Source backing:{" "}
              </span>
              <span>
                {explanation.sourceStrengthLabel} — {explanation.sourceStrengthNote}
              </span>
            </div>
          </div>

          {/* Explore how this report works */}
          <details className="mt-3 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-700">
            <summary className="cursor-pointer font-semibold text-slate-800 select-none">
              Explore how this report works
            </summary>
            <div className="mt-2.5 space-y-2.5 border-t border-slate-100 pt-2.5">
              {explanation.howItWorksSteps.map((step) => (
                <div key={step.title}>
                  <p className="font-semibold text-slate-900">{step.title}</p>
                  <p className="mt-0.5 leading-relaxed text-slate-600">
                    {step.detail}
                  </p>
                </div>
              ))}
              <p className="text-[11px] text-slate-500">
                Report v{reportVersion} · Engine {engineVersion}
                {extractionMethod ? ` · ${extractionMethod}` : ""} · Switch to{" "}
                <button
                  type="button"
                  onClick={() => onViewModeChange("technical")}
                  className="font-medium text-sky-700 underline hover:text-sky-900"
                >
                  Technical View
                </button>{" "}
                for raw scores, domain checks, and SHA-256 hashes.
              </p>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
