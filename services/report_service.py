"""Presentation defaults and transparent metrics; no additional model calls."""
from copy import deepcopy


def prepare_report(payload):
    report = deepcopy(payload)
    match, quality = report.get("match") or {}, report.get("quality") or {}
    report.update(match=match, quality=quality)
    for key in ("requirements", "strong_matches", "partial_matches", "critical_gaps", "project_relevance", "recommendations", "additional_recommendations", "score_breakdown", "skill_report", "project_cards", "career_readiness", "action_plan", "hiring_considerations", "evidence_map"):
        if not isinstance(match.get(key), list):
            match[key] = []
    for key in ("quality_metrics", "strengths", "weaknesses", "improvements", "learning_plan", "what_is_good", "what_needs_work", "exact_improvements", "ats_feedback", "project_feedback"):
        if not isinstance(quality.get(key), list):
            quality[key] = []
    match["overall_fit"] = {"score": None, "level": "Not rated", "summary": "No assessment was saved.", **(match.get("overall_fit") or {})}
    match["final_recommendation"] = {"decision": "Review unavailable", "reason": "No final assessment was saved.", **(match.get("final_recommendation") or {})}
    match["gap_groups"] = {**{key: [] for key in ("skill_gaps", "evidence_gaps", "experience_gaps", "hiring_considerations")}, **(match.get("gap_groups") or {})}
    for key in match["gap_groups"]:
        match["gap_groups"][key] = match["gap_groups"][key] or []
    for req in match["requirements"]:
        req.setdefault("improvement", {})
    match.setdefault("candidate_level", "Unclear")
    match.setdefault("job_level", "Unclear")
    match.setdefault("score_method", "No scoring method was saved for this report.")
    coverage = {state: sum(s.get("state") == state for s in match["skill_report"]) for state in ("matched", "partial", "missing")}
    total = sum(coverage.values())
    components = {item["name"]: item["score"] for item in match["score_breakdown"] if item.get("included")}
    metrics = {item["name"]: item.get("score") for item in quality["quality_metrics"]}
    fit = [
        {"name": "Technical fit", "score": components.get("TECHNICAL EVIDENCE"), "basis": "Priority-weighted evidence for technical requirements."},
        {"name": "Experience fit", "score": components.get("EXPERIENCE ALIGNMENT"), "basis": "Evidence for the experience requirements in this role."},
        {"name": "Skill fit", "score": round((coverage["matched"] + .5*coverage["partial"])/total*100) if total else None, "basis": "Matched skills count fully; partial skills count half. Detected-only skills are excluded."},
        {"name": "Project fit", "score": components.get("PROJECT RELEVANCE"), "basis": "Evidence tied to the resume's project section."},
        {"name": "ATS readability", "score": metrics.get("ATS READABILITY"), "basis": "Text extraction readability, not a score from an employer's ATS."},
    ]
    requirements = match["requirements"]
    readiness = round(sum(1 if r.get("status") == "Demonstrated" else .5 if r.get("status") == "Partially Demonstrated" else 0 for r in requirements)/len(requirements)*100) if requirements else None
    actions = [item.get("title", "") for item in match["action_plan"] if item.get("title")][:3]
    if len(actions) < 3:
        actions.extend(item for item in match["recommendations"] if item not in actions)
    topics = list(dict.fromkeys(s["name"] for s in match["skill_report"] if s.get("state") in {"matched","partial","missing"} and s.get("name")))[:10]
    report["insights"] = dict(coverage=coverage, coverage_total=total, fit=fit, readiness=readiness,
                              actions=actions[:3], topics=topics,
                              checklist=quality["exact_improvements"] or quality["improvements"] or actions[:3])
    return report
