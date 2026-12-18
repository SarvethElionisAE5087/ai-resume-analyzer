# ASTRA — AI Resume Analyzer

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![PyMuPDF](https://img.shields.io/badge/PyMuPDF-1.28-2E7D32)
![Gemini API](https://img.shields.io/badge/Gemini_API-8E75B2?logo=googlegemini&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow)

**Upload a PDF resume and a job description. ASTRA extracts the resume text, checks each job requirement against evidence in the resume, and gives an explainable fit score with a practical action plan.**

![ASTRA analysis overview: a 65/100 match score with the role-alignment breakdown](docs/screenshots/report-overview.png)

<sub>Screenshot from the automated browser check, using test data only.</sub>

## Features

- **Reliable PDF text extraction.** PyMuPDF reads PDFs up to 10 MiB and 30 pages. Encrypted, empty, scanned or unreadable files are rejected with a clear message instead of a guessed result.
- **Section-aware skill detection.** The resume is split into sections (skills, projects, experience, education and more). 37 skills in 8 categories are matched by pattern, and each match keeps its section and source line. Lines that describe real implementation work are flagged.
- **AI requirement analysis.** Google Gemini reads the job description, lists the role's requirements with their priority, and reviews the resume's quality. Responses are validated against a strict schema, so a failed or malformed answer never becomes a made-up report.
- **Evidence map.** Each requirement is marked Demonstrated, Partially demonstrated or Not demonstrated, with its strength and the resume lines that support it. Missing evidence is never presented as proof that a candidate lacks a skill.
- **Explainable score.** A weighted, deterministic score out of 100 shows how each component contributed (see [How scoring works](#how-scoring-works)).
- **Full report.** Pages for requirements, skills, projects, gaps, an action plan, resume quality and the evidence map, plus a PDF export, report history and a side-by-side comparison of two analyses.
- **Accounts and administration.** Registration and login, revocable sessions, CSRF protection, scrypt password hashing and rate limits. An admin panel sets the per-account analysis limit and keeps an audit log.

<img src="docs/screenshots/upload-mobile.png" alt="ASTRA upload screen on a phone" width="260" align="right">

## How it works

```mermaid
flowchart LR
    PDF["PDF resume"] --> Extract["Text extraction<br/>PyMuPDF"]
    JD["Job description"] --> Match
    Extract --> Skills["Skill detection<br/>resume_parser.py"]
    Extract --> Match["Requirement analysis<br/>Gemini · ai_matcher.py"]
    Extract --> Quality["Resume-quality review<br/>Gemini · ai_analyzer.py"]
    Match --> Evidence["Evidence check<br/>utils/evidence.py"]
    Skills --> Evidence
    Evidence --> Score["Weighted score<br/>scoring_service.py"]
    Quality --> Report
    Score --> Report["Report saved<br/>SQLite"]
```

1. **Extract** the text from the uploaded PDF (`services/resume_service.py`). The PDF itself is deleted after the analysis.
2. **Detect skills** in each resume section, with the source line as evidence (`resume_parser.py`).
3. **Analyse the role** with Gemini: its requirements and priorities, then a separate resume-quality review (`ai_matcher.py`, `ai_analyzer.py`).
4. **Check the evidence** for each requirement in the resume text (`utils/evidence.py`).
5. **Score and save** the report, together with the usage accounting, in one database transaction (`services/scoring_service.py`).

<br clear="right">

## How scoring works

Each requirement earns a value from its evidence, from 1.0 (demonstrated, strong) down to 0 (not demonstrated). Requirements are weighted by priority: Critical ×3, High ×2, Medium ×1 and Low ×0.5. The values are then combined into six components:

| Component | Weight |
|---|---:|
| Core requirements | 45% |
| Technical evidence | 22% |
| Project relevance | 15% |
| Education alignment | 7% |
| Experience alignment | 7% |
| Preferred skills | 4% |

A component with nothing to rate is shown as "Not rated", and the other weights are rescaled. A missing section therefore doesn't count as zero. The score is an evidence estimate, not a prediction of a hiring decision.

## Run it locally

You need Python 3.12 and a [Gemini API key](https://aistudio.google.com/apikey).

```powershell
git clone https://github.com/SarvethElionisAE5087/ai-resume-analyzer.git
cd ai-resume-analyzer
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

In `.env`:

- Set `SECRET_KEY` to the value that last command printed.
- Set `GEMINI_API_KEY` to your own key.
- Keep `.env` private. It is in `.gitignore`.

Then create the database and start the app:

```powershell
.\venv\Scripts\python.exe -m flask --app app init-db
.\venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000
```

Open http://127.0.0.1:5000, create an account at `/register`, and upload a resume. To create an administrator, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `.env` and run `python -m flask --app app init-admin`.

## Tests

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

56 tests cover parsing, scoring, validation, Gemini error handling, routes, accounts and usage limits, and concurrency. They use isolated SQLite databases and mocked AI calls, so they use no Gemini quota.

## Project structure

```text
app.py                  Analysis and report routes, startup and CLI commands
auth.py, admin.py       Accounts, sessions, CSRF, security headers and the admin panel
resume_parser.py        Section splitting and skill detection
ai_matcher.py           Gemini: role requirements and qualitative fit
ai_analyzer.py          Gemini: resume-quality review
gemini_utils.py         Gemini client, response validation and bounded retries
services/               PDF extraction, analysis orchestration, scoring, reports and PDF export
models/                 SQLite models, versioned migrations, usage accounting and audit
utils/                  Evidence classification, sessions and input validation
templates/, static/     Jinja templates, CSS and vanilla JavaScript
tests/                  pytest suite and the Playwright browser check
```

[`docs/OPERATIONS.md`](docs/OPERATIONS.md) covers configuration, the usage policy, reliability, security and deployment. [`IMPLEMENTATION.md`](IMPLEMENTATION.md) records the audit and verification notes.

## Limitations

- Scanned PDFs need OCR, which is not included. Export a PDF with selectable text instead.
- Resume text and the job description are sent to Google Gemini. Check Google's data terms before using it with real resumes.
- SQLite suits a small, single-host installation. There is no email verification, password reset or payment integration.

## Author

**Mugesh M**: B.E. Computer Science and Engineering, Sathyabama Institute of Science and Technology.

## License

[MIT](LICENSE) © 2026 Mugesh M
