import type {
  ReportClaim,
  ReportDataPayload,
  ScoreBreakdownItem,
} from "../api/reportTypes";
import { formatClaimType } from "../utils/format";

export type StudentStatusTone =
  | "positive"
  | "caution"
  | "warning"
  | "neutral"
  | "expired";

export interface StudentHowItWorksStep {
  title: string;
  detail: string;
}

export interface StudentExplanation {
  statusLabel: string;
  statusTone: StudentStatusTone;
  headline: string;
  summary: string;
  whatLooksGenuine: string[];
  whatNeedsAttention: string[];
  whatWeCouldNotConfirm: string[];
  whatYouShouldDo: string[];
  checkedCountText: string;
  sourceStrengthLabel: string;
  sourceStrengthNote: string;
  modeNotice: string | null;
  howItWorksSteps: StudentHowItWorksStep[];
}

const AUTHORITY_PLAIN_MAP: Record<string, string> = {
  "1": "Official Website",
  tier_1: "Official Website",
  tier_1_official: "Official Website",
  official: "Official Website",
  official_domain: "Official Website",
  "2": "Government / University",
  tier_2: "Government / University",
  tier_2_authoritative: "Government / University",
  government: "Government / University",
  university: "Government / University",
  academic: "Government / University",
  "3": "News / Public Article",
  tier_3: "News / Public Article",
  tier_3_reputable: "News / Public Article",
  news: "News / Public Article",
  reputable_news: "News / Public Article",
  press: "News / Public Article",
  "4": "Community Post",
  tier_4: "Community Post",
  tier_4_community: "Community Post",
  community: "Community Post",
  social: "Community Post",
  "5": "Unverified Website",
  tier_5: "Unverified Website",
  tier_5_unknown: "Unverified Website",
  unverified: "Unverified Website",
  unknown: "Unverified Website",
};

export function formatAuthorityPlain(level: string | number | null | undefined): string {
  if (level === null || level === undefined) return "Unverified Website";
  const key = String(level).trim().toLowerCase();
  return AUTHORITY_PLAIN_MAP[key] ?? "Unverified Website";
}

function dedupe(items: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of items) {
    const clean = raw.trim();
    if (!clean) continue;
    const norm = clean.toLowerCase();
    if (seen.has(norm)) continue;
    seen.add(norm);
    out.push(clean);
  }
  return out;
}

function formatClaimLabel(claimType: string): string {
  if (claimType === "application_url") return "application link";
  if (claimType === "organization_name") return "organization name";
  return formatClaimType(claimType).toLowerCase();
}

function summarizeClaimPositive(claim: ReportClaim): string {
  const label = formatClaimLabel(claim.type);
  const val = claim.verified_value || claim.submitted_value;
  if (claim.type === "organization_name") {
    return val
      ? `The organization (${val}) matches public records we checked.`
      : "The organization appears in public records we checked.";
  }
  if (claim.type === "application_url") {
    return val
      ? `The application link (${val}) matches an official or trusted source.`
      : "The application link matches an official or trusted source.";
  }
  return val
    ? `The ${label} (${val}) matches independent public evidence.`
    : `The ${label} matches independent public evidence.`;
}

function summarizeClaimContradiction(claim: ReportClaim): string {
  const label = formatClaimLabel(claim.type);
  if (claim.verified_value && claim.submitted_value && claim.verified_value !== claim.submitted_value) {
    return `The ${label} in this post ("${claim.submitted_value}") differs from public records ("${claim.verified_value}").`;
  }
  if (claim.explanation) {
    return `The ${label} conflicts with public evidence: ${claim.explanation}`;
  }
  return `The ${label} conflicts with public evidence we found.`;
}

function summarizeRiskItem(item: ScoreBreakdownItem): string {
  const reason = (item.reason || "").trim();
  if (reason) return reason;
  return `Warning sign flagged (${item.code}).`;
}

