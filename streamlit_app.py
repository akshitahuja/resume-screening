import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import streamlit as st

from app.auth import (
    generate_session_token, hash_password, hash_session_token, verify_password,
)
from app.config import (
    BOOTSTRAP_ADMIN_DISPLAY_NAME,
    BOOTSTRAP_ADMIN_PASSWORD,
    BOOTSTRAP_ADMIN_USERNAME,
    OPENAI_API_KEY,
    GROQ_API_KEY,
    JD_UPLOAD_DIR,
    RESUME_UPLOAD_DIR,
)
from app.db import (
    init_db, bootstrap_admin, create_job, list_jobs, get_job, create_candidate, list_candidates,
    get_candidate, save_assessment, update_candidate_name, create_user,
    create_auth_session, get_user_by_session_hash, get_user_by_username,
    list_users, revoke_auth_session,
)
from app.documents import extract_document_text, safe_filename
from app.ai_service import extract_jd_requirements, analyze_resume

st.set_page_config(page_title="Resume Intelligence Assistant", page_icon="🧭", layout="wide")
init_db()
bootstrap_admin(
    BOOTSTRAP_ADMIN_USERNAME,
    BOOTSTRAP_ADMIN_DISPLAY_NAME,
    BOOTSTRAP_ADMIN_PASSWORD,
)

st.markdown("""
<style>
    .block-container {padding-top: 1.7rem; padding-bottom: 2.5rem; max-width: 1400px;}
    div[data-testid="stMetric"] {background: rgba(128,128,128,.07); padding: 14px; border-radius: 10px;}
    .small-muted {color: #808080; font-size: .86rem;}
</style>
""", unsafe_allow_html=True)


PAGE_ROUTES = {}
SESSION_LIFETIME_DAYS = 7


def navigate(page: str, **state) -> None:
    """Switch to a registered multipage route while preserving selected records."""
    st.session_state.update(state)
    query_params = {}
    auth_token = st.session_state.get("auth_token")
    if auth_token:
        query_params["auth"] = auth_token
    if page == "Candidate History" and state.get("selected_candidate_id") is not None:
        query_params["candidate"] = str(state["selected_candidate_id"])
    st.switch_page(
        PAGE_ROUTES.get(page, PAGE_ROUTES["Dashboard"]),
        query_params=query_params,
    )


def screening_status(candidate: dict) -> str:
    assessment = candidate.get("assessment") or {}
    return assessment.get("screening_guidance") or "Not analyzed"


def current_user() -> dict | None:
    return st.session_state.get("auth_user")


def user_session_payload(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user["role"],
    }


def restore_authentication() -> None:
    if current_user() or st.session_state.get("auth_restore_disabled"):
        return
    token = st.query_params.get("auth")
    if not isinstance(token, str) or not token:
        return
    token_hash = hash_session_token(token)
    user = get_user_by_session_hash(token_hash)
    if user:
        st.session_state.auth_user = user_session_payload(user)
        st.session_state.auth_session_hash = token_hash
        st.session_state.auth_token = token


def require_admin() -> bool:
    user = current_user()
    if not user or user.get("role") != "admin":
        st.error("Administrator access is required for this page.")
        return False
    return True


def uploader_name(candidate: dict) -> str:
    return candidate.get("uploaded_by_display_name") or "Legacy import"


def resolve_upload(stored_path: str, upload_dir: Path) -> Path | None:
    """Resolve uploads created in this workspace or moved here with an older database."""
    path = Path(stored_path)
    if path.is_file():
        return path
    relocated = upload_dir / path.name
    return relocated if relocated.is_file() else None


def file_mime(path: Path | None) -> str:
    if path and path.suffix.lower() == ".pdf":
        return "application/pdf"
    if path and path.suffix.lower() == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return "application/octet-stream"


def document_download(label: str, stored_path: str, upload_dir: Path, filename: str, key: str) -> None:
    path = resolve_upload(stored_path, upload_dir)
    st.download_button(
        label,
        data=path.read_bytes() if path else b"",
        file_name=filename,
        mime=file_mime(path),
        key=key,
        disabled=path is None,
        help=None if path else "The original uploaded file could not be found.",
        width="stretch",
    )


def lines_to_list(value: str) -> list[str]:
    return [line.strip().lstrip("•-* ").strip() for line in value.splitlines() if line.strip()]


