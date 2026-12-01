import os
import tempfile
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# Deepgram configuration
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")
DEEPGRAM_MODEL = os.getenv("DEEPGRAM_MODEL", "nova-3")
DEEPGRAM_LANGUAGE = os.getenv("DEEPGRAM_LANGUAGE", "multi")

DEEPGRAM_MIP_OPT_OUT = (
    os.getenv("DEEPGRAM_MIP_OPT_OUT", "true").lower() == "true"
)

# Supabase PostgreSQL + pgvector configuration
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()


def get_async_database_url(url: str = None) -> str:
    raw = (url if url is not None else os.getenv("DATABASE_URL", DATABASE_URL)).strip()
    if raw.startswith("postgres://"):
        raw = "postgresql+asyncpg://" + raw[len("postgres://"):]
    elif raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://"):]
    return raw


def get_raw_postgres_url(url: str = None) -> str:
    raw = (url if url is not None else os.getenv("DATABASE_URL", DATABASE_URL)).strip()
    if raw.startswith("postgresql+asyncpg://"):
        raw = "postgresql://" + raw[len("postgresql+asyncpg://"):]
    elif raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    return raw


# Clerk B2B Auth configuration
CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL", "").strip()
DEV_BYPASS_AUTH = os.getenv("DEV_BYPASS_AUTH", "false").strip().lower() in ("1", "true", "yes", "on")
DEFAULT_ORG_ID = os.getenv("DEV_DEFAULT_ORG_ID", "org_dev_default")
DEFAULT_USER_ID = os.getenv("DEV_DEFAULT_USER_ID", "user_dev_default")

# Determine writable audio directory safely
candidate_data_dir = BASE_DIR / "data"
DATA_DIR = candidate_data_dir

try:
    candidate_data_dir.mkdir(parents=True, exist_ok=True)
    test_file = candidate_data_dir / ".write_canary"
    test_file.touch()
    test_file.unlink()
except Exception:
    DATA_DIR = Path(tempfile.gettempdir()) / "voice_notes_ai_data"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        DATA_DIR = Path(tempfile.gettempdir())

AUDIO_DIR = DATA_DIR / "audio"

try:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    AUDIO_DIR = Path(tempfile.gettempdir()) / "voice_notes_ai_audio"
    try:
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        AUDIO_DIR = Path(tempfile.gettempdir())

MAX_AUDIO_SIZE = 100 * 1024 * 1024  # 100MB audio limit
MAX_FILE_SIZE = MAX_AUDIO_SIZE
