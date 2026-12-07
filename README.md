# Resume Intelligence Assistant (Internal MVP)

A local Streamlit application for creating reusable job openings and evaluating candidate resumes against the saved JD and screening criteria. It is designed as a decision-support tool: it does **not** automatically reject candidates.

## Features

- Create a job opening with RR Number (for example `RR/1159/2026`), project name, job title and JD PDF/DOCX.
- Optionally enter Gating, Important and Negotiable requirements, plus experience expectations.
- If a criteria section is left blank, the app attempts to extract it from the JD. Supplied sections are preserved. Extracted criteria can be reviewed and edited before saving.
- Save job openings and reuse them for future candidate uploads.
- Sign in with administrator or recruiter accounts using securely hashed passwords.
- Keep authenticated sessions active across page refreshes for seven days unless the user signs out.
- Restrict job-opening creation and recruiter-account management to administrators.
- Upload one or multiple candidate resumes against an existing RR Number.
- Attribute every newly uploaded resume to the signed-in administrator or recruiter.
- Analyze resume evidence against each requirement, including evidence status, source location, interpretation, confidence and follow-up.
- Generate candidate-specific recruiter clarification prompts and technical interview questions.
- Store jobs, users and assessments in Supabase PostgreSQL and documents in a
  private Supabase Storage bucket.
- View previous candidates and their saved results by job opening or across all jobs.
- Download a candidate assessment as JSON.

## Requirements

- Python 3.10+
- A Groq or OpenAI API key for LLM-based JD extraction and resume analysis
- A Supabase project with a private Storage bucket named `documents`

## Setup (Windows PowerShell)

```powershell
cd resume_intelligence_assistant
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `.env` and configure the LLM and Supabase values shown in `.env.example`.

Run:

```powershell
streamlit run streamlit_app.py
```

## Setup (macOS / Linux)

```bash
cd resume_intelligence_assistant
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Configure the LLM and Supabase values in `.env`, then run:

```bash
streamlit run streamlit_app.py
```

## Streamlit Community Cloud deployment

In the app's **Settings → Secrets**, configure Supabase, the initial
administrator and the API configuration:

```toml
LLM_PROVIDER = "groq"
GROQ_API_KEY = "your-groq-api-key"

DATABASE_URL = "postgresql://postgres.PROJECT_REF:ENCODED_PASSWORD@POOLER_HOST:5432/postgres"
SUPABASE_URL = "https://PROJECT_REF.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "your-private-service-role-key"
SUPABASE_BUCKET = "documents"

BOOTSTRAP_ADMIN_USERNAME = "admin"
BOOTSTRAP_ADMIN_DISPLAY_NAME = "Administrator"
BOOTSTRAP_ADMIN_PASSWORD = "choose-a-unique-password-of-12-or-more-characters"
```

Reboot the app after saving the secrets. The administrator is created only when
the users table is empty, and the password is stored only as a salted PBKDF2 hash.
After signing in, create recruiter accounts from **Recruiter Accounts**.

The app uses Supabase PostgreSQL and a private Supabase Storage bucket so records
and uploaded documents survive Streamlit Community Cloud redeployments and restarts.

## Typical workflow

1. Open **Create Job Opening**.
2. Enter RR Number, project name and job title; upload the JD as PDF or DOCX.
3. Optionally enter any screening criteria already agreed with the hiring team. Leave any section blank to extract it from the JD.
4. Review and edit the extracted criteria, then save the job opening.
5. Open **Candidate Screening**, select the RR Number and upload candidate resumes.
6. Review the evidence-based assessment and generated questions.
7. Open a candidate's **View details** action to retrieve an earlier assessment.

Administrators can create recruiter accounts from **Recruiter Accounts**. Recruiters can
view jobs, upload and screen candidates, and open candidate details, but cannot create
job openings or manage users.

## Storage

- Supabase PostgreSQL stores users, hashed authentication sessions, jobs,
  candidates, uploader attribution and assessment JSON.
- A private Supabase Storage bucket stores JD files and candidate resumes under
  the `jds/` and `resumes/` prefixes.
- `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and
  `SUPABASE_BUCKET` must be configured in `.env` locally and in Streamlit Secrets.

## Important limitations of this MVP

- PDF and DOCX are supported. Legacy `.doc` files must be converted to `.docx`.
- Scanned/image-only PDFs are not OCR-processed. The app will report when it cannot extract readable text.
- The app is designed for local/internal POC use. It includes local login and role-based
  access, but does not yet include password reset, full audit logging, encryption-at-rest,
  centralized retention controls or multi-user synchronization safeguards for a scaled deployment.
- Resume content is sent to the configured LLM API for analysis. Use only resumes you are authorized to process and follow your organization's privacy, security, retention and vendor-approval requirements. Do not use real candidate data until the appropriate approval is in place.
- The LLM can make mistakes. Review the extracted JD criteria and candidate reports. Evidence confidence is not a prediction of candidate performance.
- A missing resume keyword is never treated as proof that a candidate lacks the skill. The system provides screening guidance only; humans make all progression and hiring decisions.
- The offline JD extraction fallback is heuristic, not semantic AI. Configure the API key and review criteria for meaningful extraction.

## Suggested next improvements after the POC

1. Add password reset, forced first-login password changes and richer audit logging.
2. Add OCR for scanned resumes.
3. Add editable recruiter-call notes and reassessment from call transcripts.
4. Add CSV/Excel export and a batch comparison view.
5. Add an evaluation set of historical resumes and measure false-rejection risk before wider use.
6. Add configurable retention/deletion and audit trails.
