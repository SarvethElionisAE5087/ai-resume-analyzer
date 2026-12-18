"""Transparent, deterministic resume to role score calculation."""

import re

from resume_parser import SKILLS_DATABASE

PRIORITY_WEIGHT = {"Critical": 3.0, "High": 2.0, "Medium": 1.0, "Low": 0.5}
EVIDENCE_VALUE = {
    ("Demonstrated", "Strong"): 1.0,
    ("Demonstrated", "Moderate"): 0.88,
    ("Demonstrated", "Weak"): 0.70,
    ("Partially Demonstrated", "Strong"): 0.68,
    ("Partially Demonstrated", "Moderate"): 0.55,
    ("Partially Demonstrated", "Weak"): 0.35,
    ("Not Demonstrated", "None"): 0.0,
}
COMPONENT_WEIGHTS = {
    "CORE REQUIREMENTS": 45,
    "TECHNICAL EVIDENCE": 22,
    "PROJECT RELEVANCE": 15,
    "EDUCATION ALIGNMENT": 7,
    "EXPERIENCE ALIGNMENT": 7,
    "PREFERRED SKILLS": 4,
}
EDUCATION_WORDS = re.compile(r"\b(degree|bachelor|master|education|diploma|academic|graduate)\b", re.I)
EXPERIENCE_WORDS = re.compile(r"\b(experience|internship|professional|years?|production)\b", re.I)


def requirement_value(requirement):
    status = requirement.get("status", "Not Demonstrated")
    strength = requirement.get("evidence_strength", "None")
    return EVIDENCE_VALUE.get((status, strength), 0.0)


def _weighted_average(items):
    if not items:
        return None
    weight_sum = sum(weight for _, weight in items)
    if not weight_sum:
        return None
    return round(sum(value * weight for value, weight in items) / weight_sum * 100)


def _is_preferred(requirement):
    kind = (requirement.get("requirement_type") or "").strip().lower()
    return kind == "preferred" or (not kind and requirement.get("priority") == "Low")


