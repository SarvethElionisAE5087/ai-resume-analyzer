"""Manual end-to-end Gemini smoke test; pytest collection never calls the API."""

from ai_matcher import analyze_job_fit

RESUME = """
Arun Kumar

Education:
B.E. Computer Science Engineering

Skills:
Python, JavaScript, HTML, CSS, Flask, Node.js, REST API, SQL, MySQL, MongoDB,
Pandas, NumPy, Scikit-learn, Machine Learning, Git, GitHub

Projects:
AI Resume Analyzer
Built a resume analysis web application using Python and Flask. Implemented
resume PDF processing and backend functionality.

Product Sales Analysis
Performed data analysis using Python, Pandas and NumPy.

Smart Dustbin
Built an IoT-based smart dustbin using ESP32 and sensors.

Certifications:
NPTEL Data Mining
NPTEL Data Structures
"""

JOB_DESCRIPTION = """
We are looking for a Python Backend Developer.

Responsibilities:
- Build and maintain REST APIs.
- Develop backend services using Python and Flask.
- Work with relational and NoSQL databases.
- Write clean and maintainable backend code.
- Collaborate with frontend developers.
- Deploy applications using Docker.
- Work with AWS cloud services.

Requirements:
- Strong Python programming skills.
- Experience building REST APIs.
- Experience with Flask or similar backend frameworks.
- Knowledge of SQL databases.
- Knowledge of MongoDB.
- Experience with Docker and AWS is preferred.
- Understanding of Git and version control.
"""


def main():
    result = analyze_job_fit(RESUME, JOB_DESCRIPTION)
    if not result["success"]:
        print(f"AI matcher failed: {result.get('error_code', 'analysis_failed')}")
        return 1
    analysis = result["analysis"]
    print(f"Candidate level: {analysis['candidate_level']}")
    print(f"Job level: {analysis['job_level']}")
    print("Requirements:")
    for item in analysis["requirements"]:
        print(f"- {item['requirement']} ({item['priority']}) — {item['status']}")
    print("Project relevance:")
    for item in analysis["project_relevance"]:
        print(f"- {item['project']}: {item['relevance']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