function buildStatusHeader(data: ReportDataPayload): {
  statusLabel: string;
  statusTone: StudentStatusTone;
  summary: string;
} {
  if (data.verdict === "high_risk") {
    return {
      statusLabel: "Warning signs found",
      statusTone: "warning",
      summary:
        "We found strong warning signs or contradictions. Do not pay money or share sensitive documents until you verify this directly.",
    };
  }
  if (data.verdict === "contradicted") {
    return {
      statusLabel: "Details conflict",
      statusTone: "warning",
      summary:
        "Some key details in this post conflict with official or independent public sources. Double-check directly before applying.",
    };
  }
  if (data.temporal_status === "expired" && (data.verdict === "supported" || data.verdict === "mixed_evidence")) {
    return {
      statusLabel: "Past deadline",
      statusTone: "expired",
      summary:
        "This opportunity appears to be from a real source, but its deadline has already passed. Check whether a newer cohort is open.",
    };
  }
  if (data.verdict === "mixed_evidence" || data.verdict === "needs_verification") {
    return {
      statusLabel: "Needs checking",
      statusTone: "caution",
      summary:
        "Some details check out, but other important claims are missing confirmation or show minor discrepancies.",
    };
  }
  if (data.verdict === "insufficient_evidence") {
    return {
      statusLabel: "Not enough public info",
      statusTone: "neutral",
      summary:
        "We could not find enough independent public sources to confirm this opportunity. Missing results do not prove it is fake.",
    };
  }
  // supported
  if (data.risk_score === 0) {
    return {
      statusLabel: "Looks genuine",
      statusTone: "positive",
      summary:
        "No major warning signs were detected in the information we checked, and key details match public sources.",
    };
  }
  return {
    statusLabel: "Mostly supported",
    statusTone: "positive",
    summary:
      "Key details match public sources, though you should still review any minor notes below before applying.",
  };
}

function buildSourceStrength(confidence: number): {
  label: string;
  note: string;
} {
  if (confidence >= 0.7) {
    return {
      label: "Strong",
      note: "Multiple or authoritative public sources backed up the checked details.",
    };
  }
  if (confidence >= 0.4) {
    return {
      label: "Moderate",
      note: "Some public sources were found, though not every detail had strong backing.",
    };
  }
  if (confidence > 0) {
    return {
      label: "Limited",
      note: "Only limited public evidence was available for the details we checked.",
    };
  }
  return {
    label: "Minimal",
    note: "Almost no independent public sources were found to evaluate this post.",
  };
}

function buildModeNotice(data: ReportDataPayload): string | null {
  switch (data.verification_mode) {
    case "live":
      return null;
    case "partial":
      return "Some live web searches did not complete, so parts of this check could not be confirmed online.";
    case "unavailable":
      return "Live web search was unavailable for this check, so only basic text and link checks ran.";
    case "fixture":
    case "offline_simulation":
      return "This report ran in offline test mode using saved sample data instead of live web search.";
    default:
      return null;
  }
}

