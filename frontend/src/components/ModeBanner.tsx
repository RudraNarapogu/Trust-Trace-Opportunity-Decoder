import type { DiscoveryStatusPayload, VerificationMode } from "../api/reportTypes";
import { MODE_LABELS } from "../utils/format";

interface ModeBannerProps {
  mode: VerificationMode;
  notice: string | null;
  isSimulated: boolean;
  discovery: DiscoveryStatusPayload | null;
}

const BANNER_STYLES: Record<VerificationMode, string> = {
  live: "border-emerald-200 bg-emerald-50/70 text-emerald-900",
  partial: "border-amber-300 bg-amber-50 text-amber-950",
  unavailable: "border-sky-200 bg-sky-50 text-sky-950",
  fixture: "border-dashed border-purple-400 bg-purple-50 text-purple-950",
  offline_simulation: "border-dashed border-orange-400 bg-orange-50 text-orange-950",
};

export function ModeBanner({
  mode,
  notice,
  isSimulated,
  discovery,
}: ModeBannerProps) {
  const style = BANNER_STYLES[mode] ?? BANNER_STYLES.unavailable;
  const label = MODE_LABELS[mode] ?? mode;

  return (
    <section
      aria-label="Verification mode and discovery status"
      className={`rounded-lg border p-4 text-sm ${style}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center rounded-full border border-current/25 bg-white/70 px-2.5 py-0.5 text-xs font-semibold">
          {label}
        </span>
        {isSimulated && (
          <span className="text-xs font-semibold uppercase tracking-wide">
            Not Live Real-World Evidence
          </span>
        )}
        {discovery && (
          <span className="ml-auto text-xs opacity-80">
            Provider: <span className="font-mono">{discovery.provider}</span>
          </span>
        )}
      </div>

      {mode === "partial" ? (
        <p className="mt-2 leading-relaxed">
          Some live searches or source pages could not be retrieved (for example, blocked or
          unavailable pages). Expand the discovery summary below to inspect what succeeded and
          what could not be fetched before drawing conclusions.
        </p>
      ) : (
        notice && <p className="mt-2 leading-relaxed">{notice}</p>
      )}
      {!notice && mode === "live" && (
        <p className="mt-1.5 text-xs opacity-90">
          Sources were queried and retrieved through TrustTrace&apos;s safe-fetching layer.
        </p>
      )}

      {discovery && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer select-none font-medium">
            Discovery summary ({discovery.queries_succeeded}/{discovery.queries_executed.length}{" "}
            queries succeeded · {discovery.total_candidates_unique} unique sources ·{" "}
            {discovery.official_sources_count} official ·{" "}
            {discovery.independent_sources_count} independent)
          </summary>
          <div className="mt-2 space-y-2 rounded border border-current/15 bg-white/70 p-3 text-slate-800">
            <div className="grid gap-1 sm:grid-cols-3">
              <div>Raw results: {discovery.total_candidates_raw}</div>
              <div>Pages fetched: {discovery.successful_fetches_count}/{discovery.total_pages_fetched}</div>
              <div>Syndicated duplicates: {discovery.syndicated_duplicates_count}</div>
            </div>
            {discovery.queries_executed.length > 0 && (
              <div>
                <div className="font-medium text-slate-700">Queries executed:</div>
                <ul className="mt-1 list-inside list-disc space-y-0.5 font-mono text-[11px] text-slate-600">
                  {discovery.queries_executed.map((q, i) => (
                    <li key={i} className="break-words">
                      {q}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {discovery.errors.length > 0 && (
              <div className="text-red-800">
                <div className="font-medium">Provider errors ({discovery.errors.length}):</div>
                <ul className="mt-1 list-inside list-disc space-y-0.5 font-mono text-[11px]">
                  {discovery.errors.map((err, i) => (
                    <li key={i} className="break-words">
                      {String(err.code ?? "error")}: {String(err.message ?? JSON.stringify(err))}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {discovery.fetch_failures.length > 0 && (
              <div className="text-amber-900">
                <div className="font-medium">
                  Fetch failures ({discovery.fetch_failures.length}):
                </div>
                <ul className="mt-1 list-inside list-disc space-y-0.5 font-mono text-[11px]">
                  {discovery.fetch_failures.map((fail, i) => (
                    <li key={i} className="break-words">
                      {fail.url ?? "unknown"} — {fail.error ?? fail.reason ?? "failed"}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </details>
      )}
    </section>
  );
}
