"""Tests for buddy.services.buddy.brain.role_resolver (port of RoleResolver.ts)."""
from buddy.services.buddy.brain.role_resolver import (
    ROLE_KEYWORDS,
    resolve_role,
    resolve_role_with_confidence,
)


def test_table_size_matches_ts():
    # 48 role keys, 411 keywords — verbatim from RoleResolver.ts.
    assert len(ROLE_KEYWORDS) == 48
    assert sum(len(kws) for _, kws in ROLE_KEYWORDS) == 411
    keys = [k for k, _ in ROLE_KEYWORDS]
    assert len(set(keys)) == len(keys)


def test_docstring_examples():
    assert resolve_role("Senior Data Scientist") == "data_scientist"
    assert resolve_role("Staff Software Engineer") == "software_developer"
    assert resolve_role("Yoga Instructor") == "general"


def test_empty_input_is_general():
    assert resolve_role(None) == "general"
    assert resolve_role("") == "general"
    assert resolve_role("   ") == "general"
    assert resolve_role_with_confidence(None) == {"roleKey": "general", "score": 0, "matched": []}


def test_no_substring_false_positives():
    # 'cto' inside 'instructor', 'pm' inside 'pmo'-less words, etc.
    assert resolve_role("Instructor") == "general"
    assert resolve_role("Shipment coordinator") == "general"


def test_punctuation_is_stripped_but_ampersand_kept():
    assert resolve_role("Full-Stack Developer") == "software_developer"
    assert resolve_role("R&D Engineer") == "stem_generalist"
    assert resolve_role("FP&A Analyst") == "financial_analyst"


def test_longest_phrase_wins():
    assert resolve_role("Engineering Manager") == "it_manager"
    assert resolve_role("VP Engineering") == "it_manager"
    assert resolve_role("Senior Product Manager") == "product_manager"
    assert resolve_role("Real Estate Agent") == "real_estate_agent"
    assert resolve_role("Customer Success Manager") == "customer_service_representative"


def test_ties_broken_by_list_order():
    # 'operations manager' is listed under admin_services_manager AND
    # general_operations_manager; the earlier entry wins.
    assert resolve_role("Operations Manager") == "admin_services_manager"


def test_scores_sum_token_counts():
    r = resolve_role_with_confidence("Senior Data Scientist")
    assert r == {"roleKey": "data_scientist", "score": 2, "matched": ["data scientist"]}

    r = resolve_role_with_confidence("Data Scientist / ML Engineer")
    assert r["roleKey"] == "data_scientist"
    assert r["score"] == 4
    assert r["matched"] == ["data scientist", "ml engineer"]

    r = resolve_role_with_confidence("Chief Technology Officer (CTO)")
    assert r["roleKey"] == "it_manager"
    assert r["score"] == 4
    assert r["matched"] == ["cto", "chief technology officer"]


def test_with_confidence_agrees_with_resolve_role():
    for title in [
        "Registered Nurse",
        "Senior Software Engineer",
        "Account Executive",
        "Video Editor",
        "Store Manager",
        "Compliance Officer",
        "Yoga Instructor",
    ]:
        assert resolve_role_with_confidence(title)["roleKey"] == resolve_role(title)
