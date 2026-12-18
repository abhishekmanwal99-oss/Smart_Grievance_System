import os
import socket
from dotenv import load_dotenv

# Base directory of the project (c:\Smart_Grievance_System)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Load environment variables from .env if present
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _parse_bool(value, default=False):
    """Safely convert environment string values to boolean."""
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _detect_default_base_url():
    """
    Detect the machine's local network IP so mobile phones on the same Wi-Fi
    can scan QR codes without hardcoding localhost.
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("10.255.255.255", 1))
        lan_ip = sock.getsockname()[0]
        sock.close()
        if lan_ip and not lan_ip.startswith("127."):
            return f"http://{lan_ip}:5000"
    except OSError:
        pass
    return "http://127.0.0.1:5000"


class Config:
    """Central application configuration."""

    # Security key for sessions and CSRF tokens
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

    # SQLite database stored inside the instance/ directory
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(BASE_DIR, 'instance', 'grievance.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Configurable base URL for mobile QR scanning (never hardcode localhost)
    # Set APP_BASE_URL in .env to override (e.g. https://grievance.university.edu)
    APP_BASE_URL = (os.environ.get("APP_BASE_URL") or _detect_default_base_url()).rstrip("/")

    # File upload & QR storage settings
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
    QR_FOLDER = os.path.join(BASE_DIR, "static", "qr_codes")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB limit
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "pdf"}

    # SLA defaults (used for seeding and fallback)
    DEFAULT_SLA_HOURS = {
        "High": 24,
        "Medium": 72,   # 3 days
        "Low": 168,     # 7 days
    }
    SLA_WARNING_PERCENTAGE = 75
    DEFAULT_HOD_RESPONSE_HOURS = 24
    SLA_CHECK_INTERVAL_MINUTES = 5

    # SLA Demo Mode is strictly disabled in normal operation.
    # Can only be enabled via server environment configuration and accessed by Admin.
    ENABLE_SLA_DEMO_MODE = _parse_bool(os.environ.get("ENABLE_SLA_DEMO_MODE"), default=False)
