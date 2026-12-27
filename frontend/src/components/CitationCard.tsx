import type { ReportCitation } from "../api/reportTypes";
import {
  formatUtcTimestamp,
  isMeaningfulRedirect,
  safeHttpUrl,
} from "../utils/format";
import { AuthorityBadge, RelationBadge } from "./Badges";

export function CitationCard({
  citation,
  technicalMode = false,
}: {
  citation: ReportCitation;
  technicalMode?: boolean;
}) {
  const targetUrl = safeHttpUrl(citation.final_url || citation.url);
  const hasRedirect = isMeaningfulRedirect(
    citation.redirect_chain,
    citation.final_url,
    citation.url,
  );

  return (
    <article className="rounded-md border border-slate-200 bg-slate-50/70 p-3 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <RelationBadge relation={citation.relation} />
        <AuthorityBadge level={citation.authority_level} technicalMode={technicalMode} />
        {technicalMode && (
          <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] capitalize text-slate-600">
            {citation.source_type}
          </span>
        )}
        {citation.is_stale && (
          <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-900">
            {technicalMode ? "Stale evidence" : "Older source"}
          </span>
        )}
        {technicalMode && citation.is_fresh === null && !citation.published_at && (
          <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-500">
            Pub date unknown
          </span>
        )}
        {citation.is_syndicated_duplicate && (
          <span className="rounded border border-stone-300 bg-stone-100 px-2 py-0.5 text-[11px] text-stone-700">
            {technicalMode ? "Syndicated copy" : "Reposted copy"}
          </span>
        )}
        {technicalMode && citation.fetched_via_safe_layer && (
          <span className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-800">
            Safe-fetch verified
          </span>
        )}
      </div>

      <div className="mt-2 font-medium text-slate-900">
        {targetUrl ? (
          <a
            href={targetUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="break-words text-sky-700 underline decoration-sky-300 underline-offset-2 hover:text-sky-900"
          >
            {citation.source_title || targetUrl}
          </a>
        ) : (
          <span className="break-words">{citation.source_title || citation.url}</span>
        )}
      </div>

      <div className="mt-0.5 break-all font-mono text-[11px] text-slate-500">
        {citation.final_url || citation.url}
        {technicalMode && citation.http_status !== null && ` · HTTP ${citation.http_status}`}
      </div>

      {hasRedirect && (
        <div className="mt-1 rounded border border-amber-200 bg-amber-50 px-2 py-1 font-mono text-[11px] text-amber-900">
          Redirected: {citation.redirect_chain.join(" → ")} → {citation.final_url}
        </div>
      )}

      {citation.excerpt && (
        <blockquote className="mt-2 border-l-2 border-slate-300 bg-white px-3 py-2 text-xs leading-relaxed text-slate-700">
          {citation.excerpt}
        </blockquote>
      )}

      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
        <span>Published: {formatUtcTimestamp(citation.published_at)}</span>
        <span>{technicalMode ? "Retrieved" : "Checked"}: {formatUtcTimestamp(citation.retrieved_at)}</span>
        {technicalMode && <span>Provider: {citation.provider_name}</span>}
        {technicalMode && citation.content_hash && (
          <span className="font-mono">SHA-256: {citation.content_hash.slice(0, 12)}…</span>
        )}
      </div>
    </article>
  );
}
