# ASTRA operations guide

Setup, configuration, usage policy, reliability, security and deployment details. The project overview is in the [README](../README.md).

## About

ASTRA compares a PDF resume with one job description, traces requirements to
resume evidence, and provides a transparent fit score and practical next steps.
It uses Flask/Jinja, vanilla JavaScript/CSS, SQLite, PyMuPDF and Google GenAI.

## Local setup (PowerShell, Python 3.12+)

```powershell
Set-Location ai-resume-analyzer
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
# Only when .env does not already exist:
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Put the generated value in `SECRET_KEY` in your local `.env`. Add your own
`GEMINI_API_KEY`; keep `.env` private. Existing `.env` is never overwritten.

```dotenv
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-3.6-flash
GEMINI_TIMEOUT_MS=45000
GEMINI_MAX_ATTEMPTS=3
SECRET_KEY=your_generated_secret_at_least_32_characters
ASTRA_ENV=development
COOKIE_SECURE=0
FLASK_DEBUG=0
```

In development only, a missing secret creates a persistent, ignored
`instance/.secret_key`. Production requires an explicit secret of at least 32
characters. Keep the key stable across workers and restarts. Rotating it expires
signed upload forms and changes input deduplication hashes; account usage remains.

## Database and initial administrator

```powershell
.\venv\Scripts\python.exe -m flask --app app init-db
```

The default file is `database/astra.sqlite3`. Override it with
`ASTRA_DATABASE_PATH`. Startup applies transactional, versioned, additive
migrations and enables foreign keys and WAL. A one-time SQLite backup is saved
as `database/astra.sqlite3.pre-saas.bak` before the first upgrade. Protect the
backup like the database. Always take a fresh backup before subsequent upgrades.

Old reports without an owner are preserved and hidden from all user-facing
report endpoints. Admins see their metadata and can delete them. They are never
automatically assigned to the first registrant or administrator. To recover a
legacy report, a database operator must verify its owner before assigning it.

Set `ADMIN_EMAIL`, `ADMIN_PASSWORD` (12–128 characters) and optionally `ADMIN_NAME`
in `.env`, then run:

```powershell
.\venv\Scripts\python.exe -m flask --app app init-admin
```

This is an explicit command, not a default account created on startup. It hashes
the password with Werkzeug scrypt, refuses duplicate email addresses and never
prints the password. Remove `ADMIN_PASSWORD` from `.env` after setup. An existing
admin can grant another account the admin role. The command also provides an
operator-controlled recovery path by creating a new administrator with a new email.

## Run

```powershell
# Local development at http://127.0.0.1:5000
.\venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000

