import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"
if ENV_PATH.is_file():
    load_dotenv(ENV_PATH)
else:
    load_dotenv()


def _resolve_project_path(raw: str, default: Path) -> Path:
    val = (raw or "").strip()
    if not val:
        return default
    p = Path(val)
    return p if p.is_absolute() else (ROOT_DIR / p)


def _resolve_database_url(raw: str) -> str:
    val = (raw or "").strip().strip('"').strip("'")
    if not val:
        return f"sqlite:///{(ROOT_DIR / 'visionsort.db').as_posix()}"
    if val.startswith("sqlite:///./"):
        rel = val[len("sqlite:///./"):]
        return f"sqlite:///{(ROOT_DIR / rel).as_posix()}"
    if val.startswith("postgres://"):
        return "postgresql+psycopg2://" + val[len("postgres://"):]
    if val.startswith("postgresql://"):
        return "postgresql+psycopg2://" + val[len("postgresql://"):]
    return val


def _resolve_models_dir(raw: str) -> Path:
    val = (raw or "").strip()
    if val:
        p = Path(val)
        return p if p.is_absolute() else (ROOT_DIR / p)
    backend_models = Path(__file__).resolve().parents[1] / "models"
    root_models = ROOT_DIR / "models"
    if (root_models / "clip_vocab_cache.pt").is_file() or any(root_models.glob("*.pt")):
        return root_models
    return backend_models


def _detect_container_memory_mb() -> int | None:
    """Detect Linux container/cgroup memory limit (MB) for Render/Docker memory budgeting."""
    for cgroup_file in (
        Path("/sys/fs/cgroup/memory.max"),
        Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    ):
        try:
            raw = cgroup_file.read_text(encoding="utf-8").strip()
            if raw and raw != "max":
                val_bytes = int(raw)
                # Values >= 1 TB usually represent unlimited host memory in cgroup v1
                if 64 * 1024 * 1024 <= val_bytes < 1024 ** 4:
                    return int(val_bytes // (1024 * 1024))
        except (OSError, ValueError):
            continue
    if os.getenv("RENDER", "").strip().lower() == "true":
        return 512
    return None


def _resolve_bool_mode(env_name: str, auto_default: bool) -> bool:
    raw = os.getenv(env_name, "auto").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return auto_default


DATABASE_URL = _resolve_database_url(os.getenv("DATABASE_URL", ""))
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-change-me")
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "480"))
OTP_EXPIRY_MINUTES = int(os.getenv("OTP_EXPIRY_MINUTES", "5"))
OTP_MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))
STORAGE_DIR = _resolve_project_path(os.getenv("STORAGE_DIR", ""), ROOT_DIR / "storage")
REFERENCE_LIBRARY_DIR = _resolve_project_path(
    os.getenv("REFERENCE_LIBRARY_DIR", ""),
    Path(__file__).resolve().parents[1] / "Reference_Images",
)
MODELS_DIR = _resolve_models_dir(os.getenv("MODELS_DIR", ""))
CONTAINER_MEMORY_MB = _detect_container_memory_mb()
LOW_MEMORY_MODE = _resolve_bool_mode(
    "LOW_MEMORY_MODE",
    CONTAINER_MEMORY_MB is not None and CONTAINER_MEMORY_MB <= 1024,
)
ENABLE_LOCAL_CLIP = _resolve_bool_mode("ENABLE_LOCAL_CLIP", not LOW_MEMORY_MODE)
ENABLE_TORCHVISION_FALLBACK = _resolve_bool_mode("ENABLE_TORCHVISION_FALLBACK", not LOW_MEMORY_MODE)
ANALYSIS_MAX_SIDE = max(512, int(os.getenv("ANALYSIS_MAX_SIDE", "1280")))
DEFAULT_CONF_THRESHOLD = float(os.getenv("DEFAULT_CONF_THRESHOLD", "0.6"))
DEFAULT_FAIL_COUNT = int(os.getenv("DEFAULT_FAIL_COUNT", "2"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip().strip('"').strip("'") or "gemini-2.5-flash"
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip().strip('"').strip("'")
GMAIL_SENDER = (os.getenv("GMAIL_SENDER") or os.getenv("GMAIL_SENDER_EMAIL") or os.getenv("GMAIL_FROM") or "").strip().strip('"').strip("'")
GMAIL_CLIENT_ID = os.getenv("GMAIL_CLIENT_ID", "").strip().strip('"').strip("'")
GMAIL_CLIENT_SECRET = os.getenv("GMAIL_CLIENT_SECRET", "").strip().strip('"').strip("'")
GMAIL_REDIRECT_URI = os.getenv("GMAIL_REDIRECT_URI", "http://localhost:8001/oauth/google/callback").strip().strip('"').strip("'")
GMAIL_REFRESH_TOKEN = os.getenv("GMAIL_REFRESH_TOKEN", "").strip().strip('"').strip("'")
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int((os.getenv("SMTP_PORT", "587") or "587").strip())
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.getenv("SMTP_FROM", "").strip() or SMTP_USERNAME
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").strip().lower() == "true" or SMTP_PORT == 465
FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", "http://127.0.0.1:5500").strip()
MAX_UPLOAD_MB = 10
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}

(STORAGE_DIR / "uploads").mkdir(parents=True, exist_ok=True)
(STORAGE_DIR / "annotated").mkdir(parents=True, exist_ok=True)
REFERENCE_LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
