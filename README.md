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
- Store uploaded resumes and candidate assessments locally in SQLite-backed records.
- View previous candidates and their saved results by job opening or across all jobs.
- Download a candidate assessment as JSON.

## Requirements

- Python 3.10+
- An OpenAI API key for LLM-based JD extraction and resume analysis

## Setup (Windows PowerShell)

```powershell
cd resume_intelligence_assistant
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `.env` and set `OPENAI_API_KEY`. You can change `OPENAI_MODEL` if your account has access to another compatible model.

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

Add your API key to `.env`, then run:

```bash
streamlit run streamlit_app.py
```

## Streamlit Community Cloud deployment

The SQLite database is not committed to Git, so a new cloud deployment starts
without local user accounts. In the app's **Settings → Secrets**, configure the
initial administrator alongside the API configuration:

```toml
LLM_PROVIDER = "groq"
GROQ_API_KEY = "your-groq-api-key"

BOOTSTRAP_ADMIN_USERNAME = "admin"
BOOTSTRAP_ADMIN_DISPLAY_NAME = "Administrator"
BOOTSTRAP_ADMIN_PASSWORD = "choose-a-unique-password-of-12-or-more-characters"
```

Reboot the app after saving the secrets. The administrator is created only when
the users table is empty, and the password is stored only as a salted PBKDF2 hash.
After signing in, create recruiter accounts from **Recruiter Accounts**.

Because Community Cloud's local filesystem is not durable storage, SQLite data
can be lost when the app is redeployed or restarted. Use a managed database and
durable object storage before relying on this deployment for production data.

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

- SQLite database: `data/resume_screening.db` (users, roles, password hashes,
  hashed authentication sessions, jobs, candidates, uploader attribution and assessment JSON)
- JD files: `data/uploads/jds/`
- Candidate resumes: `data/uploads/resumes/`

Back up the `data/` folder to preserve job openings, uploaded documents and results. Do not delete or share the database independently of its corresponding uploaded files.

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