# Windows-compatible WSGI server at http://127.0.0.1:5050
.\venv\Scripts\waitress-serve.exe --listen=127.0.0.1:5050 app:app
```

Create a normal account at `/register`. Login opens `/dashboard`. Administrators
see `/admin`; normal users receive 403 there. Logout is a CSRF-protected POST.

## Usage policy and duplicate protection

- Free accounts receive **two successful lifetime analyses** by default.
- The limit is stored in `app_settings`, configurable at `/admin/settings`.
- A transaction reserves a slot **before any Gemini request**. Used plus reserved
  slots cannot exceed the limit, including concurrent requests across workers.
- Each form carries a signed, account-bound request ID. A keyed hash of the
  extracted resume text, job description, title and company also detects repeated
  input within that account. Another account cannot retrieve the cached report.
- Replaying a completed request or resubmitting the same input opens its existing
  report without another model call or charge. A running duplicate returns 409.
- Failed validation, parsing, primary AI analysis or database persistence does not
  consume usage. Failures release the reservation. A retry receives a fresh lease.
- The primary job-fit report is a complete analysis. If the optional second
  resume-quality review fails, the valid primary report is saved and **one** slot
  is consumed. The quality section explicitly reports its unavailability.
- Report, child rows, usage record, lifetime counter and reservation completion
  are committed together. Repeated completion and expired workers are rejected.
- Reservations expire after 15 minutes if a worker dies. Reclamation happens at
  the next reservation; the UI excludes expired reservations from remaining usage.
- Deletion removes report data and its evidence collections. The accounting row
  remains with a null report reference, and lifetime usage is unchanged. Duplicate
  requests for a deleted report do not restore or charge it again.
- Existing reservations retain their allowance if an admin lowers the limit.
  Disabling an account revokes sessions and cancels its pending reservations.
- Premium access is unlimited and can be assigned manually when enabled. Disabling
  manual premium assignments preserves existing premium accounts. **No checkout,
  payment collection, subscription billing or promised paid service is provided.**

## Analysis flow and reliability

`POST /upload` authenticates the user, validates CSRF and PDF size/signature, saves
the PDF under a random safe filename, and extracts text. PyMuPDF rejects encrypted,
empty, unreadable, excessively long (>30 pages or 100,000 text characters), and
nearly textless files. PDFs are limited to 10 MiB. Job descriptions are required
and limited to 12,000 characters.

`services/analysis_service.py` preserves the existing two-stage flow:

1. `ai_matcher.py` asks Gemini for role requirements and qualitative fit.
2. `ai_analyzer.py` asks for resume-quality and improvement feedback.
3. `utils/evidence.py` checks section-aware resume evidence.
4. `services/scoring_service.py` calculates the explainable weighted fit score.
5. The report and accounting are saved atomically and the user is redirected.

The existing JSON fields remain: `candidate_level`, `job_level`, `overall_fit`,
`requirements`, `strong_matches`, `partial_matches`, `critical_gaps`,
`project_relevance`, `recommendations`, and `final_recommendation`. Added display
metrics derive from saved data. Unavailable categories are shown as not rated.
Missing resume evidence is not presented as proof that a candidate lacks a skill.

`gemini_utils.py` owns the model constant. The default stays `gemini-3.6-flash`.
Responses are checked for JSON shape, required fields, enums and safe collection/
text sizes. Empty or invalid primary results are never converted into fabricated
reports. The SDK's automatic retries are disabled so retries are bounded here.
Transient 500/502/503/504 and connection failures retry at most three attempts,
with 1- and 2-second backoff. Timeouts and invalid responses are not retried.
429/resource exhaustion is classified separately and **never retried**. Timeout
is configurable from 1 to 60 seconds per request, and attempts from 1 to 3.

The loader is intentionally indeterminate: the synchronous backend does not
stream stages or percentages. Browser submission guards and server-side request
deduplication prevent accidental duplicate work.

## Accounts, privacy and deployment

- Database sessions use random opaque cookies; only hashes of those IDs are stored
  as lookup keys. Sessions expire after 12 hours. Login rotates session IDs.
- Logout, role changes and account deactivation revoke sessions. Changing email or
  password requires the current password and revokes other sessions.
- CSRF covers all mutations. Email/name/password input is validated server-side.
  Passwords use Werkzeug scrypt. Auth/profile attempts are limited in SQLite to
  20 per endpoint/IP per 15 minutes, across workers; proxy headers are not trusted.
- Protected queries require the user's ID. Admin pages show report metadata only,
  not private evidence. Self-removal of admin access and removal of the last active
  admin are blocked inside the transaction. Administrative changes are audited.
- Security headers include a restricted script policy, frame denial, no-sniff,
  same-origin referrer policy, and no-store on dynamic pages.
- New PDFs are removed in a `finally` block, including failure paths. Structured
  evidence excerpts, filename, optional supplied candidate name, target role,
  company, job description and report remain until deleted. Entire extracted
  resume text is not separately stored. Resume text and the job description are
  sent to Google Gemini; evaluate Google's data terms for your deployment.
- Historical files already present in `uploads/` were preserved. Hard process
  termination can leave a temporary PDF. An operator should remove stale files
  during a maintenance window, after ensuring no analyses are running.
- Sessions and expired authentication-limit rows are pruned during normal use.
  Failed attempt records and audit events persist for diagnosis. Plan a retention
  policy before operating a long-lived public service.
- Exports are generated in memory from the owner's report, using PyMuPDF; private
  PDFs are never written to a public static directory.

For deployment set `ASTRA_ENV=production`, a strong `SECRET_KEY`, `COOKIE_SECURE=1`,
and `FLASK_DEBUG=0`. Serve Waitress behind HTTPS, configure upstream request-size
and connection limits, protect the database/backup/upload directories with OS
permissions, and allow sufficient proxy timeout for the two bounded AI stages
(up to about six minutes with maximum settings). Use a persistent local disk,
regular tested backups, and monitoring. Do not expose the Flask debugger.

SQLite is appropriate for a small, single-host installation. All workers must
share the same database and secret. AI calls currently hold a request worker;
larger deployments should introduce a job queue and move repositories/migrations
to PostgreSQL. A network-shared SQLite file or multiple independent database copies
is not supported. There is no email verification, password-reset email, MFA, OCR,
payment integration or automatic production deployment in this version.

## Project map

```text
app.py                     Existing analysis/report routes, startup and CLI
auth.py                    Authentication, profile, CSRF and security middleware
admin.py                   Protected administration routes
config.py                  Environment and cookie configuration
models/analysis.py         Reports, owned queries, leases and atomic completion
models/accounts.py         Accounts and usage summaries
models/administration.py    Administrative queries, safe changes and audit
models/migrations.py        Versioned schema upgrades and pre-upgrade backup
utils/sessions.py           Revocable SQLite sessions
utils/validation.py         Upload and job-description validation
utils/evidence.py           Existing evidence classifier
services/analysis_service.py Existing AI orchestration and enrichment
services/scoring_service.py Existing deterministic scoring
services/resume_service.py  Bounded PDF extraction
services/report_service.py  Safe view defaults and derived report metrics
services/export_service.py  In-memory branded PDF exports
ai_matcher.py / ai_analyzer.py / gemini_utils.py  Existing Gemini integration
templates/                 Landing, accounts, dashboards, history, report views
static/css/product.css     Responsive typography and SaaS surfaces
static/js/product.js       Navigation, filters, confirmations, checklist, print
tests/                     Unit/integration/concurrency and browser verification
```

The original CSS, theme switch, report section navigation, evidence views,
comparison feature, score ring and restrained entrance animations are retained.
Unused legacy `static/style.css` remains available but is not loaded.

## Checks

```powershell
.\venv\Scripts\python.exe -m pytest -q
.\venv\Scripts\python.exe -m compileall -q app.py auth.py admin.py config.py models services utils
.\venv\Scripts\python.exe -m pip check
Invoke-RestMethod http://127.0.0.1:5050/health
```

Tests use isolated SQLite files, real sessions and CSRF, and mocked AI calls.
They do not consume Gemini quota. For an optional **live**, single-request model
smoke check (consumes API quota):

```powershell
.\venv\Scripts\python.exe model_test.py
```

Browser checks use an already installed Playwright package and Microsoft Edge.
They run against `tests/browser_server.py`, an isolated test database and an
explicit AI fixture; **never deploy that server**. Set `ASTRA_BROWSER_ADMIN_PASSWORD`
to a test passphrase, run the fixture server, generate
`tests/browser-artifacts/resume.pdf` with `tests.test_routes.make_pdf()`, and run
`node tests/browser_check.cjs`. `ASTRA_PLAYWRIGHT_PATH` can point to an existing
Playwright installation. No browser infrastructure is installed by this project.

## Troubleshooting

- **Form expired:** reload, reselect the PDF and submit again. CSRF and signed
  upload tokens intentionally reject stale forms.
- **AI quota reached:** wait for the API quota to reset. Failed primary requests
  do not use an account slot. Changing browsers cannot reset either quota.
- **AI unavailable:** inspect sanitized server error codes and check the provider
  status. Do not automatically switch models or retry indefinitely.
- **Scanned or locked PDF:** export selectable text to an unlocked PDF. OCR is not
  included.
- **Database unavailable:** verify path, write permissions and free disk space.
  `/health` returns 503 if the database cannot be accessed.
- **Cookie/login problems on localhost:** use `COOKIE_SECURE=0` for local HTTP;
  use HTTPS and `COOKIE_SECURE=1` in production.
- **No admin link:** create the first admin with `init-admin`, then sign in to that
  account. Registration never allows choosing an administrative role.

See [`IMPLEMENTATION.md`](../IMPLEMENTATION.md) for the audit, verification evidence and remaining limits.
