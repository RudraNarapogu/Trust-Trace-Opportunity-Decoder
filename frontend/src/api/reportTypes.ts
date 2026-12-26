/**
 * Runtime-verified TypeScript types for `ReportRead.report_data` (engine 0.4.3-p0).
 *
 * NOTE: OpenAPI 3.1 types `ReportRead.report_data` as a generic `object`.
 * These types mirror `backend/app/services/reporting/generator.py` and the
 * `extraction_method` field injected by `backend/app/workers/runner.py`.
 *
 * Do NOT conflate `ReportCitation` (22 provenance fields inside `report_data`)
 * with OpenAPI's `EvidenceRead` (10 fields returned by `/submissions/{id}/claims`).
 */

import type { components } from "./schema";

export type AuthorityLevel = components["schemas"]["AuthorityLevel"];
export type EvidenceRelation = components["schemas"]["EvidenceRelation"];
export type SourceType = components["schemas"]["SourceType"];
export type TemporalStatus = components["schemas"]["TemporalStatus"];
export type TruthStatus = components["schemas"]["TruthStatus"];
export type Verdict = components["schemas"]["Verdict"];
export type RiskFlag = components["schemas"]["RiskFlag"];

export type VerificationMode =
  | "live"
  | "fixture"
  | "offline_simulation"
  | "partial"
  | "unavailable";

export interface ReportCitation {
  source_title: string;
  source_type: SourceType | string;
  authority_level: AuthorityLevel;
  url: string;
  final_url: string | null;
  http_status: number | null;
  redirect_chain: string[];
  excerpt: string;
  content_hash: string | null;
  source_content_hash: string | null;
  relation: EvidenceRelation;
  relevance_score: number;
  rank_score: number;
  is_stale: boolean;
  is_fresh: boolean | null;
  syndication_group: string | null;
  is_syndicated_duplicate: boolean;
  provider_name: string;
  query_category: string | null;
  fetched_via_safe_layer: boolean;
  published_at: string | null;
  retrieved_at: string;
}

export interface ReportClaim {
  type: string;
  submitted_value: string;
  structured_value: Record<string, unknown>;
  verified_value: string | null;
  truth_status: TruthStatus;
  temporal_status: TemporalStatus;
  confidence: number;
  explanation: string;
  evidence: ReportCitation[];
}

export interface ScoreBreakdownItem {
  code: string;
  weight: number;
  severity: string;
  reason: string;
}

export interface CompletenessBreakdown {
  resolved_material_claims: number;
  total_material_claims: number;
  unresolved_material_claims: string[];
}

export interface VerificationSummary {
  official_confirmations: string[];
  independent_corroborations: string[];
  contradictions: string[];
  suspicious_signals: string[];
  insufficient_evidence_claims: string[];
  verification_completeness: number;
  independent_group_count: number;
  syndicated_duplicate_count: number;
  stale_evidence_count: number;
}

export interface DomainObservationSummary {
  url: string;
  hostname: string;
  registrable_domain: string;
  matches_official_domain: boolean | null;
  matched_official_domain: string | null;
  is_subdomain_spoof: boolean;
  is_typosquat_candidate: boolean;
  is_lookalike_keyword_domain: boolean;
  is_punycode_idn: boolean;
  is_shortener: boolean;
  is_plain_http: boolean;
  https_downgraded: boolean;
  domain_age_days: number | null;
  notes: string[];
}

export interface DiscoveryStatusPayload {
  provider: string;
  verification_mode: VerificationMode;
  queries_executed: string[];
  query_categories: string[];
  queries_succeeded: number;
  errors: Array<Record<string, unknown>>;
  total_candidates_raw: number;
  total_candidates_unique: number;
  total_pages_fetched: number;
  successful_fetches_count: number;
  official_sources_count: number;
  independent_sources_count: number;
  syndicated_duplicates_count: number;
  fetch_failures: Array<Record<string, string>>;
  has_provider_failure: boolean;
  no_results_found: boolean;
}

export interface ReportDataPayload {
  submission_id: string | null;
  version: number;
  engine_version: string;
  extraction_method?: string;
  verification_mode: VerificationMode;
  is_simulated: boolean;
  simulation_notice: string | null;
  verdict: Verdict;
  risk_score: number;
  score_breakdown: ScoreBreakdownItem[];
  evidence_confidence: number;
  verification_completeness: number;
  completeness_breakdown: CompletenessBreakdown;
  temporal_status: TemporalStatus;
  verification_summary: VerificationSummary;
  discovery: DiscoveryStatusPayload | null;
  claims: ReportClaim[];
  domain_observation: DomainObservationSummary | null;
  risk_flags: RiskFlag[];
  risk_indicators: string[];
  recommendation: string;
  generated_at: string;
}

const VERIFICATION_MODES = new Set<VerificationMode>([
  "live",
  "fixture",
  "offline_simulation",
  "partial",
  "unavailable",
]);

/** Defensive runtime guard so the UI never renders a fabricated or malformed report. */
export function isValidReportData(value: unknown): value is ReportDataPayload {
  if (typeof value !== "object" || value === null) return false;
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.engine_version === "string" &&
    typeof obj.verification_mode === "string" &&
    VERIFICATION_MODES.has(obj.verification_mode as VerificationMode) &&
    typeof obj.verdict === "string" &&
    typeof obj.risk_score === "number" &&
    typeof obj.evidence_confidence === "number" &&
    typeof obj.verification_completeness === "number" &&
    Array.isArray(obj.claims) &&
    typeof obj.generated_at === "string"
  );
}
