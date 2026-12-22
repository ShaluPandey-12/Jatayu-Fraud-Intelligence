import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name, default):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _float(name, default):
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return float(default)


# ---------------------------------------------------------------- storage
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "jatayu.db"
CHROMA_DIR = DATA_DIR / "chroma_db"
MODELS_DIR = Path(os.getenv("MODELS_DIR", str(BASE_DIR / "models")))
POLICIES_DIR = Path(os.getenv("POLICIES_DIR", str(BASE_DIR / "policies")))
SAMPLE_DIR = BASE_DIR / "sample_data"

BANK_NAME = os.getenv("BANK_NAME", "Jatayu Demo Bank")

# ---------------------------------------------------------------- security
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me-before-deploying")
SESSION_MINUTES = _float("SESSION_MINUTES", 60)      # hard limit: logged out after this long
IDLE_MINUTES = _float("IDLE_MINUTES", 15)            # logged out after this long without activity
OTP_TTL_SECONDS = int(_float("OTP_TTL_SECONDS", 300))
OTP_MAX_ATTEMPTS = int(_float("OTP_MAX_ATTEMPTS", 5))
OTP_RESEND_SECONDS = int(_float("OTP_RESEND_SECONDS", 20))
# Demo mode shows the OTP on screen because no SMS provider is wired up. Set false when using Twilio.
OTP_DEMO_MODE = _bool("OTP_DEMO_MODE", True)
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_FROM = os.getenv("TWILIO_FROM", "").strip()
SMS_COUNTRY_CODE = os.getenv("SMS_COUNTRY_CODE", "+91")

MANAGER_PHONE = os.getenv("MANAGER_PHONE", "9000000001")
MANAGER_NAME = os.getenv("MANAGER_NAME", "Branch Manager")
# "phone:Name,phone:Name"
EMPLOYEES = os.getenv("EMPLOYEES", "9000000002:Asha (Employee),9000000003:Ravi (Employee)")

# ---------------------------------------------------------------- AI agent (Claude)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# ---------------------------------------------------------------- ML models trained on Kaggle
USE_ML_MODELS = _bool("USE_ML_MODELS", True)
# first existing file wins. Sparkov notebook saves "fraud_detection_model.pkl".
MODEL_FILES = {
    "paysim": [os.getenv("PAYSIM_MODEL", "paysim_model.pkl"), "paysim_model.joblib"],
    "ieee": [os.getenv("IEEE_MODEL", "ieee_model.pkl"), "ieee_model.joblib"],
    "sparkov": [os.getenv("SPARKOV_MODEL", "sparkov_model.pkl"), "sparkov_model.joblib",
                "fraud_detection_model.pkl"],
}
# Demo data is in INR but Sparkov / IEEE-CIS were trained on USD amounts.
USD_PER_INR = _float("USD_PER_INR", 0.012)
AMOUNT_SCALE = {
    "paysim": _float("PAYSIM_AMOUNT_SCALE", 1.0),
    "sparkov": _float("SPARKOV_AMOUNT_SCALE", USD_PER_INR),
    "ieee": _float("IEEE_AMOUNT_SCALE", USD_PER_INR),
}

# ---------------------------------------------------------------- legacy "static rules" (comparison only)
RULE_AMOUNT_THRESHOLD = 100000
RULE_VELOCITY_THRESHOLD = 15

# ---------------------------------------------------------------- fusion
DEFAULT_WEIGHTS = {"model": 0.30, "behavior": 0.30, "network": 0.25, "anomaly": 0.15}
ALERT_THRESHOLD = 0.40
CRITICAL_THRESHOLD = 0.80
HIGH_THRESHOLD = 0.60
MEDIUM_THRESHOLD = 0.30   # below this a transaction is "Low risk"

# ---------------------------------------------------------------- uploads
MAX_UPLOAD_MB = _float("MAX_UPLOAD_MB", 25)
MAX_UPLOAD_ROWS = int(_float("MAX_UPLOAD_ROWS", 200000))

COUNTRY_COORDS = {
    "IN": (17.3850, 78.4867), "AE": (25.2048, 55.2708), "SG": (1.3521, 103.8198),
    "NG": (6.5244, 3.3792), "GB": (51.5074, -0.1278), "US": (40.7128, -74.0060),
    "FR": (48.8566, 2.3522), "RU": (55.7558, 37.6173), "CN": (39.9042, 116.4074),
    "HK": (22.3193, 114.1694), "DE": (52.52, 13.405), "BR": (-23.5505, -46.6333),
}

FRONTEND_ORIGINS = [o.strip() for o in os.getenv(
    "FRONTEND_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://localhost:8080").split(",") if o.strip()]
