"""In-memory organization registry mirroring the `organizations` DB table."""

from dataclasses import dataclass

from app.services.normalization.text import extract_registrable_domain_hint


@dataclass(frozen=True, slots=True)
class OrganizationRecord:
    canonical_name: str
    aliases: tuple[str, ...]
    official_domains: tuple[str, ...]
    verification_status: str = "verified"


class SourceRegistry:
    """Lookup helper for known organizations and their official domains."""

    def __init__(self, records: list[OrganizationRecord] | None = None) -> None:
        self._records: list[OrganizationRecord] = list(records or [])
        self._by_name: dict[str, OrganizationRecord] = {}
        self._by_domain: dict[str, OrganizationRecord] = {}
        for rec in self._records:
            self._index(rec)

    def _index(self, rec: OrganizationRecord) -> None:
        self._by_name[rec.canonical_name.lower().strip()] = rec
        for alias in rec.aliases:
            self._by_name[alias.lower().strip()] = rec
        for domain in rec.official_domains:
            norm = extract_registrable_domain_hint(domain)
            if norm:
                self._by_domain[norm] = rec

    def register(self, rec: OrganizationRecord) -> None:
        self._records.append(rec)
        self._index(rec)

    def find_by_name(self, name: str) -> OrganizationRecord | None:
        key = name.lower().strip()
        if key in self._by_name:
            return self._by_name[key]
        # Soft substring match for suffixes like "Inc." / "Pvt Ltd"
        cleaned = key.replace("pvt ltd", "").replace("private limited", "").replace("inc.", "").replace("inc", "").strip()
        return self._by_name.get(cleaned)

    def find_by_domain(self, domain_or_host: str) -> OrganizationRecord | None:
        norm = extract_registrable_domain_hint(domain_or_host)
        return self._by_domain.get(norm)

    def is_official_domain(self, org_name: str, domain_or_host: str) -> bool | None:
        """Return True/False if org is known, or None if org isn't in the registry."""
        org = self.find_by_name(org_name)
        if org is None:
            return None
        candidate = extract_registrable_domain_hint(domain_or_host)
        official = {extract_registrable_domain_hint(d) for d in org.official_domains}
        return candidate in official


def build_default_registry() -> SourceRegistry:
    """Seed registry with illustrative organizations used in tests and local demos."""
    return SourceRegistry(
        [
            OrganizationRecord(
                canonical_name="Example Technologies",
                aliases=("Example Tech", "ExampleOrg"),
                official_domains=("example.org",),
            ),
            OrganizationRecord(
                canonical_name="IIT Bombay",
                aliases=("Indian Institute of Technology Bombay", "IITB"),
                official_domains=("iitb.ac.in",),
            ),
            OrganizationRecord(
                canonical_name="Google",
                aliases=("Google LLC", "Google India"),
                official_domains=("google.com", "careers.google.com"),
            ),
            OrganizationRecord(
                canonical_name="Microsoft",
                aliases=("Microsoft Corporation", "Microsoft India"),
                official_domains=("microsoft.com",),
            ),
        ]
    )
