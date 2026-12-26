import type { DomainObservationSummary } from "../api/reportTypes";

export function DomainPanel({
  domain,
}: {
  domain: DomainObservationSummary | null;
}) {
  if (!domain) {
    return (
      <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
        <h2 className="text-sm font-semibold text-slate-900">Domain Intelligence</h2>
        <p className="mt-2 text-xs text-slate-500">
          No application URL or source URL was available for domain inspection.
        </p>
      </section>
    );
  }

  const flags: Array<{ label: string; active: boolean; warn?: boolean }> = [
    { label: "Matches known official domain", active: domain.matches_official_domain === true },
    { label: "Subdomain spoof risk", active: domain.is_subdomain_spoof, warn: true },
    { label: "Typosquat candidate", active: domain.is_typosquat_candidate, warn: true },
    { label: "Lookalike keyword domain", active: domain.is_lookalike_keyword_domain, warn: true },
    { label: "Punycode / IDN domain", active: domain.is_punycode_idn, warn: true },
    { label: "URL shortener", active: domain.is_shortener, warn: true },
    { label: "Plain HTTP (no TLS)", active: domain.is_plain_http, warn: true },
    { label: "HTTPS → HTTP downgrade", active: domain.https_downgraded, warn: true },
  ];

  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4 shadow-xs">
      <h2 className="text-sm font-semibold text-slate-900">Domain Intelligence</h2>
      <dl className="mt-3 space-y-1.5 text-xs">
        <div className="flex flex-wrap justify-between gap-2">
          <dt className="text-slate-500">Hostname</dt>
          <dd className="break-all font-mono font-medium text-slate-900">{domain.hostname}</dd>
        </div>
        <div className="flex flex-wrap justify-between gap-2">
          <dt className="text-slate-500">Registrable domain</dt>
          <dd className="break-all font-mono text-slate-800">{domain.registrable_domain}</dd>
        </div>
        {domain.matched_official_domain && (
          <div className="flex flex-wrap justify-between gap-2">
            <dt className="text-slate-500">Matched official</dt>
            <dd className="font-mono text-emerald-700">{domain.matched_official_domain}</dd>
          </div>
        )}
        <div className="flex flex-wrap justify-between gap-2">
          <dt className="text-slate-500">Domain age</dt>
          <dd className="text-slate-800">
            {domain.domain_age_days !== null ? `${domain.domain_age_days} days` : "Unknown"}
          </dd>
        </div>
      </dl>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {flags
          .filter((f) => f.active)
          .map((f) => (
            <span
              key={f.label}
              className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                f.warn
                  ? "border-amber-300 bg-amber-50 text-amber-900"
                  : "border-emerald-200 bg-emerald-50 text-emerald-800"
              }`}
            >
              {f.label}
            </span>
          ))}
        {flags.every((f) => !f.active) && (
          <span className="text-xs text-slate-500">No domain risk flags raised.</span>
        )}
      </div>

      {domain.notes.length > 0 && (
        <ul className="mt-3 list-inside list-disc space-y-1 text-xs text-slate-600">
          {domain.notes.map((n, i) => (
            <li key={i} className="break-words">
              {n}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
