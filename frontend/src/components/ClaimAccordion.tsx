import { useState } from "react";
import type { ReportClaim, TruthStatus } from "../api/reportTypes";
import { formatClaimType } from "../utils/format";
import { TemporalBadge, TruthStatusBadge } from "./Badges";
import { CitationCard } from "./CitationCard";

type ClaimFilter = "all" | TruthStatus;

const INITIAL_CITATIONS_SHOWN = 3;

export function ClaimAccordion({
  claims,
  technicalMode = false,
}: {
  claims: ReportClaim[];
  technicalMode?: boolean;
}) {
  const [filter, setFilter] = useState<ClaimFilter>("all");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [showAllCitations, setShowAllCitations] = useState<Record<string, boolean>>({});

  const counts = {
    all: claims.length,
    verified: claims.filter((c) => c.truth_status === "verified").length,
    contradicted: claims.filter((c) => c.truth_status === "contradicted").length,
    unverified: claims.filter((c) => c.truth_status === "unverified").length,
  };

  const visible =
    filter === "all" ? claims : claims.filter((c) => c.truth_status === filter);

  const toggle = (key: string) =>
    setExpanded((prev) => ({ ...prev, [key]: !prev[key] }));

  return (
    <section
      aria-label="Claim-by-claim verification results"
      className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            {technicalMode ? "Claim-by-Claim Results" : "Details & Sources Checked"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            One verified detail never confirms the entire post. Unverified means
            not enough public evidence was found — not proof of a scam.
          </p>
        </div>

        <div role="tablist" aria-label="Filter claims by status" className="no-print flex flex-wrap gap-1.5">
          {(["all", "verified", "contradicted", "unverified"] as const).map((tab) => (
            <button
              key={tab}
              role="tab"
              type="button"
              aria-selected={filter === tab}
              onClick={() => setFilter(tab)}
              className={`rounded-full border px-3 py-1 text-xs font-medium capitalize transition ${
                filter === tab
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {tab} ({counts[tab]})
            </button>
          ))}
        </div>
      </div>

      {visible.length === 0 ? (
        <p className="mt-4 rounded-md border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-sm text-slate-500">
          No claims match this filter.
        </p>
      ) : (
        <div className="mt-4 divide-y divide-slate-200 rounded-md border border-slate-200">
          {visible.map((claim, idx) => {
            const key = `${claim.type}-${idx}`;
            // Default to expanded only for contradicted claims to keep reports scannable.
            const isOpen = expanded[key] ?? claim.truth_status === "contradicted";
            const hasDiffValue =
              claim.verified_value !== null &&
              claim.verified_value.trim().toLowerCase() !==
                claim.submitted_value.trim().toLowerCase();
            const valueColor =
              claim.truth_status === "contradicted"
                ? "text-red-700"
                : claim.truth_status === "verified"
                  ? "text-emerald-700"
                  : "text-slate-600";
            const valueLabel =
              claim.truth_status === "contradicted"
                ? "Conflicting evidence value"
                : claim.truth_status === "verified"
                  ? "Matched official value"
                  : "Related value";
            const showAll = Boolean(showAllCitations[key]);
            const visibleCitations = showAll
              ? claim.evidence
              : claim.evidence.slice(0, INITIAL_CITATIONS_SHOWN);
            const hiddenCount = claim.evidence.length - visibleCitations.length;

            return (
              <div key={key} className="bg-white">
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => toggle(key)}
                  className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left transition hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-inset focus-visible:outline-sky-600"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-slate-900">
                        {formatClaimType(claim.type)}
                      </span>
                      <TruthStatusBadge status={claim.truth_status} />
                      {claim.temporal_status !== "unknown" && (
                        <TemporalBadge status={claim.temporal_status} />
                      )}
                    </div>
                    <div className="mt-1 break-words text-sm text-slate-700">
                      <span className="text-xs font-medium text-slate-500">Submitted: </span>
                      {claim.submitted_value}
                    </div>
                    {hasDiffValue && (
                      <div className={`mt-0.5 break-words text-xs font-medium ${valueColor}`}>
                        {valueLabel}: {claim.verified_value}
                      </div>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-3 text-xs text-slate-500">
                    <span>
                      {claim.evidence.length}{" "}
                      {technicalMode
                        ? claim.evidence.length === 1
                          ? "citation"
                          : "citations"
                        : claim.evidence.length === 1
                          ? "source"
                          : "sources"}
                    </span>
                    <span aria-hidden="true" className="text-slate-400">
                      {isOpen ? "▾" : "▸"}
                    </span>
                  </div>
                </button>

                {isOpen && (
                  <div className="space-y-3 border-t border-slate-100 bg-slate-50/40 px-4 py-3">
                    <p className="text-xs leading-relaxed text-slate-700">
                      <strong className="font-semibold text-slate-800">Assessment:</strong>{" "}
                      {claim.explanation}
                    </p>

                    {claim.evidence.length === 0 ? (
                      <div className="rounded-md border border-dashed border-slate-300 bg-white p-3 text-xs text-slate-600">
                        {claim.truth_status === "unverified"
                          ? "No supporting or contradicting citations were retrieved for this claim."
                          : "Warning: this claim has no attached citation in the report payload."}
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {visibleCitations.map((cit, cIdx) => (
                          <CitationCard
                            key={`${key}-cit-${cIdx}`}
                            citation={cit}
                            technicalMode={technicalMode}
                          />
                        ))}
                        {hiddenCount > 0 && (
                          <button
                            type="button"
                            onClick={() =>
                              setShowAllCitations((prev) => ({ ...prev, [key]: true }))
                            }
                            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Show all {claim.evidence.length} citations ({hiddenCount} more)
                          </button>
                        )}
                        {showAll && claim.evidence.length > INITIAL_CITATIONS_SHOWN && (
                          <button
                            type="button"
                            onClick={() =>
                              setShowAllCitations((prev) => ({ ...prev, [key]: false }))
                            }
                            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Show fewer citations
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