def list_to_lines(value) -> str:
    if not value:
        return ""
    lines = []
    for item in value:
        if isinstance(item, dict):
            requirement = item.get("requirement", "")
            rationale = item.get("rationale", "")
            lines.append(f"{requirement} — {rationale}" if rationale else requirement)
        else:
            lines.append(str(item))
    return "\n".join(lines)


def save_upload(uploaded_file, folder: Path, prefix: str) -> Path:
    safe = safe_filename(uploaded_file.name)
    path = folder / f"{prefix}_{uuid.uuid4().hex[:10]}_{safe}"
    path.write_bytes(uploaded_file.getvalue())
    return path


def guidance_badge(value: str):
    if "Ready" in (value or ""):
        st.success(f"✅ {value}")
    elif "Potential mismatch" in (value or ""):
        st.warning(f"⚠️ {value}")
    elif value == "Not analyzed":
        st.info("⏳ Not analyzed")
    else:
        st.info(f"🔎 {value or 'Needs recruiter clarification'}")


def evidence_status_with_icon(value: str) -> str:
    if value == "Evidence found":
        return f"✅ {value}"
    if value == "Partial evidence":
        return f"🟡 {value}"
    if value == "Potential contradiction":
        return f"⚠️ {value}"
    return f"🔎 {value or 'Not established from resume'}"


def confidence_with_icon(value: str) -> str:
    return {
        "High": "🟢 High",
        "Medium": "🟡 Medium",
        "Low": "🔴 Low",
    }.get(value, value or "—")


def render_assessment(assessment: dict):
    st.subheader("Screening assessment")
    guidance_badge(assessment.get("screening_guidance", "Needs recruiter clarification"))
    if assessment.get("guidance_rationale"):
        st.write(assessment["guidance_rationale"])
    if assessment.get("executive_summary"):
        st.markdown("**Executive summary**")
        st.write(assessment["executive_summary"])

    st.markdown("### Requirement-by-requirement evidence")
    assessments = assessment.get("requirement_assessments", [])
    if assessments:
        rows = []
        for item in assessments:
            rows.append({
                "Requirement": item.get("requirement", ""),
                "Category": item.get("category", ""),
                "Evidence status": evidence_status_with_icon(item.get("status", "")),
                "Confidence in evidence": confidence_with_icon(item.get("confidence", "")),
                "Evidence": item.get("evidence", ""),
                "Source": item.get("source_location", ""),
                "Interpretation": item.get("interpretation", ""),
                "Follow-up": item.get("follow_up", ""),
            })
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.caption("No requirement assessments were returned.")

    with st.expander("Project experience and personal contribution", expanded=False):
        for idx, item in enumerate(assessment.get("project_evidence", []), start=1):
            st.markdown(f"**{idx}. {item.get('project') or 'Project'}**")
            for label, key in [("Problem/context", "problem_or_context"), ("Candidate contribution", "candidate_contribution"),
                               ("Implementation details", "implementation_details"), ("Technologies", "technologies"),
                               ("Ownership evidence", "ownership_evidence")]:
                if item.get(key):
                    st.markdown(f"**{label}:** {item[key]}")
            if item.get("uncertainties"):
                st.markdown("**Uncertainties:** " + "; ".join(item["uncertainties"]))

    st.markdown("### Potential inconsistencies to verify")
    issues = assessment.get("potential_inconsistencies", [])
    if issues:
        for issue in issues:
            with st.expander(f"{issue.get('severity','Review')} – {issue.get('claim','Claim to verify')}"):
                st.write(issue.get("observation", ""))
                if issue.get("verification_question"):
                    st.markdown(f"**Verification question:** {issue['verification_question']}")
    else:
        st.caption("No specific inconsistencies were identified. This is not proof that every claim is accurate.")

    st.markdown("### Recruiter clarification")
    for question in assessment.get("clarifications", []):
        st.markdown(f"- {question}")

    st.markdown("### Candidate-specific screening questions")
    questions = assessment.get("screening_questions", [])
    if questions:
        for idx, item in enumerate(questions, start=1):
            with st.expander(f"{idx}. {item.get('question','Screening question')}", expanded=idx <= 3):
                if item.get("why_ask"):
                    st.markdown(f"**Why ask:** {item['why_ask']}")
                if item.get("what_a_strong_answer_should_cover"):
                    st.markdown(f"**What a strong answer should cover:** {item['what_a_strong_answer_should_cover']}")
                if item.get("related_requirement"):
                    st.caption(f"Related requirement: {item['related_requirement']}")
    handover = assessment.get("technical_handover", [])
    if handover:
        st.markdown("### 🧑‍💻 Technical interviewer handover")
        for item in handover:
            st.markdown(f"- {item}")
    if assessment.get("limitations"):
        with st.expander("Analysis limitations"):
            for item in assessment["limitations"]:
                st.markdown(f"- {item}")


