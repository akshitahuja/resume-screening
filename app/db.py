import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import DB_PATH


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'recruiter')),
                password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                created_by_user_id INTEGER,
                FOREIGN KEY(created_by_user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_token_hash
                ON auth_sessions(token_hash);
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rr_number TEXT NOT NULL UNIQUE,
                project_name TEXT NOT NULL,
                job_title TEXT NOT NULL,
                jd_filename TEXT NOT NULL,
                jd_path TEXT NOT NULL,
                jd_text TEXT NOT NULL,
                gating_requirements TEXT NOT NULL DEFAULT '[]',
                important_requirements TEXT NOT NULL DEFAULT '[]',
                negotiable_requirements TEXT NOT NULL DEFAULT '[]',
                experience_expectations TEXT NOT NULL DEFAULT '',
                criteria_source TEXT NOT NULL DEFAULT 'AI extracted from JD',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                candidate_name TEXT NOT NULL,
                resume_filename TEXT NOT NULL,
                resume_path TEXT NOT NULL,
                resume_text TEXT NOT NULL,
                assessment_json TEXT,
                status TEXT NOT NULL DEFAULT 'Uploaded',
                created_at TEXT NOT NULL,
                analyzed_at TEXT,
                FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_candidates_job_id ON candidates(job_id);
            """
        )
        candidate_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(candidates)").fetchall()
        }
        if "uploaded_by_user_id" not in candidate_columns:
            conn.execute("ALTER TABLE candidates ADD COLUMN uploaded_by_user_id INTEGER")


def bootstrap_admin(username: str, display_name: str, password: str) -> bool:
    """Create the sole initial admin only when the users table is empty."""
    if not password:
        return False
    username = username.strip().lower()
    display_name = display_name.strip()
    if not username or not display_name:
        raise ValueError("Bootstrap admin username and display name are required.")

    # Keep the empty-table check and insert in one write transaction so two
    # simultaneous first requests cannot create competing bootstrap users.
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False
        from app.auth import hash_password

        conn.execute(
            """INSERT INTO users (
                username, display_name, role, password_hash, is_active,
                created_at, created_by_user_id
            ) VALUES (?, ?, 'admin', ?, 1, ?, NULL)""",
            (username, display_name, hash_password(password), now_iso()),
        )
    return True


def create_user(data: dict[str, Any]) -> int:
    role = data.get("role", "recruiter")
    if role not in {"admin", "recruiter"}:
        raise ValueError("Invalid user role.")
    username = data["username"].strip().lower()
    if not username:
        raise ValueError("Username is required.")
    try:
        with get_connection() as conn:
            cur = conn.execute(
                """INSERT INTO users (
                    username, display_name, role, password_hash, is_active,
                    created_at, created_by_user_id
                ) VALUES (?, ?, ?, ?, 1, ?, ?)""",
                (
                    username,
                    data["display_name"].strip(),
                    role,
                    data["password_hash"],
                    now_iso(),
                    data.get("created_by_user_id"),
                ),
            )
            return int(cur.lastrowid)
    except sqlite3.IntegrityError as exc:
        raise ValueError("That username already exists.") from exc


def get_user_by_username(username: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username=? COLLATE NOCASE",
            (username.strip(),),
        ).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT id, username, display_name, role, is_active, created_at
            FROM users ORDER BY created_at DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def create_auth_session(user_id: int, token_hash: str, expires_at: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO auth_sessions (user_id, token_hash, created_at, expires_at)
            VALUES (?, ?, ?, ?)""",
            (user_id, token_hash, now_iso(), expires_at),
        )


def get_user_by_session_hash(token_hash: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """SELECT u.*, s.expires_at, s.revoked_at
            FROM auth_sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=?""",
            (token_hash,),
        ).fetchone()
    if not row or row["revoked_at"] or not row["is_active"]:
        return None
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at <= datetime.now(timezone.utc):
            revoke_auth_session(token_hash)
            return None
    except (TypeError, ValueError):
        return None
    return dict(row)


def revoke_auth_session(token_hash: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
            (now_iso(), token_hash),
        )


