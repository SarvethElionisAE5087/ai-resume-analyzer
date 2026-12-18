from resume_parser import extract_email, extract_phone, extract_skills, extract_skill_evidence, split_resume_sections
from utils.evidence import classify_requirement


def test_resume_sections_keep_skills_separate_from_project_evidence():
    resume = """Jordan Lee
Skills:
Python, REST API, MongoDB, SQL
Education:
B.E. Computer Science Engineering
Projects:
AI Resume Analyzer
Built a Flask service with Python and PDF processing.
"""

    sections = split_resume_sections(resume)
    evidence = extract_skill_evidence(resume)
    assert "MongoDB" in evidence
    assert evidence["MongoDB"]["occurrences"][0]["section"] == "SKILLS"
    assert evidence["Python"]["occurrences"][0]["section"] == "SKILLS"
    assert sections["EDUCATION"] == "B.E. Computer Science Engineering"
    assert extract_skills(resume) == list(evidence)


def test_skills_only_is_partial_and_does_not_claim_implementation():
    resume = """Skills:
REST API, SQL, MongoDB
"""
    result = classify_requirement("REST API development", resume)
    assert result["status"] == "Partially Demonstrated"
    assert result["evidence_strength"] == "Weak"
    assert result["evidence_type"] == "SKILLS LIST"
    assert "endpoint-level implementation evidence was not found" in result["reasoning"]


def test_computer_science_engineering_degree_matches_degree_requirement():
    result = classify_requirement(
        "Computer Science Degree",
        "Education:\nB.E. Computer Science Engineering",
    )
    assert result["status"] == "Demonstrated"
    assert result["evidence_type"] == "EDUCATION"
    assert result["evidence_strength"] == "Moderate"


def test_contact_extraction_keeps_original_api():
    resume = "Jordan Lee\nEmail: jordan@example.com\nPhone: 9876543210"
    assert extract_email(resume) == "jordan@example.com"
    assert extract_phone(resume) == "9876543210"