def page_dashboard():
    st.title("Resume Intelligence Assistant")
    st.caption("Internal, evidence-based candidate pre-screening. Human review remains in control.")
    jobs = list_jobs()
    candidates = list_candidates()
    analyzed = sum(1 for c in candidates if c["assessment"])
    col1, col2, col3 = st.columns(3)
    col1.metric("Job openings", len(jobs))
    col2.metric("Candidates stored", len(candidates))
    col3.metric("Candidates analyzed", analyzed)
    st.markdown("### Recent job openings")
    if not jobs:
        st.info("No job openings yet. Use **Create Job Opening** in the sidebar to get started.")
    else:
        df = pd.DataFrame([{
            "RR Number": j["rr_number"], "Project": j["project_name"], "Job Title": j["job_title"],
            "Candidates": j["candidate_count"], "Created": j["created_at"][:10],
        } for j in jobs[:8]])
        st.dataframe(df, width="stretch", hide_index=True)
    st.markdown("### Recent candidate activity")
    if candidates:
        recent_candidates = candidates[:8]
        for candidate in recent_candidates:
            with st.container(border=True):
                identity, opening, status, action = st.columns([2, 2, 2.4, 1])
                identity.markdown(f"**👤 {candidate['candidate_name']}**")
                identity.caption(f"Uploaded by {uploader_name(candidate)}")
                opening.markdown(f"**{candidate['rr_number']}**")
                opening.caption(candidate["job_title"])
                with status:
                    guidance_badge(screening_status(candidate))
                action.button(
                    "View details",
                    key=f"dashboard_candidate_{candidate['id']}",
                    icon=":material/arrow_forward:",
                    width="stretch",
                    on_click=navigate,
                    args=("Candidate History",),
                    kwargs={"selected_candidate_id": candidate["id"]},
                )
    else:
        st.caption("Candidate uploads will appear here.")


