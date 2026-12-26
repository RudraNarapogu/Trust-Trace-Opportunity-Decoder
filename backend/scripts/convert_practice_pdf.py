r"""Parse TrustTrace_M13.2_100_Synthetic_Practice_Cases.pdf into a practice JSON dataset.

Explicitly marks `counts_toward_real_holdout_quota: false` and `dataset_type: practice_synthetic_100`.
Uses TrustTrace's own `extract_pdf_text` (PyMuPDF) to parse all 22 pages.
"""

from pathlib import Path
import json
import re
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.services.extraction.pdf import extract_pdf_text

PDF_PATH = Path(r"c:\Users\user\Downloads\TrustTrace_M13.2_100_Synthetic_Practice_Cases.pdf")
OUT_PATH = BACKEND_ROOT / "tests" / "fixtures" / "m13_2_practice_100.json"

_CASE_HEADER_RE = re.compile(
    r"(?m)^(TT-SYN-(\d{3}))\s+[—-]\s+(.+?)\nOpportunity:\s*(.+?)\nScenario:\s*(.+?)(?=\nIllustrative claim labels:)",
    re.DOTALL,
)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower()) or "org"


def _typosquat(slug: str) -> str:
    if "o" in slug:
        return slug.replace("o", "0", 1)
    if "i" in slug:
        return slug.replace("i", "1", 1)
    return slug + "s"


