import type { CompletenessBreakdown } from "../api/reportTypes";
import { formatClaimType } from "../utils/format";

interface ScoreTripleProps {
  riskScore: number;
  evidenceConfidence: number;
  verificationCompleteness: number;
  completenessBreakdown: CompletenessBreakdown | undefined;
}

/**
 * Keeps the three core metrics strictly separate with equal visual weight.
 * Never presents evidence_confidence as a calibrated probability or risk_score=0 as safe.
 */
export function ScoreTriple({
  riskScore,
  evidenceConfidence,
  verificationCompleteness,
  completenessBreakdown,
}: ScoreTripleProps) {
  const confidencePct = Math.round(evidenceConfidence * 100);
  const completenessPct = Math.round(verificationCompleteness * 100);
  const resolved = completenessBreakdown?.resolved_material_claims;
  const total = completenessBreakdown?.total_material_claims;
  const unresolved = completenessBreakdown?.unresolved_material_claims ?? [];

  return (
    <section aria-label="Verification metrics" className="grid gap-4 md:grid-cols-3">
      <div className="flex flex-col rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Risk Score
        </div>
        <div className="mt-2 flex items-baseline gap-1.5">
          <span className="text-3xl font-bold tabular-nums text-slate-900">
            {riskScore}
          </span>
          <span className="text-sm text-slate-500">/ 100</span>
        </div>
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
          <div
            className={`h-full rounded-full ${
              riskScore >= 60
                ? "bg-red-600"
                : riskScore >= 25
                  ? "bg-amber-500"
                  : "bg-slate-400"
            }`}
            style={{ width: `${Math.min(100, Math.max(0, riskScore))}%` }}
          />
        </div>
        <dl className="mt-3 space-y-1.5 text-xs text-slate-600">
          <div>
            <dt className="font-semibold text-slate-700">Means:</dt>
            <dd>Severity and count of recognized risk indicators.</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-700">Does not mean:</dt>
            <dd>
              Probability of fraud.{" "}
              {riskScore === 0
                ? "Zero means no recognized indicators — not guaranteed safe."
                : "Always review the specific risk breakdown below."}
            </dd>
          </div>
        </dl>
      </div>

      <div className="flex flex-col rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Evidence Confidence
        </div>
        <div className="mt-2 flex items-baseline gap-1.5">
          <span className="text-3xl font-bold tabular-nums text-slate-900">
            {confidencePct}%
          </span>
          <span className="text-xs font-mono text-slate-400">
            ({evidenceConfidence.toFixed(2)})
          </span>
        </div>
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-full rounded-full bg-sky-600"
            style={{ width: `${Math.min(100, Math.max(0, confidencePct))}%` }}
          />
        </div>
        <dl className="mt-3 space-y-1.5 text-xs text-slate-600">
          <div>
            <dt className="font-semibold text-slate-700">Means:</dt>
            <dd>Strength, authority, and coverage of retrieved evidence.</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-700">Does not mean:</dt>
            <dd>
              A statistically calibrated probability that the opportunity is genuine.
            </dd>
          </div>
        </dl>
      </div>

      <div className="flex flex-col rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Verification Completeness
        </div>
        <div className="mt-2 flex items-baseline gap-1.5">
          <span className="text-3xl font-bold tabular-nums text-slate-900">
            {completenessPct}%
          </span>
          {typeof resolved === "number" && typeof total === "number" && (
            <span className="text-xs text-slate-500">
              ({resolved}/{total} material claims)
            </span>
          )}
        </div>
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
          <div
            className="h-full rounded-full bg-emerald-600"
            style={{ width: `${Math.min(100, Math.max(0, completenessPct))}%` }}
          />
        </div>
        <dl className="mt-3 space-y-1.5 text-xs text-slate-600">
          <div>
            <dt className="font-semibold text-slate-700">Means:</dt>
            <dd>Proportion of material claims resolved (verified or contradicted).</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-700">Does not mean:</dt>
            <dd>Proportion of the announcement proven genuine.</dd>
          </div>
        </dl>
        {unresolved.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1">
            {unresolved.map((u) => (
              <span
                key={u}
                className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600"
              >
                Unresolved: {formatClaimType(u)}
              </span>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
