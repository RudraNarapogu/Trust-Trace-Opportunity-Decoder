import type {
  AuthorityLevel,
  EvidenceRelation,
  TemporalStatus,
  TruthStatus,
  Verdict,
  VerificationMode,
} from "../api/reportTypes";

/** Allow only http(s) links; never render javascript:, data:, or vbscript: URLs. */
export function safeHttpUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

const ISO_DATE_ONLY_RE = /^\d{4}-\d{2}-\d{2}$/;
const ISO_DATETIME_TZ_RE = /(?:Z|[+-]\d{2}:\d{2})$/i;

/**
 * Format backend ISO timestamps strictly as UTC.
 * FastAPI/SQLAlchemy SQLite returns timezone-less UTC strings (e.g.
 * "2026-12-26T11:22:01.293292"); append "Z" when no offset is present so the
 * browser never shifts them by the local timezone offset.
 */
export function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "Unknown date";
  const trimmed = iso.trim();
  if (!trimmed) return "Unknown date";
  let normalized = trimmed;
  if (ISO_DATE_ONLY_RE.test(trimmed)) {
    normalized = `${trimmed}T00:00:00Z`;
  } else if (trimmed.includes("T") && !ISO_DATETIME_TZ_RE.test(trimmed)) {
    normalized = `${trimmed}Z`;
  }
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return "Unknown date";
  return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

/** Return true only for non-trivial redirects (ignore trailing-slash-only normalization). */
export function isMeaningfulRedirect(
  redirectChain: string[],
  finalUrl: string | null,
  originalUrl: string,
): boolean {
  if (!finalUrl || redirectChain.length === 0) return false;
  const stripTrailingSlash = (u: string): string => {
    try {
      const parsed = new URL(u);
      const path = parsed.pathname.length > 1 ? parsed.pathname.replace(/\/+$/, "") : parsed.pathname;
      return `${parsed.protocol}//${parsed.host}${path}${parsed.search}`;
    } catch {
      return u.replace(/\/+$/, "");
    }
  };
  const target = stripTrailingSlash(finalUrl);
  if (redirectChain.length === 1 && stripTrailingSlash(redirectChain[0]) === target) {
    return false;
  }
  return stripTrailingSlash(originalUrl) !== target || redirectChain.length > 1;
}

export function formatClaimType(claimType: string): string {
  return claimType
    .replace(/_/g, " ")
    .replace(/\burl\b/gi, "URL")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export const VERDICT_META: Record<
  Verdict,
  { label: string; classes: string; summary: string }
> = {
  supported: {
    label: "Supported",
    classes: "bg-emerald-50 text-emerald-800 border-emerald-200",
    summary: "Retrieved authoritative evidence supports the reviewed claims.",
  },
  mixed_evidence: {
    label: "Mixed Evidence",
    classes: "bg-amber-50 text-amber-800 border-amber-200",
    summary: "Some claims are supported while others conflict with retrieved evidence.",
  },
  contradicted: {
    label: "Contradicted",
    classes: "bg-red-50 text-red-800 border-red-200",
    summary: "Reliable evidence conflicts with one or more material claims.",
  },
  needs_verification: {
    label: "Needs Verification",
    classes: "bg-amber-50 text-amber-800 border-amber-200",
    summary: "Risk indicators or gaps warrant independent confirmation before applying.",
  },
  insufficient_evidence: {
    label: "Insufficient Evidence",
    classes: "bg-slate-100 text-slate-700 border-slate-300",
    summary: "Not enough independent evidence found. Absence of evidence is not proof of fraud.",
  },
  high_risk: {
    label: "High Risk",
    classes: "bg-red-100 text-red-900 border-red-300",
    summary: "Multiple serious risk indicators were identified. Verify independently before sharing data or money.",
  },
};

export const TRUTH_STATUS_META: Record<
  TruthStatus,
  { label: string; classes: string }
> = {
  verified: {
    label: "Verified",
    classes: "bg-emerald-50 text-emerald-800 border-emerald-200",
  },
  contradicted: {
    label: "Contradicted",
    classes: "bg-red-50 text-red-800 border-red-200",
  },
  unverified: {
    label: "Unverified",
    classes: "bg-slate-100 text-slate-700 border-slate-300",
  },
};

export const TEMPORAL_STATUS_META: Record<
  TemporalStatus,
  { label: string; classes: string }
> = {
  current: {
    label: "Current",
    classes: "bg-sky-50 text-sky-800 border-sky-200",
  },
  upcoming: {
    label: "Upcoming",
    classes: "bg-indigo-50 text-indigo-800 border-indigo-200",
  },
  expired: {
    label: "Expired",
    classes: "bg-stone-100 text-stone-700 border-stone-300",
  },
  unknown: {
    label: "Deadline Unknown",
    classes: "bg-slate-100 text-slate-600 border-slate-200",
  },
};

export const AUTHORITY_LABELS: Record<AuthorityLevel, string> = {
  tier_1_official: "Tier 1 · Official",
  tier_2_authoritative: "Tier 2 · Authoritative",
  tier_3_reputable: "Tier 3 · Reputable",
  tier_4_community: "Tier 4 · Community",
  tier_5_unknown: "Tier 5 · Unknown",
};

export const RELATION_META: Record<
  EvidenceRelation,
  { label: string; classes: string }
> = {
  supporting: {
    label: "Supporting",
    classes: "bg-emerald-50 text-emerald-800 border-emerald-200",
  },
  contradicting: {
    label: "Contradicting",
    classes: "bg-red-50 text-red-800 border-red-200",
  },
  contextual: {
    label: "Contextual",
    classes: "bg-sky-50 text-sky-800 border-sky-200",
  },
  neutral: {
    label: "Neutral",
    classes: "bg-slate-100 text-slate-700 border-slate-200",
  },
};

export const MODE_LABELS: Record<VerificationMode, string> = {
  live: "Live Web Discovery",
  partial: "Partial Discovery",
  unavailable: "Discovery Unavailable",
  fixture: "Test Fixture Mode",
  offline_simulation: "Offline Simulation",
};
