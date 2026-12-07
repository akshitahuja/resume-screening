import mimetypes
import uuid
from functools import lru_cache

from supabase import Client, create_client

from app.config import SUPABASE_BUCKET, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL
from app.documents import safe_filename


def _validate_configuration() -> None:
    missing = [
        name
        for name, value in (
            ("SUPABASE_URL", SUPABASE_URL),
            ("SUPABASE_SERVICE_ROLE_KEY", SUPABASE_SERVICE_ROLE_KEY),
            ("SUPABASE_BUCKET", SUPABASE_BUCKET),
        )
        if not value or "YOUR_" in value
    ]
    if missing:
        raise RuntimeError(f"Missing Supabase configuration: {', '.join(missing)}")


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    _validate_configuration()
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)


def upload_document(file_bytes: bytes, filename: str, folder: str, prefix: str) -> str:
    safe_name = safe_filename(filename)
    object_key = f"{folder}/{prefix}_{uuid.uuid4().hex[:10]}_{safe_name}"
    content_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    get_supabase_client().storage.from_(SUPABASE_BUCKET).upload(
        path=object_key,
        file=file_bytes,
        file_options={"content-type": content_type, "upsert": "false"},
    )
    return object_key


def download_document(object_key: str) -> bytes:
    return get_supabase_client().storage.from_(SUPABASE_BUCKET).download(object_key)
