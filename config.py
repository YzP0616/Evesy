import os
import secrets
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


class Config:
    """Application configuration loaded from environment variables."""

    BASE_DIR = BASE_DIR
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    # Storage paths
    DATABASE_DIR = os.path.join(BASE_DIR, "database")
    DATABASE_PATH = os.path.join(DATABASE_DIR, "event_registration.db")
    QR_CODES_DIR = os.path.join(BASE_DIR, "static", "qr_codes")

    # Cookie & Session Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Gmail SMTP Configuration
    MAIL_SERVER = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "").strip()
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "").strip()

    # Initial Admin Seeding (used only when admins table is empty)
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "").strip()
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()

    # Event Metadata
    EVENT_NAME = os.getenv("EVENT_NAME", "Evesy Tech & Innovation Summit 2026")
    EVENT_DATE = os.getenv("EVENT_DATE", "December 15, 2026")
    EVENT_TIME = os.getenv("EVENT_TIME", "9:00 AM - 5:00 PM")
    EVENT_VENUE = os.getenv("EVENT_VENUE", "University Convention Hall, Main Campus")
