import type {
  AuthorityLevel,
  EvidenceRelation,
  TemporalStatus,
  TruthStatus,
  Verdict,
} from "../api/reportTypes";
import { formatAuthorityPlain } from "../explanation/studentExplanation";
import {
  AUTHORITY_LABELS,
  RELATION_META,
  TEMPORAL_STATUS_META,
  TRUTH_STATUS_META,
  VERDICT_META,
} from "../utils/format";

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const meta = VERDICT_META[verdict] ?? {
    label: verdict,
    classes: "bg-slate-100 text-slate-700 border-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-3 py-1 text-xs font-semibold ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}

export function TruthStatusBadge({ status }: { status: TruthStatus }) {
  const meta = TRUTH_STATUS_META[status] ?? {
    label: status,
    classes: "bg-slate-100 text-slate-700 border-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}

export function TemporalBadge({ status }: { status: TemporalStatus }) {
  const meta = TEMPORAL_STATUS_META[status] ?? TEMPORAL_STATUS_META.unknown;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}

export function AuthorityBadge({
  level,
  technicalMode = true,
}: {
  level: AuthorityLevel;
  technicalMode?: boolean;
}) {
  const label = technicalMode
    ? AUTHORITY_LABELS[level] ?? level
    : formatAuthorityPlain(level);
  const strong = level === "tier_1_official" || level === "tier_2_authoritative";
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${
        strong
          ? "border-sky-200 bg-sky-50 text-sky-800"
          : "border-slate-200 bg-slate-50 text-slate-600"
      }`}
    >
      {label}
    </span>
  );
}

export function RelationBadge({ relation }: { relation: EvidenceRelation }) {
  const meta = RELATION_META[relation] ?? RELATION_META.neutral;
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}
