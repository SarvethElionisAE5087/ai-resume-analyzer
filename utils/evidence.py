"""Evidence classification that keeps resume claims and implementation separate."""

import re

from resume_parser import (
    IMPLEMENTATION_VERBS,
    SKILLS_DATABASE,
    extract_skill_evidence,
    split_resume_sections,
)

ALLOWED_STATUS = {"Demonstrated", "Partially Demonstrated", "Not Demonstrated"}
ALLOWED_STRENGTH = {"Strong", "Moderate", "Weak", "None"}
ALLOWED_EVIDENCE_TYPE = {
    "PROJECT", "PROFESSIONAL EXPERIENCE", "EDUCATION", "CERTIFICATION",
    "SKILLS LIST", "INFERRED", "NONE",
}
SECTION_TYPES = {
    "PROJECTS": "PROJECT",
    "PROFESSIONAL EXPERIENCE": "PROFESSIONAL EXPERIENCE",
    "EDUCATION": "EDUCATION",
    "CERTIFICATION": "CERTIFICATION",
    "SKILLS": "SKILLS LIST",
    "SUMMARY": "INFERRED",
    "OTHER": "INFERRED",
}
ALIASES = {
    "rest api": ("REST API", "RESTful API", "RESTful APIs", "REST endpoint", "REST endpoints"),
    "computer science degree": (
        "computer science engineering", "computer science degree", "bachelor of computer science",
        "bachelor of engineering in computer science", "b.e. computer science", "b.e computer science",
        "b.tech computer science", "bachelor of technology in computer science",
    ),
    "bachelor's degree": ("bachelor", "b.e.", "b.e ", "b.tech", "b.tech ", "b.sc", "bsc "),
    "relational databases": ("SQL", "MySQL", "PostgreSQL", "SQLite", "relational database"),
    "relational database": ("SQL", "MySQL", "PostgreSQL", "SQLite", "relational database"),
    "nosql databases": ("MongoDB", "Redis", "Cassandra", "NoSQL database"),
    "nosql database": ("MongoDB", "Redis", "Cassandra", "NoSQL database"),
}


def _normalize(value):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#./ ]", " ", (value or "").lower())).strip()


def _contains(text, term):
    term = (term or "").strip()
    if not term:
        return False
    if term.lower() in {"b.e.", "b.tech", "b.sc"}:
        return re.search(r"(?<!\w)" + re.escape(term).replace(r"\.", r"\.?"), text, re.I) is not None
    return re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I) is not None


def _terms_for(requirement):
    normalized = _normalize(requirement)
    for key, values in ALIASES.items():
        if key in normalized:
            return list(values), True

    mentioned_skills = []
    for skill in SKILLS_DATABASE:
        if _contains(requirement, skill):
            mentioned_skills.append(skill)
    if "rest" in normalized and "api" in normalized and "REST API" not in mentioned_skills:
        mentioned_skills.append("REST API")
    if mentioned_skills:
        return mentioned_skills, " or " in normalized

    # Job requirements such as teamwork or communication are still classified
    # from direct resume text, but are not treated as technical skill aliases.
    meaningful = [word for word in normalized.split() if len(word) > 2]
    return meaningful, False


def _matches_line(line, terms):
    return [term for term in terms if _contains(line, term)]


def _strength_for(section, line):
    implementation_detail = bool(IMPLEMENTATION_VERBS.search(line))
    if section == "PROFESSIONAL EXPERIENCE":
        return ("Strong" if implementation_detail else "Moderate"), implementation_detail
    if section == "PROJECTS":
        return ("Moderate" if implementation_detail else "Weak"), implementation_detail
    if section in {"EDUCATION", "CERTIFICATION"}:
        return "Moderate", implementation_detail
    if section == "SKILLS":
        return "Weak", implementation_detail
    return "Weak", implementation_detail


