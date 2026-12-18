import re


def extract_job_skills(job_description):

    skills_database = [
        "Python",
        "Java",
        "JavaScript",
        "C",
        "C++",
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
        "Scikit-learn"
    ]

    found_skills = []

    for skill in skills_database:

        pattern = r"\b" + re.escape(skill) + r"\b"

        if re.search(pattern, job_description, re.IGNORECASE):
            found_skills.append(skill)

    return found_skills