def create_job(data: dict[str, Any]) -> int:
    timestamp = now_iso()
    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO jobs (
                rr_number, project_name, job_title, jd_filename, jd_path, jd_text,
                gating_requirements, important_requirements, negotiable_requirements,
                experience_expectations, criteria_source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["rr_number"], data["project_name"], data["job_title"],
                data["jd_filename"], data["jd_path"], data["jd_text"],
                json.dumps(data["gating_requirements"], ensure_ascii=False),
                json.dumps(data["important_requirements"], ensure_ascii=False),
                json.dumps(data["negotiable_requirements"], ensure_ascii=False),
                data.get("experience_expectations", ""), data.get("criteria_source", "AI extracted from JD"),
                timestamp, timestamp,
            ),
        )
        return int(cur.lastrowid)


def update_job_criteria(job_id: int, data: dict[str, Any]) -> None:
    with get_connection() as conn:
        conn.execute(
            """UPDATE jobs SET gating_requirements=?, important_requirements=?,
            negotiable_requirements=?, experience_expectations=?, criteria_source=?, updated_at=?
            WHERE id=?""",
            (
                json.dumps(data["gating_requirements"], ensure_ascii=False),
                json.dumps(data["important_requirements"], ensure_ascii=False),
                json.dumps(data["negotiable_requirements"], ensure_ascii=False),
                data.get("experience_expectations", ""), data.get("criteria_source", "Reviewed by user"),
                now_iso(), job_id,
            ),
        )


def list_jobs() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT j.*, COUNT(c.id) AS candidate_count
            FROM jobs j LEFT JOIN candidates c ON c.job_id=j.id
            GROUP BY j.id ORDER BY j.created_at DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def get_job(job_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    for key in ("gating_requirements", "important_requirements", "negotiable_requirements"):
        item[key] = json.loads(item[key] or "[]")
    return item


def create_candidate(data: dict[str, Any]) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO candidates (
                job_id, candidate_name, resume_filename, resume_path, resume_text,
                status, created_at, uploaded_by_user_id
            ) VALUES (?, ?, ?, ?, ?, 'Uploaded', ?, ?)""",
            (data["job_id"], data["candidate_name"], data["resume_filename"],
             data["resume_path"], data["resume_text"], now_iso(),
             data.get("uploaded_by_user_id")),
        )
        return int(cur.lastrowid)


def save_assessment(candidate_id: int, assessment: dict[str, Any]) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE candidates SET assessment_json=?, status='Analyzed', analyzed_at=? WHERE id=?",
            (json.dumps(assessment, ensure_ascii=False), now_iso(), candidate_id),
        )


def list_candidates(job_id: int | None = None) -> list[dict[str, Any]]:
    query = """SELECT c.*, j.rr_number, j.job_title, j.project_name,
               u.username AS uploaded_by_username,
               u.display_name AS uploaded_by_display_name
               FROM candidates c JOIN jobs j ON j.id=c.job_id
               LEFT JOIN users u ON u.id=c.uploaded_by_user_id"""
    params: tuple[Any, ...] = ()
    if job_id is not None:
        query += " WHERE c.job_id=?"
        params = (job_id,)
    query += " ORDER BY c.created_at DESC"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["assessment"] = json.loads(item["assessment_json"]) if item["assessment_json"] else None
        result.append(item)
    return result


def get_candidate(candidate_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute(
            """SELECT c.*, j.rr_number, j.job_title, j.project_name,
            j.gating_requirements, j.important_requirements, j.negotiable_requirements,
            j.experience_expectations, j.jd_text, j.jd_filename, j.jd_path,
            u.username AS uploaded_by_username,
            u.display_name AS uploaded_by_display_name
            FROM candidates c JOIN jobs j ON j.id=c.job_id
            LEFT JOIN users u ON u.id=c.uploaded_by_user_id
            WHERE c.id=?""",
            (candidate_id,),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["assessment"] = json.loads(item["assessment_json"]) if item["assessment_json"] else None
    for key in ("gating_requirements", "important_requirements", "negotiable_requirements"):
        item[key] = json.loads(item[key] or "[]")
    return item


def update_candidate_name(candidate_id: int, candidate_name: str) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE candidates SET candidate_name=? WHERE id=?", (candidate_name, candidate_id))