def classify_requirement(requirement, resume_text, ai_item=None):
    """Produce an allow-listed, source-aware requirement record."""
    sections = split_resume_sections(resume_text)
    terms, alternatives = _terms_for(requirement)
    section_hits = []
    for section, content in sections.items():
        for line in content.splitlines():
            matched_terms = _matches_line(line, terms)
            if matched_terms:
                section_hits.append((section, line, matched_terms))

    # A direct educational credential should win over generic occurrences of
    # its subject elsewhere (for example, in a project heading).
    if "degree" in _normalize(requirement) or "bachelor" in _normalize(requirement):
        edu_hits = [hit for hit in section_hits if hit[0] == "EDUCATION"]
        if edu_hits:
            section_hits = edu_hits

    # Prefer direct experience/project evidence over a repeated skills-list claim.
    section_hits.sort(key=lambda hit: {
        "PROFESSIONAL EXPERIENCE": 0, "PROJECTS": 1, "EDUCATION": 2,
        "CERTIFICATION": 3, "SKILLS": 4, "SUMMARY": 5, "OTHER": 6,
    }.get(hit[0], 7))

    if not section_hits:
        evidence_type, strength, status = "NONE", "None", "Not Demonstrated"
        evidence = "Not found in the provided resume."
        reasoning = (
            f"No evidence for {requirement} was found in the provided resume. "
            "This does not establish whether the candidate has this capability."
        )
        strengthen = f"If you have this experience, add a specific project or experience example for {requirement}."
    else:
        section, line, matched_terms = section_hits[0]
        evidence_type = SECTION_TYPES.get(section, "INFERRED")
        strength, implementation_detail = _strength_for(section, line)
        covered = len(set(matched_terms)) >= len(set(terms)) if len(terms) > 1 and not alternatives else True
        if evidence_type == "SKILLS LIST" or evidence_type == "INFERRED":
            status = "Partially Demonstrated"
        elif not covered or strength == "Weak":
            status = "Partially Demonstrated"
        else:
            status = "Demonstrated"
        evidence = line[:240]
        if evidence_type == "SKILLS LIST":
            if any(term.lower() == "rest api" for term in terms):
                reasoning = "REST API knowledge is listed in Skills, but endpoint-level implementation evidence was not found in the provided resume."
            elif any(term.lower() in {"sql", "mongodb", "mysql", "postgresql", "redis"} for term in terms):
                reasoning = f"{requirement} is listed as a skill, but database implementation evidence was not found in the provided resume."
            else:
                reasoning = (
                    f"{requirement} is listed in the resume's Skills section, but this alone is not "
                    "implementation evidence."
                )
            strengthen = f"Add the project or work example where you used {requirement}, with your specific contribution."
        elif status == "Demonstrated":
            reasoning = f"The resume provides direct {evidence_type.lower()} evidence for {requirement}."
            strengthen = "Add scope, tools, and a verifiable outcome where available."
        else:
            reasoning = f"The resume contains related evidence in {section.title()}, but it does not fully establish {requirement}."
            strengthen = f"Describe how you applied {requirement}, what you personally built or delivered, and the result."
        if not implementation_detail and evidence_type in {"PROJECT", "PROFESSIONAL EXPERIENCE"}:
            reasoning += " The technology or capability is mentioned, but implementation detail is limited."

    priority = ((ai_item or {}).get("priority") or "Medium").strip().title()
    if priority not in {"Critical", "High", "Medium", "Low"}:
        priority = "Medium"
    requirement_type = (ai_item or {}).get("requirement_type", "Required")
    requirement_type = requirement_type.strip().title() if isinstance(requirement_type, str) else "Required"
    if requirement_type not in {"Required", "Preferred"}:
        requirement_type = "Preferred" if priority == "Low" else "Required"
    return {
        "requirement": (requirement or "Role requirement").strip(),
        "priority": priority,
        "requirement_type": requirement_type,
        "status": status if status in ALLOWED_STATUS else "Not Demonstrated",
        "evidence_strength": strength if strength in ALLOWED_STRENGTH else "None",
        "evidence_type": evidence_type if evidence_type in ALLOWED_EVIDENCE_TYPE else "NONE",
        "resume_evidence": evidence,
        "reasoning": reasoning,
        "why_it_matters": str((ai_item or {}).get("why_it_matters") or "This capability is included as a signal in the supplied job description."),
        "what_would_strengthen": strengthen,
    }


def classify_requirements(ai_requirements, resume_text):
    output = []
    seen = set()
    for item in ai_requirements or []:
        if not isinstance(item, dict):
            continue
        requirement = str(item.get("requirement") or "").strip()
        key = _normalize(requirement)
        if not key or key in seen:
            continue
        seen.add(key)
        output.append(classify_requirement(requirement, resume_text, item))
    return output


def classify_skill_state(skill, requirements):
    relevant = []
    for item in requirements:
        terms, _alternatives = _terms_for(item["requirement"])
        if _normalize(skill) in {_normalize(term) for term in terms} or _normalize(skill) in _normalize(item["requirement"]):
            relevant.append(item)
    if not relevant:
        return "detected"
    if any(item["status"] == "Demonstrated" for item in relevant):
        return "matched"
    if any(item["status"] == "Partially Demonstrated" for item in relevant):
        return "partial"
    return "missing"
