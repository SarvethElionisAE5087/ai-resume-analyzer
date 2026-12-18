"""Orchestrate the existing Gemini analyses and build safe report data."""

import re

from ai_analyzer import analyze_resume, ANALYSIS_SCHEMA
from ai_matcher import analyze_job_fit, JOB_FIT_SCHEMA
from gemini_utils import GeminiResponseError, _validate_schema
from resume_parser import (
    IMPLEMENTATION_VERBS,
    SKILLS_DATABASE,
    extract_skill_evidence,
    skill_category,
    split_resume_sections,
)
from services.scoring_service import calculate_match_score
from utils.evidence import classify_requirements, classify_skill_state

METRIC_PATTERN = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|x|users?|requests?|ms|seconds?|hours?|days?)?\b", re.I)
HIRING_WORDS = re.compile(r"\b(availability|work authorization|visa|relocat(?:e|ion)|onsite|on-site|start date|graduation date|eligibility)\b", re.I)


class AnalysisFailure(ValueError):
    def __init__(self, message, code="analysis_failed", retry_after_seconds=None):
        super().__init__(message)
        self.code = code
        self.retry_after_seconds = retry_after_seconds


def _ai_analysis(result, schema):
    if not result.get("success"):
        raise AnalysisFailure(
            result.get("error") or "Resume analysis could not be completed.",
            result.get("error_code", "analysis_failed"),
            result.get("retry_after_seconds"),
        )
    analysis = result.get("analysis")
    if not isinstance(analysis, dict) or not analysis:
        raise AnalysisFailure("The AI response was empty or invalid.", "invalid_response")
    try:
        _validate_schema(analysis, schema)
    except GeminiResponseError:
        raise AnalysisFailure("The AI response did not match the report format.", "invalid_response") from None
    return analysis


def _project_blocks(resume_text, ai_projects):
    project_text = split_resume_sections(resume_text).get("PROJECTS", "")
    lines = [line.strip(" \t-*•") for line in project_text.splitlines() if line.strip()]
    blocks = []
    current = None
    ai_names = {str(item.get("project", "")).strip().rstrip(":").lower() for item in ai_projects if isinstance(item, dict)}
    for line in lines:
        is_heading = (
            len(line) <= 100
            and not IMPLEMENTATION_VERBS.search(line)
            and (line.endswith(":") or line.rstrip(":").lower() in ai_names)
        )
        if current is None or is_heading:
            if current:
                blocks.append(current)
            current = {"name": line.rstrip(":"), "lines": []}
        else:
            current["lines"].append(line)
    if current:
        blocks.append(current)
    ai_by_name = {str(item.get("project", "")).lower(): item for item in ai_projects if isinstance(item, dict)}

    project_skills = [item for item in extract_skill_evidence(resume_text).values() if any(o["section"] == "PROJECTS" for o in item["occurrences"])]
    output = []
    for block in blocks:
        ai = ai_by_name.get(block["name"].lower()) or next(
            (item for name, item in ai_by_name.items() if name in block["name"].lower() or block["name"].lower() in name),
            {},
        )
        content = "\n".join([block["name"], *block["lines"]])
        technologies = [item["skill"] for item in project_skills if re.search(r"(?<!\w)" + re.escape(item["skill"]) + r"(?!\w)", content, re.I)]
        output.append({
            "name": block["name"],
            "relevance": ai.get("relevance", "Unrated"),
            "reason": ai.get("reason", "No project-specific rationale was returned."),
            "technologies": technologies,
            "evidence_found": block["lines"][:8],
            "missing_evidence": [],
            "improvement_template": (
                "If accurate, add the architecture, your individual contribution, tools used, "
                "and a testable outcome. Keep this as a template until it reflects work you completed."
            ),
        })
    return output