def page_create_job():
    if not require_admin():
        return
    st.title("Create Job Opening")
    st.write("Create a reusable job record. The JD is stored once and reused for every candidate uploaded against this RR Number.")
    with st.form("create_job_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        rr_number = c1.text_input("RR Number *", placeholder="RR/1159/2026", help="Expected format: RR/number/year")
        project_name = c2.text_input("Project Name *", placeholder="e.g. Enterprise AI Platform")
        job_title = st.text_input("Job Title *", placeholder="e.g. AI Platform Architect")
        jd_file = st.file_uploader("Job Description (PDF or Word .docx) *", type=["pdf", "docx"], key="jd_upload")
        st.markdown("#### Screening criteria (optional)")
        st.caption("Leave a section empty to have the AI extract it from the JD. You can review and edit all extracted criteria before saving.")
        gating = st.text_area("Gating requirements", placeholder="One requirement per line", height=100)
        important = st.text_area("Important requirements", placeholder="One requirement per line", height=100)
        negotiable = st.text_area("Negotiable requirements", placeholder="One requirement per line", height=100)
        experience = st.text_input("Experience expectations (optional)", placeholder="e.g. Approximately 10+ years; architect-level capability")
        submitted = st.form_submit_button("Extract criteria and review", type="primary", width="stretch")

    if submitted:
        errors = []
        if not rr_number.strip(): errors.append("RR Number is required.")
        elif not re.fullmatch(r"RR/\d+/\d{4}", rr_number.strip(), flags=re.IGNORECASE): errors.append("Use RR Number format like RR/1159/2026.")
        if not project_name.strip(): errors.append("Project Name is required.")
        if not job_title.strip(): errors.append("Job Title is required.")
        if not jd_file: errors.append("Upload a PDF or DOCX job description.")
        if any(j["rr_number"].lower() == rr_number.strip().lower() for j in list_jobs()): errors.append("This RR Number already exists. Open the existing job instead.")
        if errors:
            for error in errors: st.error(error)
        else:
            try:
                file_path = save_upload(jd_file, JD_UPLOAD_DIR, rr_number.replace("/", "_"))
                jd_text = extract_document_text(file_path)
                user_inputs = {
                    "gating_requirements": lines_to_list(gating),
                    "important_requirements": lines_to_list(important),
                    "negotiable_requirements": lines_to_list(negotiable),
                    "experience_expectations": experience.strip(),
                }
                with st.spinner("Reading the JD and extracting missing requirement sections..."):
                    extracted = extract_jd_requirements(jd_text, user_inputs)
                st.session_state.pending_job = {
                    "rr_number": rr_number.strip().upper(), "project_name": project_name.strip(),
                    "job_title": job_title.strip(), "jd_filename": jd_file.name,
                    "jd_path": str(file_path), "jd_text": jd_text,
                    "gating_requirements": extracted.get("gating_requirements", []),
                    "important_requirements": extracted.get("important_requirements", []),
                    "negotiable_requirements": extracted.get("negotiable_requirements", []),
                    "experience_expectations": extracted.get("experience_expectations", ""),
                    "criteria_source": extracted.get("extraction_note", "AI extracted from JD"),
                }
                st.success("JD processed. Review the criteria below before saving the opening.")
            except Exception as exc:
                st.error(f"Could not process the JD: {exc}")

    pending = st.session_state.get("pending_job")
    if pending:
        st.divider()
        st.subheader("Review extracted job criteria")
        st.caption(f"{pending['rr_number']} · {pending['project_name']} · {pending['job_title']}")
        if not (OPENAI_API_KEY or GROQ_API_KEY):
            st.warning("API Key for OpenAPI or Groq are not configured. Basic text-based suggestions may have been extracted. Review carefully. AI candidate analysis will require an API key.")
        st.info(pending.get("criteria_source", "Review before saving."))
        with st.form("review_job_criteria"):
            g = st.text_area("Gating requirements", value=list_to_lines(pending["gating_requirements"]), height=130)
            i = st.text_area("Important requirements", value=list_to_lines(pending["important_requirements"]), height=130)
            n = st.text_area("Negotiable requirements", value=list_to_lines(pending["negotiable_requirements"]), height=100)
            e = st.text_input("Experience expectations", value=pending["experience_expectations"])
            save = st.form_submit_button("Save Job Opening", type="primary", width="stretch")
        if save:
            pending.update({"gating_requirements": lines_to_list(g), "important_requirements": lines_to_list(i),
                            "negotiable_requirements": lines_to_list(n), "experience_expectations": e})
            try:
                job_id = create_job(pending)
                st.session_state.pop("pending_job", None)
                st.success(f"Job opening {pending['rr_number']} saved successfully.")
                st.session_state.selected_job_id = job_id
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save job: {exc}")


def page_jobs():
    st.title("All Job Openings")
    jobs = list_jobs()
    if not jobs:
        st.info("No job openings found. Create one first.")
        return
    for job in jobs:
        with st.container(border=True):
            a, b, c, d = st.columns([2, 3, 1, 1.25])
            a.markdown(f"**{job['rr_number']}**")
            a.caption(job["project_name"])
            b.markdown(f"**{job['job_title']}**")
            b.caption(f"{job['candidate_count']} candidate(s) · Created {job['created_at'][:10]}")
            c.button(
                "Open",
                key=f"open_job_{job['id']}",
                width="stretch",
                on_click=navigate,
                args=("Candidate Screening",),
                kwargs={"selected_job_id": job["id"]},
            )
            with d:
                document_download(
                    "Download JD", job["jd_path"], JD_UPLOAD_DIR, job["jd_filename"],
                    key=f"download_job_jd_{job['id']}",
                )


def page_candidate_screening():
    st.title("Candidate Screening")
    jobs = list_jobs()
    if not jobs:
        st.info("Create a job opening before uploading resumes.")
        return
    job_map = {f"{j['rr_number']} · {j['job_title']} ({j['project_name']})": j["id"] for j in jobs}
    labels = list(job_map.keys())
    default_idx = 0
    selected_id = st.session_state.get("selected_job_id")
    if selected_id in [j["id"] for j in jobs]:
        default_idx = next((idx for idx, label in enumerate(labels) if job_map[label] == selected_id), 0)
    selected_label = st.selectbox("Select job opening / RR Number", labels, index=default_idx)
    job_id = job_map[selected_label]
    st.session_state.selected_job_id = job_id
    job = get_job(job_id)
    with st.container(border=True):
        heading, download = st.columns([4, 1])
        heading.markdown(f"**{job['rr_number']} — {job['job_title']}**")
        heading.caption(job["project_name"])
        with download:
            document_download(
                "Download JD", job["jd_path"], JD_UPLOAD_DIR, job["jd_filename"],
                key=f"screening_jd_{job['id']}",
            )
        with st.expander("View saved screening criteria"):
            for title, key in [("Gating requirements", "gating_requirements"), ("Important requirements", "important_requirements"), ("Negotiable requirements", "negotiable_requirements")]:
                st.markdown(f"**{title}**")
                values = job[key]
                if values:
                    for value in values:
                        st.markdown(f"- {value.get('requirement', value) if isinstance(value, dict) else value}")
                else:
                    st.caption("None configured")
            if job["experience_expectations"]:
                st.markdown(f"**Experience expectations:** {job['experience_expectations']}")
    st.markdown("### Upload candidate resumes")
    uploads = st.file_uploader("Select one or more candidate resumes (PDF/DOCX)", type=["pdf", "docx"], accept_multiple_files=True, key=f"resumes_{job_id}")
    if st.button("Save and analyze resumes", type="primary", disabled=not uploads, width="stretch"):
        if not (OPENAI_API_KEY or GROQ_API_KEY):
            st.error("Configure API Key for OpenAI or Groq in your .env file before analyzing candidates. You can still create and save job openings.")
            return
        progress = st.progress(0)
        for index, upload in enumerate(uploads, start=1):
            try:
                path = save_upload(upload, RESUME_UPLOAD_DIR, f"job{job_id}_{index}")
                resume_text = extract_document_text(path)
                candidate_id = create_candidate({
                    "job_id": job_id, "candidate_name": Path(upload.name).stem,
                    "resume_filename": upload.name, "resume_path": str(path), "resume_text": resume_text,
                    "uploaded_by_user_id": current_user()["id"],
                })
                with st.spinner(f"Analyzing {upload.name}..."):
                    assessment = analyze_resume(job, resume_text)
                save_assessment(candidate_id, assessment)
                extracted_name = assessment.get("candidate_name")
                if extracted_name and extracted_name.lower() != "unknown":
                    update_candidate_name(candidate_id, extracted_name[:160])
                st.success(f"Saved analysis for {upload.name}")
            except Exception as exc:
                st.error(f"Could not process {upload.name}: {exc}")
            progress.progress(index / len(uploads))
        st.rerun()

    st.markdown("### Previous candidates for this RR")
    candidates = list_candidates(job_id)
    if not candidates:
        st.caption("No candidates uploaded for this job yet.")
    else:
        for candidate in candidates:
            with st.container(border=True):
                c1, c2, c3 = st.columns([2, 2, 1])
                c1.markdown(f"**{candidate['candidate_name']}**")
                c1.caption(f"{candidate['resume_filename']} · Uploaded by {uploader_name(candidate)}")
                with c2:
                    guidance_badge(screening_status(candidate))
                    st.caption((candidate["analyzed_at"] or candidate["created_at"])[:16].replace("T", " "))
                c3.button(
                    "View result",
                    key=f"view_candidate_{candidate['id']}",
                    width="stretch",
                    on_click=navigate,
                    args=("Candidate History",),
                    kwargs={"selected_candidate_id": candidate["id"]},
                )


def page_candidate_history():
    st.title("Candidate Details")
    candidates = list_candidates()
    if not candidates:
        st.info("No candidate records yet.")
        return

    requested_id = st.query_params.get("candidate")
    try:
        candidate_id = int(requested_id) if requested_id else int(st.session_state.get("selected_candidate_id", candidates[0]["id"]))
    except (TypeError, ValueError):
        candidate_id = candidates[0]["id"]
    candidate = get_candidate(candidate_id)
    if candidate is None:
        st.error("The requested candidate record could not be found.")
        return
    st.session_state.selected_candidate_id = candidate_id
    st.markdown(f"### {candidate['candidate_name']}")
    st.caption(
        f"{candidate['rr_number']} · {candidate['job_title']} · {candidate['project_name']} "
        f"· Uploaded by {uploader_name(candidate)}"
    )
    resume_download, jd_download, assessment_download = st.columns(3)
    with resume_download:
        document_download(
            "Download resume", candidate["resume_path"], RESUME_UPLOAD_DIR,
            candidate["resume_filename"], key=f"candidate_resume_{candidate['id']}",
        )
    with jd_download:
        document_download(
            "Download JD", candidate["jd_path"], JD_UPLOAD_DIR,
            candidate["jd_filename"], key=f"candidate_jd_{candidate['id']}",
        )
    if candidate["assessment"]:
        with assessment_download:
            st.download_button(
                "Download assessment JSON",
                data=json.dumps(candidate["assessment"], ensure_ascii=False, indent=2),
                file_name=f"candidate_{candidate['id']}_assessment.json",
                mime="application/json",
                width="stretch",
            )
        render_assessment(candidate["assessment"])
    else:
        st.warning("This resume is stored but has not been analyzed yet.")
        if st.button("Analyze this candidate", type="primary"):
            if not (OPENAI_API_KEY or GROQ_API_KEY):
                st.error("Configure API Key for OpenAPI or Groq first.")
            else:
                job = get_job(candidate["job_id"])
                with st.spinner("Analyzing candidate..."):
                    try:
                        assessment = analyze_resume(job, candidate["resume_text"])
                        save_assessment(candidate["id"], assessment)
                        if assessment.get("candidate_name") not in (None, "", "Unknown"):
                            update_candidate_name(candidate["id"], assessment["candidate_name"][:160])
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Analysis failed: {exc}")


def page_user_management():
    if not require_admin():
        return
    st.title("Recruiter Accounts")
    st.caption("Create recruiter access. Passwords are salted and hashed before being stored.")

    with st.form("create_recruiter_form", clear_on_submit=True):
        display_name = st.text_input("Recruiter name *", placeholder="e.g. Lohith")
        username = st.text_input("Username *", placeholder="e.g. lohith")
        password = st.text_input("Password *", type="password", help="Minimum 12 characters")
        confirm_password = st.text_input("Confirm password *", type="password")
        submitted = st.form_submit_button(
            "Create recruiter account", type="primary", icon=":material/person_add:",
            width="stretch",
        )
    if submitted:
        errors = []
        if not display_name.strip():
            errors.append("Recruiter name is required.")
        if not re.fullmatch(r"[a-zA-Z0-9._-]{3,40}", username.strip()):
            errors.append("Username must be 3–40 characters using letters, numbers, dot, underscore or hyphen.")
        if len(password) < 12:
            errors.append("Password must be at least 12 characters.")
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if errors:
            for error in errors:
                st.error(error)
        else:
            try:
                create_user({
                    "username": username,
                    "display_name": display_name,
                    "role": "recruiter",
                    "password_hash": hash_password(password),
                    "created_by_user_id": current_user()["id"],
                })
                st.success(f"Recruiter account **{username.strip().lower()}** created.")
            except ValueError as exc:
                st.error(str(exc))

    st.markdown("### Existing users")
    user_rows = []
    for user in list_users():
        role = "🛡️ Admin" if user["role"] == "admin" else "👤 Recruiter"
        user_rows.append({
            "Name": user["display_name"],
            "Username": user["username"],
            "Role": role,
            "Status": "✅ Active" if user["is_active"] else "⛔ Inactive",
            "Created": user["created_at"][:10],
        })
    st.dataframe(pd.DataFrame(user_rows), width="stretch", hide_index=True)


def login_screen():
    st.title("🧭 Resume Intelligence")
    st.caption("Sign in to access candidate screening.")
    left, center, right = st.columns([1, 1.2, 1])
    with center:
        if not list_users():
            st.warning(
                "No administrator account is configured. Add "
                "`BOOTSTRAP_ADMIN_PASSWORD` to the deployment secrets, then reboot the app."
            )
        with st.form("login_form"):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            submitted = st.form_submit_button(
                "Sign in", type="primary", icon=":material/login:", width="stretch"
            )
        if submitted:
            user = get_user_by_username(username)
            if user and user["is_active"] and verify_password(password, user["password_hash"]):
                token = generate_session_token()
                token_hash = hash_session_token(token)
                expires_at = datetime.now(timezone.utc) + timedelta(days=SESSION_LIFETIME_DAYS)
                create_auth_session(user["id"], token_hash, expires_at.isoformat())
                st.session_state.auth_user = user_session_payload(user)
                st.session_state.auth_session_hash = token_hash
                st.session_state.auth_token = token
                st.query_params["auth"] = token
                st.session_state.pop("auth_restore_disabled", None)
                st.rerun()
            else:
                st.error("Invalid username or password.")


def main():
    restore_authentication()
    if not current_user():
        login_screen()
        return

    dashboard = st.Page(
        page_dashboard, title="Dashboard", icon=":material/dashboard:",
        url_path="dashboard",
    )
    create_job = st.Page(
        page_create_job, title="Create job opening", icon=":material/add_circle:",
        url_path="create-job",
    )
    jobs = st.Page(
        page_jobs, title="Job openings", icon=":material/work:", url_path="jobs",
    )
    screening = st.Page(
        page_candidate_screening, title="Candidate screening", icon=":material/search:",
        url_path="screening",
    )
    candidates = st.Page(
        page_candidate_history, title="Candidate history", icon=":material/history:",
        url_path="candidates", visibility="hidden",
    )
    users = st.Page(
        page_user_management, title="Recruiter accounts", icon=":material/manage_accounts:",
        url_path="users",
    )
    landing = st.Page(
        lambda: navigate("Dashboard"), title="Home", url_path="home",
        default=True, visibility="hidden",
    )
    is_admin = current_user()["role"] == "admin"
    available_pages = [landing, dashboard, jobs, screening, candidates]
    if is_admin:
        available_pages.extend([create_job, users])

    PAGE_ROUTES.clear()
    PAGE_ROUTES.update({
        "Dashboard": dashboard,
        "All Job Openings": jobs,
        "Candidate Screening": screening,
        "Candidate History": candidates,
    })
    if is_admin:
        PAGE_ROUTES.update({"Create Job Opening": create_job, "Recruiter Accounts": users})

    current_page = st.navigation(available_pages, position="hidden")
    with st.sidebar:
        st.markdown("## 🧭 Resume Intelligence")
        st.caption("Internal candidate pre-screening")
        st.divider()
        current_path = urlparse(st.context.url or "").path.rstrip("/").rsplit("/", 1)[-1]
        st.button(
            "Dashboard", icon=":material/dashboard:", width="stretch",
            type="primary" if current_path == "dashboard" else "secondary",
            on_click=navigate, args=("Dashboard",), key="nav_dashboard",
        )
        if is_admin:
            st.button(
                "Create job opening", icon=":material/add_circle:", width="stretch",
                type="primary" if current_path == "create-job" else "secondary",
                on_click=navigate, args=("Create Job Opening",), key="nav_create_job",
            )
        st.button(
            "Job openings", icon=":material/work:", width="stretch",
            type="primary" if current_path == "jobs" else "secondary",
            on_click=navigate, args=("All Job Openings",), key="nav_jobs",
        )
        st.button(
            "Candidate screening", icon=":material/search:", width="stretch",
            type="primary" if current_path == "screening" else "secondary",
            on_click=navigate, args=("Candidate Screening",), key="nav_screening",
        )
        if is_admin:
            st.button(
                "Recruiter accounts", icon=":material/manage_accounts:", width="stretch",
                type="primary" if current_path == "users" else "secondary",
                on_click=navigate, args=("Recruiter Accounts",), key="nav_users",
            )
        st.divider()
        role_label = "Administrator" if is_admin else "Recruiter"
        st.markdown(f"**{current_user()['display_name']}**")
        st.caption(f"{role_label} · @{current_user()['username']}")
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            token_hash = st.session_state.get("auth_session_hash")
            if token_hash:
                revoke_auth_session(token_hash)
            st.session_state.pop("auth_user", None)
            st.session_state.pop("auth_session_hash", None)
            st.session_state.pop("auth_token", None)
            st.session_state.auth_restore_disabled = True
            st.query_params.clear()
            st.rerun()
        st.divider()
        if OPENAI_API_KEY or GROQ_API_KEY:
            st.success("AI API configured")
        else:
            st.warning("AI API key not configured")
        st.caption("SQLite storage")
    current_page.run()


if __name__ == "__main__":
    main()
