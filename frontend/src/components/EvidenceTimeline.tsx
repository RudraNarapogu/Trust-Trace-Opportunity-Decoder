import type { ReportDataPayload } from "../api/reportTypes";
import { formatUtcTimestamp } from "../utils/format";

interface TimelineEvent {
  id: string;
  label: string;
  timestamp: string | null;
  detail: string;
  tone: "neutral" | "official" | "independent" | "report";
}

/**
 * Builds an honest evidence timeline using ONLY timestamps actually present
 * in the report payload. Missing publication dates are shown explicitly as unknown.
 */
export function EvidenceTimeline({ data }: { data: ReportDataPayload }) {
  const allCitations = data.claims.flatMap((c) => c.evidence);
  const publishedDates = allCitations
    .map((c) => c.published_at)
    .filter((d): d is string => Boolean(d))
    .sort();
  const earliestPublished = publishedDates[0] ?? null;

  const officialRetrieved = allCitations
    .filter((c) => c.authority_level === "tier_1_official")
    .map((c) => c.retrieved_at)
    .sort()[0] ?? null;

  const independentSources = allCitations.filter(
    (c) =>
      c.authority_level !== "tier_1_official" &&
      !c.is_syndicated_duplicate &&
      c.relation === "supporting",
  );
  const firstIndependentRetrieved =
    independentSources.map((c) => c.retrieved_at).sort()[0] ?? null;

  const events: TimelineEvent[] = [
    {
      id: "published",
      label: "Source Published",
      timestamp: earliestPublished,
      detail: earliestPublished
        ? "Earliest known publication timestamp among retrieved sources."
        : "Publication date unknown — not treated as proof of freshness.",
      tone: "neutral",
    },
  ];

  if (officialRetrieved) {
    events.push({
      id: "official",
      label: "Official Source Retrieved",
      timestamp: officialRetrieved,
      detail: "Tier-1 official source retrieved and recorded.",
      tone: "official",
    });
  }

  if (firstIndependentRetrieved) {
    events.push({
      id: "independent",
      label: "Independent Corroboration Retrieved",
      timestamp: firstIndependentRetrieved,
      detail: `${independentSources.length} non-syndicated supporting citation(s) retrieved across independent sources (may overlap with claims also confirmed officially).`,
      tone: "independent",
    });
  }

  events.push({
    id: "report",
    label: "Verification Report Generated",
    timestamp: data.generated_at,
    detail: `Report v${data.version} · Engine ${data.engine_version}`,
    tone: "report",
  });

  const dotColor: Record<TimelineEvent["tone"], string> = {
    neutral: "bg-slate-400",
    official: "bg-sky-600",
    independent: "bg-emerald-600",
    report: "bg-slate-900",
  };

  return (
    <section
      aria-label="Evidence timeline"
      className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs"
    >
      <h2 className="text-sm font-semibold text-slate-900">Evidence Timeline</h2>
      <p className="mt-0.5 text-xs text-slate-500">
        Separates when evidence was published, when TrustTrace retrieved it, and when this report
        was generated.
      </p>
      <ol className="mt-4 space-y-3 border-l-2 border-slate-200 pl-4">
        {events.map((ev) => (
          <li key={ev.id} className="relative">
            <span
              aria-hidden="true"
              className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full ring-2 ring-white ${dotColor[ev.tone]}`}
            />
            <div className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-2">
              <span className="text-sm font-medium text-slate-900">{ev.label}</span>
              <span className="font-mono text-xs text-slate-500">
                {formatUtcTimestamp(ev.timestamp)}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-600">{ev.detail}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