def _build_skill_report(resume_text, requirements):
    detected = extract_skill_evidence(resume_text)
    report = {}
    for name, detail in detected.items():
        report[name] = {
            "name": name,
            "category": detail["category"],
            "state": classify_skill_state(name, requirements),
            "evidence": [occurrence["evidence"] for occurrence in detail["occurrences"][:3]],
            "evidence_type": [occurrence["section"] for occurrence in detail["occurrences"][:3]],
        }
    for requirement in requirements:
        if not _technical_requirement(requirement["requirement"]):
            continue
        name = requirement["requirement"]
        key = next((skill for skill in report if skill.lower() in name.lower() or name.lower() in skill.lower()), name)
        if key not in report:
            report[key] = {
                "name": key,
                "category": _category_for_requirement(name),
                "state": "missing" if requirement["status"] == "Not Demonstrated" else "partial",
                "evidence": [requirement["resume_evidence"]] if requirement["evidence_type"] != "NONE" else [],
                "evidence_type": [requirement["evidence_type"]],
            }
    return sorted(report.values(), key=lambda item: (item["category"], item["name"].lower()))


def _technical_requirement(text):
    return any(re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", text, re.I) for skill in SKILLS_DATABASE) or bool(re.search(r"\b(api|database|backend|cloud|devops|testing|version control)\b", text, re.I))


def _category_for_requirement(text):
    lowered = text.lower()
    for category, keys in {
        "Backend": ("backend", "api", "flask", "django", "node", "fastapi"),
        "Databases": ("database", "sql", "mongo", "postgres", "mysql", "redis"),
        "Cloud": ("aws", "azure", "gcp", "cloud"),
        "DevOps": ("docker", "kubernetes", "deployment", "devops", "ci/cd"),
        "Tools": ("git", "github", "test", "pytest", "version control"),
        "Data & AI": ("machine learning", "data", "ai", "pandas", "numpy"),
        "Web": ("html", "css", "react", "javascript"),
    }.items():
        if any(key in lowered for key in keys):
            return category
    return "Languages"


def _gap_groups(requirements):
    skill_gaps, evidence_gaps, experience_gaps, hiring = [], [], [], []
    for item in requirements:
        text = item["requirement"]
        safe_gap = f"Evidence not found for {text} in the provided resume."
        if HIRING_WORDS.search(text):
            hiring.append(f"The resume does not state information about {text}; confirm this directly if relevant to the role.")
            continue
        if re.search(r"\b(experience|internship|professional|years?|production)\b", text, re.I):
            if item["status"] != "Demonstrated":
                experience_gaps.append(safe_gap if item["status"] == "Not Demonstrated" else f"The resume provides limited evidence for {text}.")
            continue
        if item["status"] == "Not Demonstrated":
            skill_gaps.append(safe_gap)
        elif item["status"] == "Partially Demonstrated":
            evidence_gaps.append(
                f"{text} is listed or referenced, but implementation evidence is limited in the provided resume."
            )
    return {
        "skill_gaps": skill_gaps,
        "evidence_gaps": evidence_gaps,
        "experience_gaps": experience_gaps,
        "hiring_considerations": hiring,
    }


def _action_plan(requirements, projects, learning_plan):
    gaps = [item for item in requirements if item["status"] != "Demonstrated" and item["requirement_type"] != "Preferred"]
    top_gap = gaps[0]["requirement"] if gaps else None
    next_gap = gaps[1]["requirement"] if len(gaps) > 1 else top_gap
    role_project = projects[0]["name"] if projects else "a relevant portfolio project"
    return [
        {
            "horizon": "NEXT 7 DAYS",
            "title": "Make existing evidence easier to verify",
            "why": "Clear attribution helps a reviewer distinguish a listed skill from work you actually completed.",
            "what_to_build": f"Review {role_project} and document its purpose, your contribution, tools, and any verified outcome. Do not add details you cannot confirm.",
            "expected_evidence": "An accurate project README or revised resume bullet tied to existing work.",
            "resume_impact": "More specific, credible project evidence without overstating experience.",
        },
        {
            "horizon": "NEXT 30 DAYS",
            "title": f"Create evidence for {top_gap}" if top_gap else "Deepen one role-aligned project",
            "why": "The requirement review identifies the clearest required capability with limited resume evidence.",
            "what_to_build": f"Build a small, reviewable feature that demonstrates {top_gap}. Treat this as a future project idea, not an existing achievement." if top_gap else "Extend a current project with a scoped feature that maps to the job description.",
            "expected_evidence": "Working code, a concise explanation of implementation choices, and a manual or automated verification step.",
            "resume_impact": "A project bullet can be added after the work is complete and accurately described.",
        },
        {
            "horizon": "NEXT 60 DAYS",
            "title": f"Strengthen evidence for {next_gap}" if next_gap else "Improve project verification",
            "why": "A second implementation example can show breadth and reduce reliance on a skills-list claim.",
            "what_to_build": f"Add a focused implementation or testable extension for {next_gap}. Use the technologies actually required by this role; testing is a suggestion only if it fits the project." if next_gap else "Add setup instructions, example inputs, and verification steps to a relevant project.",
            "expected_evidence": "A second implementation detail, test output, or documented result that can be inspected.",
            "resume_impact": "Adds verifiable depth and gives you concrete material for a concise resume bullet.",
        },
        {
            "horizon": "NEXT 90 DAYS",
            "title": "Package and present your strongest evidence",
            "why": "A finished, reproducible project is easier to evaluate than an unsupported technology list.",
            "what_to_build": "Polish the README, include run instructions and screenshots or a demo where useful, and deploy only if deployment is within your goals or this job's requirements.",
            "expected_evidence": "A reproducible project repository and, if completed, a working demo or deployment link.",
            "resume_impact": "Provides a clear portfolio reference; list deployment only after it is live.",
        },
    ]


def _career_readiness(requirements, skill_report, projects):
    groups = {
        "Backend": r"\b(backend|flask|django|fastapi|node\.js|rest\s*api|api development)\b",
        "Databases": r"\b(database|sql|mongodb|mysql|postgresql|redis)\b",
        "Cloud": r"\b(aws|azure|gcp|cloud)\b",
        "DevOps": r"\b(docker|kubernetes|deployment|ci/cd|devops)\b",
        "Testing": r"\b(test|pytest|automated testing|unit testing)\b",
        "Projects": r"\b(project|portfolio|implementation)\b",
        "Version Control": r"\b(git|github|version control)\b",
    }
    results = []
    for label, pattern in groups.items():
        related = [item for item in requirements if re.search(pattern, item["requirement"], re.I)]
        if label == "Projects" and projects:
            results.append({"category": label, "status": "Demonstrated", "evidence": f"{len(projects)} project section(s) are present in the resume."})
        elif not related:
            results.append({"category": label, "status": "Evidence missing", "evidence": "No direct role-specific resume evidence was found for this category."})
        elif any(item["status"] == "Demonstrated" for item in related):
            results.append({"category": label, "status": "Demonstrated", "evidence": related[0]["resume_evidence"]})
        elif any(item["status"] == "Partially Demonstrated" for item in related):
            results.append({"category": label, "status": "Partial", "evidence": related[0]["resume_evidence"]})
        else:
            results.append({"category": label, "status": "Evidence missing", "evidence": "Not found in the provided resume."})
    return results


def _quality_metrics(resume_text, requirements, skill_report, project_cards):
    sections = split_resume_sections(resume_text)
    named_sections = sum(bool(sections.get(name, "").strip()) for name in ("SKILLS", "PROJECTS", "EDUCATION", "PROFESSIONAL EXPERIENCE"))
    section_count = sum(bool(value.strip()) for key, value in sections.items() if key != "OTHER")
    extracted_ok = bool(resume_text.strip()) and "\ufffd" not in resume_text
    technical_lines = [
        line for name in ("PROJECTS", "PROFESSIONAL EXPERIENCE")
        for line in sections.get(name, "").splitlines()
        if any(re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", line, re.I) for skill in SKILLS_DATABASE)
    ]
    detailed_lines = sum(bool(IMPLEMENTATION_VERBS.search(line)) for line in technical_lines)
    metric_lines = sum(bool(METRIC_PATTERN.search(line)) for line in technical_lines)
    project_lines = [line for card in project_cards for line in card["evidence_found"]]
    present_requirements = [item for item in requirements if item["status"] != "Not Demonstrated"]
    keyword_alignment = round(len(present_requirements) / len(requirements) * 100) if requirements else None
    return [
        {"name": "CONTENT", "score": None, "basis": "Qualitative review; no objective content score is assigned."},
        {"name": "STRUCTURE", "score": round(named_sections / 4 * 100), "basis": f"{named_sections} of 4 common resume sections were clearly labeled."},
        {"name": "ATS READABILITY", "score": 100 if extracted_ok else 0, "basis": "Selectable text extracted from the PDF without replacement characters." if extracted_ok else "The PDF text could not be extracted cleanly."},
        {"name": "TECHNICAL DEPTH", "score": round(detailed_lines / len(technical_lines) * 100) if technical_lines else None, "basis": f"{detailed_lines} of {len(technical_lines)} technical project/experience lines include an implementation verb." if technical_lines else "No technical implementation lines were available to rate."},
        {"name": "PROJECT QUALITY", "score": round(sum(bool(IMPLEMENTATION_VERBS.search(line)) for line in project_lines) / len(project_lines) * 100) if project_lines else None, "basis": "Share of extracted project evidence lines that describe an action." if project_lines else "No project detail lines were available to rate."},
        {"name": "MEASURABLE IMPACT", "score": round(metric_lines / len(technical_lines) * 100) if technical_lines else None, "basis": f"{metric_lines} of {len(technical_lines)} technical project/experience lines contain a numeric measure." if technical_lines else "No technical implementation lines were available to rate."},
        {"name": "KEYWORD ALIGNMENT", "score": keyword_alignment, "basis": "Share of extracted role requirements with at least partial resume evidence; this is not a keyword count."},
    ]


def _hiring_considerations(resume_text, requirements):
    result = []
    sections = split_resume_sections(resume_text)
    education = sections.get("EDUCATION", "")
    if re.search(r"\b(currently pursuing|currently enrolled|expected graduation|graduating in|pursuing a)\b", education, re.I):
        result.append("The education section indicates an in-progress degree. Confirm graduation timeline and role eligibility with the employer.")
    for item in requirements:
        if HIRING_WORDS.search(item["requirement"]) and item["status"] != "Demonstrated":
            result.append(f"The resume does not state information about {item['requirement']}; confirm this directly if relevant to the role.")
    return list(dict.fromkeys(result))


def _decorate_requirement(item):
    item["improvement"] = {
        "current_evidence": item["resume_evidence"],
        "what_is_missing": (
            "Not found in the provided resume." if item["status"] == "Not Demonstrated"
            else "Specific implementation or outcome details are limited in the provided resume."
            if item["status"] == "Partially Demonstrated"
            else "No major evidence gap was identified from the extracted text."
        ),
        "how_to_improve": item["what_would_strengthen"],
        "example_template": (
            f"Example template only, if accurate: [what you built] using {item['requirement']} to [verified result]. "
            "Do not use this as a claim unless it describes work you completed."
        ),
    }
    return item


def run_analysis(resume_text, job_description):
    """Use the existing AI analyses, then normalize evidence and score in Python."""
    fit_result = analyze_job_fit(resume_text, job_description)
    fit = _ai_analysis(fit_result, JOB_FIT_SCHEMA)
    quality_result = analyze_resume(resume_text, job_description)
    try:
        quality = _ai_analysis(quality_result, ANALYSIS_SCHEMA)
    except AnalysisFailure as error:
        logger_message = {
            "quota_exceeded": "The resume quality review was skipped because Gemini quota is unavailable.",
            "temporarily_unavailable": "The resume quality review is temporarily unavailable. The requirement report is still available.",
            "timeout": "The resume quality review timed out. The requirement report is still available.",
            "invalid_response": "Gemini returned an unusable resume quality response. The requirement report is still available.",
        }.get(error.code, "The resume quality review could not be completed. The requirement report is still available.")
        if error.code == "quota_exceeded" and error.retry_after_seconds is not None:
            logger_message += f" Gemini indicated retry after about {error.retry_after_seconds} seconds."
        quality = {
            "overall_fit": {"level": "Unavailable", "summary": "Qualitative review unavailable."},
            "resume_quality": {"rating": "Unavailable", "summary": logger_message},
            "strengths": [], "weaknesses": [], "missing_skills": [], "project_feedback": [],
            "ats_feedback": [], "improvements": [], "learning_plan": [],
            "final_recommendation": {"decision": "Review unavailable", "summary": logger_message},
            "analysis_error": logger_message,
        }

    requirements = [_decorate_requirement(item) for item in classify_requirements(fit.get("requirements"), resume_text)]
    projects = _project_blocks(resume_text, fit.get("project_relevance") or [])
    for project in projects:
        project_text = "Projects:\n" + project["name"] + "\n" + "\n".join(project["evidence_found"])
        for requirement in requirements:
            if requirement["requirement_type"] == "Preferred" or not _technical_requirement(requirement["requirement"]):
                continue
            local_evidence = classify_requirements([requirement], project_text)
            if local_evidence and local_evidence[0]["status"] != "Demonstrated":
                message = (
                    f"Implementation detail for {requirement['requirement']} is limited in this project's text."
                    if local_evidence[0]["status"] == "Partially Demonstrated"
                    else f"{requirement['requirement']} evidence was not found in this project's text."
                )
                project["missing_evidence"].append(message)
    scoring = calculate_match_score(requirements)
    gap_groups = _gap_groups(requirements)
    skill_report = _build_skill_report(resume_text, requirements)
    ai_recommendation = fit.get("final_recommendation") or {}
    fit.update({
        "requirements": requirements,
        "strong_matches": [item["requirement"] for item in requirements if item["status"] == "Demonstrated"],
        "partial_matches": [item["requirement"] for item in requirements if item["status"] == "Partially Demonstrated"],
        "critical_gaps": [
            f"Evidence not found for {item['requirement']} in the provided resume."
            for item in requirements
            if item["status"] == "Not Demonstrated" and item["priority"] in {"Critical", "High"}
            and not HIRING_WORDS.search(item["requirement"])
        ],
        "overall_fit": {
            "score": scoring["score"],
            "level": scoring["level"],
            "summary": (fit.get("overall_fit") or {}).get("summary", "")
                or ("The job description did not yield enough requirements for a score." if scoring["score"] is None else "A deterministic score based on requirement priority and resume evidence."),
        },
        "score_breakdown": scoring["breakdown"],
        "score_method": scoring["method"],
        "final_recommendation": {
            "decision": scoring["recommendation"],
            "reason": (
                f"This recommendation reflects an evidence-based resume score of {scoring['score']}/100. "
                + str(ai_recommendation.get("reason") or "It is a comparison of resume evidence with the stated role requirements, not a prediction of hiring outcome.")
            ),
        },
        "gap_groups": gap_groups,
        "hiring_considerations": _hiring_considerations(resume_text, requirements),
        "evidence_map": requirements,
        "skill_report": skill_report,
        "project_cards": projects,
        "career_readiness": _career_readiness(requirements, skill_report, projects),
        "action_plan": _action_plan(requirements, projects, quality.get("learning_plan", [])),
    })
    quality["quality_metrics"] = _quality_metrics(resume_text, requirements, skill_report, projects)
    quality["what_is_good"] = list(quality.get("strengths") or [])
    quality["what_needs_work"] = list(quality.get("weaknesses") or [])
    quality["exact_improvements"] = list(quality.get("improvements") or [])
    return {"match": fit, "quality": quality}
