from services import analysis_service


def test_ai_requirement_extraction_is_normalized_and_score_is_python_owned(monkeypatch):
    fit = {
        "candidate_level": "Student",
        "job_level": "Entry Level",
        "overall_fit": {"score": 99, "level": "Excellent", "summary": "Qualitative evidence review."},
        "requirements": [
            {"requirement": "Computer Science Degree", "priority": "High", "requirement_type": "Required", "status": "Not Demonstrated", "evidence_strength": "None", "evidence_type": "NONE", "resume_evidence": "", "why_it_matters": "Relevant education", "reasoning": "No degree."},
            {"requirement": "REST API development", "priority": "High", "requirement_type": "Required", "status": "Demonstrated", "evidence_strength": "Strong", "evidence_type": "PROFESSIONAL EXPERIENCE", "resume_evidence": "REST API", "why_it_matters": "Role responsibility", "reasoning": "Implemented endpoints."},
            {"requirement": "MongoDB", "priority": "Medium", "requirement_type": "Required", "status": "Demonstrated", "evidence_strength": "Strong", "evidence_type": "PROJECT", "resume_evidence": "MongoDB", "why_it_matters": "Data store", "reasoning": "Used MongoDB."},
            {"requirement": "AWS", "priority": "Low", "requirement_type": "Preferred", "status": "Not Demonstrated", "evidence_strength": "None", "evidence_type": "NONE", "resume_evidence": "", "why_it_matters": "Optional cloud", "reasoning": "No evidence."},
        ],
        "strong_matches": [], "partial_matches": [], "critical_gaps": [],
        "project_relevance": [{"project": "AI Resume Analyzer", "relevance": "High", "reason": "Relevant backend project."}],
        "recommendations": [], "additional_recommendations": [],
        "final_recommendation": {"decision": "Strong Shortlist", "reason": "AI decision."},
    }
    quality = {
        "overall_fit": {"level": "Good", "summary": "Quality check."},
        "resume_quality": {"rating": "Good", "summary": "Readable."},
        "strengths": [], "weaknesses": [], "missing_skills": [], "project_feedback": [],
        "ats_feedback": [], "improvements": [], "learning_plan": [],
        "final_recommendation": {"decision": "Shortlist", "summary": "Quality result."},
    }
    monkeypatch.setattr(analysis_service, "analyze_job_fit", lambda *_: {"success": True, "analysis": fit})
    monkeypatch.setattr(analysis_service, "analyze_resume", lambda *_: {"success": True, "analysis": quality})
    resume = """Education:
B.E. Computer Science Engineering
Skills:
REST API, MongoDB
Projects:
AI Resume Analyzer
Built a Flask service using Python and MongoDB.
"""

    result = analysis_service.run_analysis(resume, "Required REST API. Preferred AWS.")
    match = result["match"]
    requirements = {item["requirement"]: item for item in match["requirements"]}
    assert match["overall_fit"]["score"] != 99
    assert requirements["Computer Science Degree"]["status"] == "Demonstrated"
    assert requirements["Computer Science Degree"]["evidence_type"] == "EDUCATION"
    assert requirements["REST API development"]["status"] == "Partially Demonstrated"
    assert requirements["REST API development"]["evidence_type"] == "SKILLS LIST"
    assert requirements["MongoDB"]["status"] == "Demonstrated"
    assert requirements["MongoDB"]["evidence_type"] == "PROJECT"
    assert match["critical_gaps"] == []
    assert "PREFERRED SKILLS" in {item["name"] for item in match["score_breakdown"]}


def test_quality_quota_error_preserves_the_completed_requirement_report(monkeypatch):
    fit = {
        "candidate_level": "Student", "job_level": "Entry Level",
        "overall_fit": {"score": 1, "level": "Low", "summary": "Evidence review."},
        "requirements": [], "strong_matches": [], "partial_matches": [], "critical_gaps": [],
        "project_relevance": [], "recommendations": [], "additional_recommendations": [],
        "final_recommendation": {"decision": "Not Recommended", "reason": "Qualitative."},
    }
    monkeypatch.setattr(analysis_service, "analyze_job_fit", lambda *_: {"success": True, "analysis": fit})
    monkeypatch.setattr(analysis_service, "analyze_resume", lambda *_: {
        "success": False,
        "error": "quota",
        "error_code": "quota_exceeded",
        "retry_after_seconds": 27,
    })
    result = analysis_service.run_analysis("Skills:\nPython", "Python role")
    assert result["match"]["overall_fit"]["score"] is None
    assert result["match"]["overall_fit"]["level"] == "Insufficient Evidence"
    assert "27 seconds" in result["quality"]["analysis_error"]