def _is_technical(requirement):
    text = requirement.get("requirement", "")
    return any(re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", text, re.I) for skill in SKILLS_DATABASE)


def _component(label, value, weight):
    return {"name": label, "score": value, "weight": weight}


def calculate_match_score(requirements, project_relevance=None):
    """Return a score built from explicit evidence and role priority.

    Critical/high requirements carry most of the weight. Preferred requirements
    are capped at 4% of the final score. Missing categories are excluded and the
    remaining component weights are normalized, so an absent section is not
    silently treated as a zero.
    """
    requirements = requirements or []
    core_items, preferred_items, technical_items, education_items, experience_items = [], [], [], [], []
    for item in requirements:
        priority = item.get("priority", "Medium")
        evidence_value = requirement_value(item)
        weight = PRIORITY_WEIGHT.get(priority, 1.0)
        is_preferred = _is_preferred(item)
        if priority in {"Critical", "High"} and not is_preferred:
            core_items.append((evidence_value, weight))
        if is_preferred:
            preferred_items.append((evidence_value, weight))
        if _is_technical(item) and not _is_preferred(item):
            technical_items.append((evidence_value, weight))
        req_text = item.get("requirement", "")
        if EDUCATION_WORDS.search(req_text):
            education_items.append((evidence_value, weight))
        if EXPERIENCE_WORDS.search(req_text):
            experience_items.append((evidence_value, weight))

    components = [
        _component("CORE REQUIREMENTS", _weighted_average(core_items), COMPONENT_WEIGHTS["CORE REQUIREMENTS"]),
        _component("TECHNICAL EVIDENCE", _weighted_average(technical_items), COMPONENT_WEIGHTS["TECHNICAL EVIDENCE"]),
        _component("PROJECT RELEVANCE", _project_score(requirements, project_relevance), COMPONENT_WEIGHTS["PROJECT RELEVANCE"]),
        _component("EDUCATION ALIGNMENT", _weighted_average(education_items), COMPONENT_WEIGHTS["EDUCATION ALIGNMENT"]),
        _component("EXPERIENCE ALIGNMENT", _weighted_average(experience_items), COMPONENT_WEIGHTS["EXPERIENCE ALIGNMENT"]),
        _component("PREFERRED SKILLS", _weighted_average(preferred_items), COMPONENT_WEIGHTS["PREFERRED SKILLS"]),
    ]
    preferred_component = next(item for item in components if item["name"] == "PREFERRED SKILLS")
    nonpreferred = [item for item in components if item["name"] != "PREFERRED SKILLS" and item["score"] is not None]
    nonpreferred_weight = sum(item["weight"] for item in nonpreferred)
    if nonpreferred_weight:
        nonpreferred_score = sum(item["score"] * item["weight"] for item in nonpreferred) / nonpreferred_weight
        if preferred_component["score"] is not None:
            score = round(nonpreferred_score * 0.96 + preferred_component["score"] * 0.04)
            nonpreferred_share = 96
        else:
            score = round(nonpreferred_score)
            nonpreferred_share = 100
        for item in nonpreferred:
            item["effective_weight"] = round(item["weight"] / nonpreferred_weight * nonpreferred_share, 1)
        preferred_component["effective_weight"] = 4 if preferred_component["score"] is not None else 0
    elif preferred_component["score"] is not None:
        # When the JD provides only preferred signals, keep their impact bounded
        # around neutral instead of letting them define the whole report score.
        score = round(50 + (preferred_component["score"] - 50) * 0.04)
        preferred_component["effective_weight"] = 4
    else:
        score = None
    for item in components:
        item["included"] = item["score"] is not None
        item["score"] = item["score"] or 0
        item.setdefault("effective_weight", 0)
    level, recommendation = _label_for(score, requirements)
    return {
        "score": score,
        "level": level,
        "recommendation": recommendation,
        "breakdown": components,
        "method": (
            "Requirement evidence is scored by status and strength, weighted by the job description's "
            "priority. Project relevance is calculated from requirements with direct project-section "
            "evidence. Preferred requirements contribute at most 4% when present. Missing component "
            "groups are excluded and remaining weights are normalized. If the JD contains only preferred "
            "signals, the score stays centered on neutral and those signals can move it by at most 2 points. "
            "This is a resume evidence estimate, not a hiring prediction."
        ),
    }


def _project_score(requirements, project_relevance):
    if project_relevance:
        values = []
        for project in project_relevance:
            label = (project.get("relevance") or "").lower()
            if label == "high":
                values.append(100)
            elif label in {"medium", "moderate"}:
                values.append(65)
            elif label == "low":
                values.append(35)
            elif label in {"not relevant", "none"}:
                values.append(0)
        if values:
            return round(sum(values) / len(values))
    project_requirements = [
        item for item in requirements
        if item.get("evidence_type") == "PROJECT" and not _is_preferred(item)
    ]
    if project_requirements:
        return _weighted_average([(requirement_value(item), PRIORITY_WEIGHT.get(item.get("priority"), 1)) for item in project_requirements])
    return None


def _label_for(score, requirements):
    if score is None:
        return "Insufficient Evidence", "Review Job Description"
    missing_critical = any(
        item.get("priority") == "Critical" and item.get("status") == "Not Demonstrated" and not _is_preferred(item)
        for item in requirements
    )
    missing_high = any(
        item.get("priority") == "High" and item.get("status") == "Not Demonstrated" and not _is_preferred(item)
        for item in requirements
    )
    if score >= 85 and not missing_critical:
        return "Strong Fit", "Strong Shortlist"
    if score >= 70 and not (missing_critical or missing_high):
        return "Good Fit", "Shortlist"
    if score >= 50:
        return "Moderate Fit", "Conditional Shortlist"
    return "Developing Fit", "Not Recommended"