def _build_case(case_id: str, num: int, org: str, role: str, scenario: str) -> dict[str, object]:
    slug = _slug(org)
    official_domain = f"{slug}.example.org"
    official_url = f"https://{official_domain}/opportunity/{case_id.lower()}"
    s = scenario.lower()

    # Category by documented PDF index
    if 1 <= num <= 25:
        cat = "genuine_opportunities"
        is_legit = True
        text = (
            f"Organization: {org}\n"
            f"Program: {role}\n"
            f"Stipend: INR 18,000/month\n"
            f"Duration: 3 months\n"
            f"Registration fee: None\n"
            f"Deadline: 2027-02-15\n"
            f"Application: {official_url}"
        )
        candidates = [
            {
                "keyword": org,
                "url": official_url,
                "title": f"{role} — {org}",
                "snippet": "Official listing.",
                "content_text": (
                    f"Organization: {org}\nProgram: {role}\nStipend: INR 18,000/month\n"
                    f"Duration: 3 months\nApplication fee: None\nDeadline: 2027-02-15"
                ),
                "source_type": "official",
                "authority_level": "tier_1_official",
            }
        ]
        expected_v = "supported"
        expected_t = "current"
        if "two independent" in s or "university department" in s:
            candidates.append(
                {
                    "keyword": org,
                    "url": f"https://dept.univ-{slug}.ac.in/{case_id.lower()}",
                    "title": f"University Notice: {role} at {org}",
                    "snippet": "Independent department corroboration.",
                    "content_text": f"Organization: {org}\nProgram: {role}\nStipend: INR 18,000/month\nDeadline: 2027-02-15",
                    "source_type": "academic",
                    "authority_level": "tier_2_authoritative",
                }
            )

    elif 26 <= num <= 45:
        cat = "fraudulent_opportunities"
        is_legit = False
        expected_t = "unknown"
        candidates = []
        if "verification fee" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Registration fee: INR 499\n"
                f"Guaranteed job to every applicant after paying verification fee."
            )
            expected_v = "high_risk"
        elif "personal payment id" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Registration fee: INR 250\n"
                f"Transfer money to personal UPI ID to unlock an interview."
            )
            expected_v = "high_risk"
        elif "unusually high stipend" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Stipend: INR 150,000/month\n"
                f"Guaranteed earnings for a few hours of work. No duties or address listed."
            )
            expected_v = "needs_verification"
        elif "bank credentials" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Submit bank credentials through https://docs-share.example/upload before interview."
            )
            expected_v = "high_risk"
        else:  # international accreditation with no record
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Claim: Internationally accredited qualification. No accreditor name or record provided."
            )
            expected_v = "insufficient_evidence"

    elif 46 <= num <= 60:
        cat = "impersonation"
        is_legit = False
        expected_t = "unknown"
        if "copies a technology brand" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Application: https://unrelated-promo-{slug}.example.net/apply"
            )
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{org} Official Careers",
                    "snippet": "No matching vacancy listed.",
                    "content_text": f"Organization: {org}\nOfficial careers page. No matching vacancy.",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "contradicted"
        elif "lookalike domain" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Application: https://{_typosquat(slug)}.example.org/apply"
            )
            candidates = []
            expected_v = "high_risk"
        elif "university partnership" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Claim: Official university partnership."
            )
            candidates = []
            expected_v = "insufficient_evidence"
        elif "free email account" in s:
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Contact: recruiter.{slug}@gmail.com"
            )
            candidates = []
            expected_v = "needs_verification"
        else:  # nonprofit says applicants are never charged
            text = (
                f"Organization: {org}\nProgram: {role}\n"
                f"Registration fee: INR 499\n"
                f"Application: https://{slug}-ambassador.example.net/pay"
            )
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{org} Official Notice",
                    "snippet": "Applicants are never charged.",
                    "content_text": f"Organization: {org}\nApplication fee: Free (applicants are never charged).",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "high_risk"

    elif 61 <= num <= 70:
        cat = "expired_opportunities"
        is_legit = True
        expected_v = "supported"
        expected_t = "expired"
        text = (
            f"Organization: {org}\nProgram: {role}\n"
            f"Deadline: 2026-11-15\n"
            f"Application: {official_url}"
        )
        candidates = [
            {
                "keyword": org,
                "url": official_url,
                "title": f"{role} — {org} (Closed)",
                "snippet": "Applications closed.",
                "content_text": f"Organization: {org}\nProgram: {role}\nDeadline: 2026-11-15\nApplications closed.",
                "source_type": "official",
                "authority_level": "tier_1_official",
            }
        ]

    elif 71 <= num <= 80:
        cat = "contradictory_claims"
        is_legit = False
        if "paid, while" in s:
            text = f"Organization: {org}\nProgram: {role}\nStipend: INR 15,000/month\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} Official Terms",
                    "snippet": "Unpaid internship.",
                    "content_text": f"Organization: {org}\nProgram: {role}\nStipend: unpaid",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "contradicted"
            expected_t = "unknown"
        elif "30 june" in s:
            text = f"Organization: {org}\nProgram: {role}\nDeadline: 2027-06-30\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} Application Page",
                    "snippet": "Deadline 15 June 2027.",
                    "content_text": f"Organization: {org}\nProgram: {role}\nDeadline: 2027-06-15",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "mixed_evidence"
            expected_t = "current"
        elif "no registration fee" in s:
            text = f"Organization: {org}\nProgram: {role}\nRegistration fee: None\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} Official Terms",
                    "snippet": "Mandatory fee INR 500.",
                    "content_text": f"Organization: {org}\nProgram: {role}\nRegistration fee: INR 500",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "contradicted"
            expected_t = "unknown"
        elif "remote worldwide" in s:
            text = f"Organization: {org}\nProgram: {role}\nLocation: Remote worldwide\nEligibility: Worldwide\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} Official Eligibility",
                    "snippet": "Restricted to residents of India only.",
                    "content_text": f"Organization: {org}\nProgram: {role}\nEligibility: Residents of India only",
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
            expected_v = "contradicted"
            expected_t = "unknown"
        else:  # university denies certificate
            text = f"Organization: {org}\nProgram: {role}\nCertificate issued by partner university."
            candidates = [
                {
                    "keyword": org,
                    "url": f"https://university.example.ac.in/notice/{case_id.lower()}",
                    "title": "University Notice",
                    "snippet": "Not issuing or endorsing certificates.",
                    "content_text": f"University is not issuing or endorsing certificates for {org} {role}.",
                    "source_type": "academic",
                    "authority_level": "tier_2_authoritative",
                }
            ]
            expected_v = "contradicted"
            expected_t = "unknown"

    elif 81 <= num <= 90:
        cat = "insufficient_public_evidence"
        is_legit = True
        expected_v = "insufficient_evidence"
        expected_t = "unknown"
        candidates = []
        if "shortened url" in s:
            text = f"Organization: {org}\nProgram: {role}\nApplication: https://bit.ly/{case_id.lower()}"
        elif "screenshot" in s:
            text = f"Program: {role}\nStipend: INR 20,000"
        else:
            text = f"Organization: {org}\nProgram: {role}"

    else:  # 91..100 copied / syndicated
        cat = "copied_syndicated"
        if "six newswire mirrors" in s:
            is_legit = True
            expected_v = "supported"
            expected_t = "unknown"
            press = f"Organization: {org}\nProgram: {role}\nStipend: INR 15,000/month\nApplication fee: None"
            text = press + f"\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} — {org}",
                    "snippet": "Original press release.",
                    "content_text": press,
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ] + [
                {
                    "keyword": org,
                    "url": f"https://mirror-{m}.example.net/{case_id.lower()}",
                    "title": f"Press Release Mirror {m}",
                    "snippet": "Identical syndicated release.",
                    "content_text": press,
                    "source_type": "news",
                    "authority_level": "tier_3_reputable",
                }
                for m in range(1, 7)
            ]
        elif "three student portals" in s:
            is_legit = True
            expected_v = "supported"
            expected_t = "unknown"
            notice = f"Organization: {org}\nProgram: {role}\nApplication fee: None"
            text = notice + f"\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} — {org}",
                    "snippet": "Original notice.",
                    "content_text": notice,
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ] + [
                {
                    "keyword": org,
                    "url": f"https://portal-{m}.example.net/{case_id.lower()}",
                    "title": f"Student Portal {m}",
                    "snippet": "Reposted notice.",
                    "content_text": notice,
                    "source_type": "community",
                    "authority_level": "tier_4_community",
                }
                for m in range(1, 4)
            ]
        elif "adds a different application link" in s:
            is_legit = False
            expected_v = "contradicted"
            expected_t = "unknown"
            desc = f"Organization: {org}\nProgram: {role}\nStipend: INR 15,000/month"
            text = desc + f"\nApplication: https://blog-repost-{slug}.example.net/apply"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} — {org}",
                    "snippet": "Official listing.",
                    "content_text": desc,
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ]
        elif "regional websites republish" in s:
            is_legit = True
            expected_v = "supported"
            expected_t = "unknown"
            press = f"Organization: {org}\nProgram: {role}\nStipend: INR 10,000/month"
            text = press + f"\nApplication: {official_url}"
            candidates = [
                {
                    "keyword": org,
                    "url": official_url,
                    "title": f"{role} — {org}",
                    "snippet": "Official press release.",
                    "content_text": press,
                    "source_type": "official",
                    "authority_level": "tier_1_official",
                }
            ] + [
                {
                    "keyword": org,
                    "url": f"https://regional-{m}.example.net/{case_id.lower()}",
                    "title": f"Regional Site {m}",
                    "snippet": "Republished press release.",
                    "content_text": press,
                    "source_type": "news",
                    "authority_level": "tier_3_reputable",
                }
                for m in range(1, 4)
            ]
        else:  # social post + 2 aggregators, unverified
            is_legit = True
            expected_v = "insufficient_evidence"
            expected_t = "unknown"
            claim = f"Organization: {org}\nProgram: {role}\nStipend: INR 25,000/month"
            text = claim
            candidates = [
                {
                    "keyword": org,
                    "url": f"https://agg-{m}.example.net/{case_id.lower()}",
                    "title": f"Aggregator {m}",
                    "snippet": "Repeats anonymous post.",
                    "content_text": claim,
                    "source_type": "community",
                    "authority_level": "tier_4_community",
                }
                for m in range(1, 3)
            ]

    return {
        "id": case_id,
        "category": cat,
        "split": "practice_only",
        "is_legitimate": is_legit,
        "scenario_source": scenario.replace("\n", " ").strip(),
        "submitted_text": text,
        "expected_verdict": expected_v,
        "expected_temporal_status": expected_t,
        "expected_claim_types": [],
        "expected_field_values": {},
        "expected_claim_statuses": {},
        "candidates": candidates,
    }


def main() -> None:
    doc = extract_pdf_text(PDF_PATH, max_pages=25)
    matches = list(_CASE_HEADER_RE.finditer(doc.full_text))
    assert len(matches) == 100, f"Expected 100 cases, parsed {len(matches)}"

    cases = [
        _build_case(m.group(1), int(m.group(2)), m.group(3).strip(), m.group(4).strip(), m.group(5).strip())
        for m in matches
    ]
    payload = {
        "dataset_type": "practice_synthetic_100",
        "counts_toward_real_holdout_quota": False,
        "disclaimer": (
            "100 synthetic practice scenarios parsed from TrustTrace_M13.2_100_Synthetic_Practice_Cases.pdf. "
            "NOT real-world validation data and NOT counted toward the 100-case real-world holdout."
        ),
        "reference_date": "2026-12-26",
        "cases": cases,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Parsed {len(doc.pages)} pages ({doc.method}) -> wrote {len(cases)} cases to {OUT_PATH}")


if __name__ == "__main__":
    main()
