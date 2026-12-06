import json
import re
from typing import Any
from openai import OpenAI

from app.config import (
    LLM_PROVIDER,
    GROQ_API_KEY,
    GROQ_MODEL,
    OPENAI_API_KEY,
    OPENAI_MODEL,
)


# def _client() -> OpenAI:
#     if not OPENAI_API_KEY:
#         raise RuntimeError("OPENAI_API_KEY is not configured. Add it to the .env file and restart the app.")
#     return OpenAI(api_key=OPENAI_API_KEY)

def _client() -> OpenAI:
    if LLM_PROVIDER == "groq":
        if not GROQ_API_KEY:
            raise RuntimeError(
                "GROQ_API_KEY is not configured. "
                "Add it to the .env file."
            )

        return OpenAI(
            api_key=GROQ_API_KEY,
            base_url="https://api.groq.com/openai/v1",
        )

    elif LLM_PROVIDER == "openai":
        if not OPENAI_API_KEY:
            raise RuntimeError(
                "OPENAI_API_KEY is not configured. "
                "Add it to the .env file."
            )

        return OpenAI(api_key=OPENAI_API_KEY)

    else:
        raise ValueError(
            f"Unsupported LLM provider: {LLM_PROVIDER}"
        )


def _get_model() -> str:
    if LLM_PROVIDER == "groq":
        return GROQ_MODEL

    return OPENAI_MODEL

