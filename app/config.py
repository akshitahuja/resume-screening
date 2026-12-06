from pathlib import Path
import os
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")

DATA_DIR = ROOT_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
JD_UPLOAD_DIR = UPLOAD_DIR / "jds"
RESUME_UPLOAD_DIR = UPLOAD_DIR / "resumes"
DB_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "resume_screening.db")))
if not DB_PATH.is_absolute():
    DB_PATH = ROOT_DIR / DB_PATH

# OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
# OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq").strip().lower()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()

for directory in (DATA_DIR, JD_UPLOAD_DIR, RESUME_UPLOAD_DIR, DB_PATH.parent):
    directory.mkdir(parents=True, exist_ok=True)
