from services.scoring_service import calculate_match_score
from utils.evidence import classify_requirement


def requirement(name, status, strength, priority="High", kind="Required", evidence_type="PROJECT"):
    return {
        "requirement": name,
        "priority": priority,
        "requirement_type": kind,
        "status": status,
        "evidence_strength": strength,
        "evidence_type": evidence_type,
    }


def test_score_is_deterministic_and_reports_components():
    requirements = [
        requirement("Python programming", "Demonstrated", "Moderate"),
        requirement("Docker", "Not Demonstrated", "None", "High", evidence_type="NONE"),
        requirement("AWS", "Partially Demonstrated", "Weak", "Low", "Preferred", "SKILLS LIST"),
    ]
    first = calculate_match_score(requirements)
    second = calculate_match_score(requirements)
    assert first == second
    assert 0 <= first["score"] <= 100
    assert {item["name"] for item in first["breakdown"]} == {
        "CORE REQUIREMENTS", "TECHNICAL EVIDENCE", "PROJECT RELEVANCE",
        "EDUCATION ALIGNMENT", "EXPERIENCE ALIGNMENT", "PREFERRED SKILLS",
    }
    assert "Preferred requirements contribute at most 4%" in first["method"]


def test_preferred_only_requirements_cannot_define_the_full_score():
    result = calculate_match_score([
        requirement("AWS", "Demonstrated", "Strong", "Low", "Preferred", "PROJECT")
    ])
    assert 48 <= result["score"] <= 52
    preferred = next(item for item in result["breakdown"] if item["name"] == "PREFERRED SKILLS")
    assert preferred["effective_weight"] == 4
    assert "at most 2 points" in result["method"]


def test_empty_requirement_set_does_not_receive_an_arbitrary_zero_score():
    result = calculate_match_score([])
    assert result["score"] is None
    assert result["level"] == "Insufficient Evidence"
    assert result["recommendation"] == "Review Job Description"


def test_skills_list_claim_contributes_less_than_implementation_evidence():
    listed = classify_requirement("MongoDB", "Skills:\nMongoDB")
    implemented = classify_requirement("MongoDB", "Projects:\nBuilt a service using MongoDB")
    listed_score = calculate_match_score([listed])["score"]
    implemented_score = calculate_match_score([implemented])["score"]
    assert listed["evidence_strength"] == "Weak"
    assert listed["status"] == "Partially Demonstrated"
    assert implemented_score > listed_score