export function buildStudentExplanation(data: ReportDataPayload): StudentExplanation {
  const header = buildStatusHeader(data);
  const vs = data.verification_summary;

  // 1. What looks genuine?
  const genuine: string[] = [];
  if (data.domain_observation?.matches_official_domain) {
    genuine.push(
      `The link uses the organization's known official domain (${data.domain_observation.matched_official_domain || data.domain_observation.registrable_domain || data.domain_observation.hostname}).`
    );
  }
  for (const claim of data.claims) {
    if (claim.truth_status === "verified") {
      genuine.push(summarizeClaimPositive(claim));
    }
  }
  if (genuine.length === 0 && vs?.official_confirmations?.length) {
    genuine.push(
      `Found ${vs.official_confirmations.length} official confirmation${vs.official_confirmations.length === 1 ? "" : "s"} in public sources.`
    );
  }
  if (genuine.length === 0 && vs?.independent_corroborations?.length) {
    genuine.push(
      `Found ${vs.independent_corroborations.length} independent public mention${vs.independent_corroborations.length === 1 ? "" : "s"}.`
    );
  }

  // 2. What needs attention?
  const attention: string[] = [];
  for (const claim of data.claims) {
    if (claim.truth_status === "contradicted") {
      attention.push(summarizeClaimContradiction(claim));
    }
  }
  if (data.score_breakdown?.length) {
    const hasContradictedClaims = data.claims.some((c) => c.truth_status === "contradicted");
    for (const item of data.score_breakdown) {
      if (hasContradictedClaims && item.code.startsWith("CONTRA_")) {
        continue;
      }
      attention.push(summarizeRiskItem(item));
    }
  }
  if (data.domain_observation && data.domain_observation.matches_official_domain === false) {
    const dom = data.domain_observation.registrable_domain || data.domain_observation.hostname;
    if (data.domain_observation.is_shortener) {
      attention.push(`The application uses a shortened link (${dom}), which hides the real destination.`);
    } else if (
      data.domain_observation.is_subdomain_spoof ||
      data.domain_observation.is_typosquat_candidate ||
      data.domain_observation.is_lookalike_keyword_domain
    ) {
      attention.push(`The link domain (${dom}) looks similar to an official domain but is not confirmed as official.`);
    } else if (dom) {
      attention.push(`The link domain (${dom}) does not match the organization's known official website.`);
    }
  }
  if (data.temporal_status === "expired") {
    attention.push("The application deadline appears to have already passed.");
  }
  if (attention.length === 0 && data.risk_score === 0) {
    attention.push("No major warning signs were detected in the information we checked.");
  }

  // 3. What we couldn't confirm
  const unconfirmed: string[] = [];
  const unverifiedClaims = data.claims.filter((c) => c.truth_status === "unverified");
  for (const claim of unverifiedClaims) {
    const label = formatClaimLabel(claim.type);
    const val = claim.submitted_value ? ` (${claim.submitted_value})` : "";
    unconfirmed.push(`We could not independently confirm the ${label}${val}.`);
  }
  if (unconfirmed.length === 0 && data.completeness_breakdown?.unresolved_material_claims?.length) {
    for (const rawType of data.completeness_breakdown.unresolved_material_claims) {
      unconfirmed.push(`We could not independently confirm the ${formatClaimLabel(rawType)}.`);
    }
  }
  if (data.verification_mode === "partial" || data.verification_mode === "unavailable") {
    unconfirmed.push("Live web search was limited or unavailable, so some public announcements may not have been checked.");
  }

  // 4. What should you do?
  const actions: string[] = [];
  if (data.recommendation?.trim()) {
    actions.push(data.recommendation.trim());
  }
  if (data.verdict === "high_risk" || data.verdict === "contradicted") {
    actions.push("Do not pay any registration, training, or security fee, and do not share Aadhaar/PAN/bank details.");
    actions.push("Search for the organization's official careers page yourself instead of using links from this post.");
  } else if (data.temporal_status === "expired") {
    actions.push("Visit the organization's official website to see if a newer application cycle is open.");
  } else if (data.verdict === "insufficient_evidence" || unconfirmed.length > 0) {
    actions.push("Verify the remaining unconfirmed details directly on the organization's official website or university notice board before applying.");
  } else {
    actions.push("Still open the official source link below and confirm the deadline and eligibility directly before submitting your application.");
  }

  // Checked count text
  const totalClaims =
    data.completeness_breakdown?.total_material_claims ?? data.claims.length;
  const resolvedClaims =
    data.completeness_breakdown?.resolved_material_claims ??
    data.claims.filter((c) => c.truth_status !== "unverified").length;
  const checkedCountText =
    totalClaims > 0
      ? `${resolvedClaims} of ${totalClaims} key detail${totalClaims === 1 ? "" : "s"} resolved`
      : "No structured details extracted";

  const strength = buildSourceStrength(data.evidence_confidence);

  return {
    statusLabel: header.statusLabel,
    statusTone: header.statusTone,
    headline: "Should you trust this opportunity?",
    summary: header.summary,
    whatLooksGenuine: dedupe(genuine),
    whatNeedsAttention: dedupe(attention),
    whatWeCouldNotConfirm: dedupe(unconfirmed),
    whatYouShouldDo: dedupe(actions),
    checkedCountText,
    sourceStrengthLabel: strength.label,
    sourceStrengthNote: strength.note,
    modeNotice: buildModeNotice(data),
    howItWorksSteps: [
      {
        title: "1. What TrustTrace checked",
        detail:
          "We pulled out key details from your submission (like organization, role, stipend, deadline, and application link) and searched public sources for matching announcements.",
      },
      {
        title: "2. What it found",
        detail:
          "We compared each detail against official websites, government/university pages, news articles, and community posts—separating confirmed facts, conflicts, warning signs, and unconfirmed details.",
      },
      {
        title: "3. What you should do",
        detail:
          "Use the clickable sources below to inspect the evidence yourself. Missing results do not prove a scam, and zero detected warnings never guarantees an opportunity is 100% safe.",
      },
    ],
  };
}