def _json_completion(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    response = _client().chat.completions.create(
        model=_get_model(),
        temperature=0.1,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = response.choices[0].message.content or "{}"
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"The AI returned invalid JSON: {exc}") from exc


def heuristic_jd_requirements(jd_text: str) -> dict[str, Any]:
    """Conservative offline fallback. It extracts likely requirement sentences; user must review."""
    lines = [re.sub(r"^[\s•*\-\d.)]+", "", line).strip() for line in jd_text.splitlines()]
    lines = [line for line in lines if 12 <= len(line) <= 240]
    keywords = ("must", "required", "experience", "proficient", "hands-on", "architecture", "python", "aws", "responsibilit", "knowledge")
    likely = []
    for line in lines:
        if any(word in line.lower() for word in keywords) and line not in likely:
            likely.append(line)
    return {
        "gating_requirements": [],
        "important_requirements": likely[:12],
        "negotiable_requirements": [],
        "experience_expectations": "",
        "extraction_note": "AI extraction was unavailable. The lines below are heuristic suggestions and must be reviewed by a recruiter.",
    }


def extract_jd_requirements(jd_text: str, user_inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    user_inputs = user_inputs or {}
    missing = [key for key in ("gating_requirements", "important_requirements", "negotiable_requirements") if not user_inputs.get(key)]
    if not missing and user_inputs.get("experience_expectations"):
        return {
            "gating_requirements": user_inputs["gating_requirements"],
            "important_requirements": user_inputs["important_requirements"],
            "negotiable_requirements": user_inputs["negotiable_requirements"],
            "experience_expectations": user_inputs["experience_expectations"],
            "extraction_note": "All screening criteria were provided by the user.",
        }
    system = """You are an expert technical-recruiting analyst. Extract job requirements faithfully from the supplied job description. Do not invent requirements. Separate truly mandatory/gating criteria from important/preferred criteria and negotiable/nice-to-have criteria. A requirement should be gating only when the JD clearly makes it mandatory or the user explicitly supplied it as gating. If uncertain, put it under important_requirements and explain uncertainty. Preserve user-provided sections exactly in meaning; only infer sections the user left empty. Return JSON with arrays gating_requirements, important_requirements, negotiable_requirements, string experience_expectations, and string extraction_note. Each array item should be an object with requirement and rationale fields."""
    user = {
        "job_description": jd_text[:24000],
        "user_supplied_sections": user_inputs,
        "instruction": "For any empty or omitted section, extract it from the JD. For populated sections, retain the supplied content. Do not turn an absent keyword into proof that a skill is absent.",
    }
    try:
        result = _json_completion(system, json.dumps(user, ensure_ascii=False))
    except Exception:
        result = heuristic_jd_requirements(jd_text)
        # Preserve sections supplied by the user even in fallback mode.
        for key in ("gating_requirements", "important_requirements", "negotiable_requirements"):
            if user_inputs.get(key):
                result[key] = user_inputs[key]
        if user_inputs.get("experience_expectations"):
            result["experience_expectations"] = user_inputs["experience_expectations"]
    for key in ("gating_requirements", "important_requirements", "negotiable_requirements"):
        result.setdefault(key, user_inputs.get(key) or [])
        if user_inputs.get(key):
            result[key] = user_inputs[key]
    result.setdefault("experience_expectations", user_inputs.get("experience_expectations", ""))
    if user_inputs.get("experience_expectations"):
        result["experience_expectations"] = user_inputs["experience_expectations"]
    result.setdefault("extraction_note", "Review the extracted criteria before using this job opening.")
    return result


def _format_requirements(job: dict[str, Any]) -> str:
    return json.dumps({
        "gating_requirements": job.get("gating_requirements", []),
        "important_requirements": job.get("important_requirements", []),
        "negotiable_requirements": job.get("negotiable_requirements", []),
        "experience_expectations": job.get("experience_expectations", ""),
    }, ensure_ascii=False, indent=2)


def analyze_resume(job: dict[str, Any], resume_text: str) -> dict[str, Any]:
    system = """You are an evidence-first candidate screening assistant supporting human recruiters. Your task is NOT to decide hiring outcomes and NEVER to automatically reject a candidate. Analyze only job-related evidence in the resume against the supplied job criteria.

Critical rules:
1. Absence of a skill or keyword from a resume is NOT evidence that the candidate lacks that skill. Use status 'Not established from resume' and recommend clarification.
2. Do not infer experience, ownership, seniority, proficiency, project details, or outcomes that are not supported by the resume.
3. Distinguish hands-on implementation from leadership, oversight, exposure, or team-level work.
4. A technology name alone is weak evidence. Prefer descriptions of what the candidate personally built, designed, integrated, deployed, or operated.
5. Flag only specific contradictions or technically implausible/internally inconsistent claims as potential inconsistencies. Lack of detail is ambiguity, not fraud.
6. Do not infer or assess protected/personal characteristics. Ignore name, age, gender, photograph, nationality, religion, disability, marital status, caste, and other non-job-related attributes.
7. Quote short evidence snippets and include page references when the resume text contains [PAGE n]. Never fabricate page numbers or quotes.
8. Confidence refers to confidence that the resume evidence supports the interpretation, not confidence in the candidate's actual ability.
9. Return valid JSON only.

Return JSON using this structure:
{
 "candidate_name": "name if clearly present else Unknown",
 "executive_summary": "short evidence-grounded summary",
 "screening_guidance": "Ready for technical review | Needs recruiter clarification | Potential mismatch - manual review",
 "guidance_rationale": "why; do not make a rejection decision",
 "requirement_assessments": [{"requirement":"...","category":"Gating|Important|Negotiable","status":"Evidence found|Partial evidence|Not established from resume|Potential contradiction","evidence":"...","source_location":"page/section if available","interpretation":"...","confidence":"High|Medium|Low","follow_up":"..."}],
 "project_evidence": [{"project":"...","problem_or_context":"...","candidate_contribution":"...","implementation_details":"...","technologies":"...","ownership_evidence":"...","uncertainties":["..."]}],
 "potential_inconsistencies": [{"claim":"...","observation":"...","severity":"Low|Medium|High","verification_question":"..."}],
 "clarifications": ["..."],
 "screening_questions": [{"question":"...","why_ask":"...","what_a_strong_answer_should_cover":"...","related_requirement":"..."}],
 "technical_handover": ["..."],
 "limitations": ["..."]
}
Use all requirement sections. Do not overstate a mismatch. If a requirement has no resume evidence, mark it Not established from resume. 'Potential mismatch - manual review' should be rare and require explicit evidence of conflict with a gating requirement, not mere omission."""
    user = f"""JOB TITLE: {job.get('job_title','')}
PROJECT: {job.get('project_name','')}
RR NUMBER: {job.get('rr_number','')}

JOB REQUIREMENTS:
{_format_requirements(job)}

JOB DESCRIPTION (truncated if very long):
{job.get('jd_text','')[:16000]}

CANDIDATE RESUME TEXT:
{resume_text[:22000]}

Analyze the resume conservatively. Return the specified JSON structure."""
    result = _json_completion(system, user)
    result.setdefault("candidate_name", "Unknown")
    result.setdefault("executive_summary", "")
    result.setdefault("screening_guidance", "Needs recruiter clarification")
    result.setdefault("guidance_rationale", "")
    for key in ("requirement_assessments", "project_evidence", "potential_inconsistencies", "clarifications", "screening_questions", "technical_handover", "limitations"):
        result.setdefault(key, [])
    return result
