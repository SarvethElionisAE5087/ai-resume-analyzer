"""Deterministic resume text helpers, including section-aware skill evidence."""

import re


def extract_email(text):
    pattern = r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"

    match = re.search(pattern, text)

    if match:
        return match.group()

    return "Not found"


def extract_phone(text):
    pattern = r"(?:\+91[\s-]?)?[6-9]\d{9}"

    match = re.search(pattern, text)

    if match:
        return match.group()

    return "Not found"


def extract_name(text):
    lines = text.split("\n")

    for line in lines[:10]:
        line = line.strip()

        if line and len(line.split()) <= 4:
            if not any(char.isdigit() for char in line):
                return line

    return "Not found"


SKILLS_DATABASE = [
        "Python",
        "Java",
        "JavaScript",
        "C++",
        "C",
        "HTML",
        "CSS",
        "React",
        "Node.js",
        "Flask",
        "Django",
        "REST API",
        "SQL",
        "MongoDB",
        "MySQL",
        "PostgreSQL",
        "Git",
        "GitHub",
        "Docker",
        "AWS",
        "Machine Learning",
        "Deep Learning",
        "TensorFlow",
        "PyTorch",
        "Pandas",
        "NumPy",
        "Scikit-learn",
        "Pytest",
        "SQLAlchemy",
        "Redis",
        "Kubernetes",
        "Linux",
        "Java Spring",
        "FastAPI",
        "Azure",
        "GCP",
        "CI/CD",
    ]

SKILL_CATEGORIES = {
    "Languages": {"Python", "Java", "JavaScript", "C++", "C"},
    "Backend": {"Flask", "Django", "FastAPI", "Node.js", "Java Spring", "REST API"},
    "Web": {"HTML", "CSS", "React"},
    "Databases": {"SQL", "MongoDB", "MySQL", "PostgreSQL", "SQLAlchemy", "Redis"},
    "Data & AI": {"Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Pandas", "NumPy", "Scikit-learn"},
    "Cloud": {"AWS", "Azure", "GCP"},
    "DevOps": {"Docker", "Kubernetes", "CI/CD", "Linux"},
    "Tools": {"Git", "GitHub", "Pytest"},
}

SECTION_ALIASES = {
    "SKILLS": "SKILLS", "TECHNICAL SKILLS": "SKILLS", "CORE SKILLS": "SKILLS",
    "TECHNOLOGIES": "SKILLS", "TECH STACK": "SKILLS", "TECHNICAL SKILLS AND TOOLS": "SKILLS",
    "PROJECTS": "PROJECTS", "PERSONAL PROJECTS": "PROJECTS", "ACADEMIC PROJECTS": "PROJECTS",
    "WORK EXPERIENCE": "PROFESSIONAL EXPERIENCE", "PROFESSIONAL EXPERIENCE": "PROFESSIONAL EXPERIENCE",
    "EXPERIENCE": "PROFESSIONAL EXPERIENCE", "EMPLOYMENT": "PROFESSIONAL EXPERIENCE",
    "INTERNSHIP": "PROFESSIONAL EXPERIENCE", "INTERNSHIPS": "PROFESSIONAL EXPERIENCE",
    "EDUCATION": "EDUCATION", "ACADEMIC BACKGROUND": "EDUCATION", "QUALIFICATION": "EDUCATION",
    "CERTIFICATIONS": "CERTIFICATION", "CERTIFICATES": "CERTIFICATION", "LICENSES AND CERTIFICATIONS": "CERTIFICATION",
    "SUMMARY": "SUMMARY", "PROFILE": "SUMMARY", "OBJECTIVE": "SUMMARY", "ABOUT": "SUMMARY",
}

IMPLEMENTATION_VERBS = re.compile(
    r"\b(built|implemented|developed|designed|deployed|created|integrated|tested|"
    r"maintained|optimized|engineered|configured|automated|led|delivered|used)\b",
    re.IGNORECASE,
)


def _skill_pattern(skill):
    if skill == "REST API":
        return re.compile(r"(?<!\w)(?:REST(?:ful)?\s*API(?:s)?)(?!\w)", re.IGNORECASE)
    return re.compile(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", re.IGNORECASE)


def split_resume_sections(text):
    """Split text under recognizable headings while retaining unheaded text."""
    sections = {"OTHER": []}
    current = "OTHER"
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        candidate = re.sub(r"\s+", " ", line.rstrip(": ")).strip().upper()
        section = SECTION_ALIASES.get(candidate)
        inline = None
        if not section:
            match = re.match(r"^([A-Za-z &/]+)\s*:\s*(.*)$", line)
            if match:
                section = SECTION_ALIASES.get(re.sub(r"\s+", " ", match.group(1)).strip().upper())
                inline = match.group(2).strip()
        if section:
            current = section
            sections.setdefault(current, [])
            if inline:
                sections[current].append(inline)
            continue
        sections.setdefault(current, []).append(line)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def skill_category(skill):
    return next((name for name, members in SKILL_CATEGORIES.items() if skill in members), "Tools")


def extract_skill_evidence(text):
    """Return detected skills with section and short source-line evidence."""
    sections = split_resume_sections(text)
    found = {}
    for skill in SKILLS_DATABASE:
        pattern = _skill_pattern(skill)
        occurrences = []
        for section, content in sections.items():
            for line in content.splitlines():
                if pattern.search(line):
                    occurrences.append({
                        "section": section,
                        "evidence": line[:240],
                        "has_implementation_detail": bool(IMPLEMENTATION_VERBS.search(line)),
                    })
                    break
        if occurrences:
            found[skill] = {
                "skill": skill,
                "category": skill_category(skill),
                "occurrences": occurrences,
            }
    return found


def extract_skills(text):
    """Keep the original list API; all resume sections are searched."""
    return list(extract_skill_evidence(text))


if __name__ == "__main__":

    sample_text = """
    ARJUN KUMAR

    Email: arjun.kumar@example.com
    Phone: 9876543210

    Skills:
    Python, Java, C++, JavaScript, HTML, CSS,
    Flask, Node.js, REST API, SQL, GitHub,
    Machine Learning, Pandas, NumPy

    Communication
    """

    print("Name:", extract_name(sample_text))
    print("Email:", extract_email(sample_text))
    print("Phone:", extract_phone(sample_text))
    print("Skills:", extract_skills(sample_text))
