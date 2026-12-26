"""Canonical domain enums shared across models, services, and API schemas."""

from enum import StrEnum


class InputType(StrEnum):
    TEXT = "text"
    URL = "url"
    IMAGE = "image"
    PDF = "pdf"


class SubmissionStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


class JobStage(StrEnum):
    INGESTION = "ingestion"
    EXTRACTION = "extraction"
    NORMALIZATION = "normalization"
    CLAIM_EXTRACTION = "claim_extraction"
    EVIDENCE_DISCOVERY = "evidence_discovery"
    DOMAIN_INTEL = "domain_intel"
    MATCHING = "matching"
    VERIFICATION = "verification"
    RISK_SCORING = "risk_scoring"
    REPORTING = "reporting"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RETRYING = "retrying"


class ClaimType(StrEnum):
    ORGANIZATION = "organization"
    OPPORTUNITY_TYPE = "opportunity_type"
    ROLE = "role"
    STIPEND = "stipend"
    DURATION = "duration"
    REGISTRATION_FEE = "registration_fee"
    DEADLINE = "deadline"
    ELIGIBILITY = "eligibility"
    APPLICATION_URL = "application_url"
    LOCATION = "location"
    CONTACT_EMAIL = "contact_email"


class TruthStatus(StrEnum):
    """Strictly epistemic claim state (separate from risk_flags)."""

    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNVERIFIED = "unverified"


class TemporalStatus(StrEnum):
    CURRENT = "current"
    UPCOMING = "upcoming"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


class EvidenceRelation(StrEnum):
    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    CONTEXTUAL = "contextual"
    NEUTRAL = "neutral"


class SourceType(StrEnum):
    OFFICIAL = "official"
    GOVERNMENT = "government"
    ACADEMIC = "academic"
    NEWS = "news"
    COMMUNITY = "community"
    UNKNOWN = "unknown"


class AuthorityLevel(StrEnum):
    TIER_1_OFFICIAL = "tier_1_official"
    TIER_2_AUTHORITATIVE = "tier_2_authoritative"
    TIER_3_REPUTABLE = "tier_3_reputable"
    TIER_4_COMMUNITY = "tier_4_community"
    TIER_5_UNKNOWN = "tier_5_unknown"


class Verdict(StrEnum):
    SUPPORTED = "supported"
    MIXED_EVIDENCE = "mixed_evidence"
    CONTRADICTED = "contradicted"
    NEEDS_VERIFICATION = "needs_verification"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    HIGH_RISK = "high_risk"


class VerificationMode(StrEnum):
    """Explicitly labels whether a report used live web discovery or simulation."""

    LIVE = "live"
    FIXTURE = "fixture"
    OFFLINE_SIMULATION = "offline_simulation"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
