"""
Configuration loaded from environment variables.

Nothing secret is hardcoded. Azure App Service injects these as App Settings;
locally they come from a .env file (see .env.example) loaded via python-dotenv.
"""
import os
from datetime import timedelta

from dotenv import load_dotenv

# Load a local .env file into the process environment. In Azure App Service
# these same names are injected directly as App Settings, so this is a no-op
# there (no .env file is deployed) and only matters for local/dev runs.
load_dotenv()


class Config:
    # --- Database -----------------------------------------------------
    # Azure Postgres Flexible Server connection string, e.g.:
    # postgresql://user:password@host:5432/northstar?sslmode=require
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "postgresql://northstar:northstar@localhost:5432/northstar"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Flask / session -------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "true").lower() == "true"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Signed out after 8 hours without a click (renewed on every request,
    # see app/security.py). A forgotten open laptop doesn't stay signed in.
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # --- Entra ID (Azure AD) SSO -----------------------------------------
    # From the App Registration created in CRAG's Entra ID tenant.
    AAD_CLIENT_ID = os.environ.get("AAD_CLIENT_ID", "")
    AAD_CLIENT_SECRET = os.environ.get("AAD_CLIENT_SECRET", "")
    AAD_TENANT_ID = os.environ.get("AAD_TENANT_ID", "")
    AAD_AUTHORITY = f"https://login.microsoftonline.com/{AAD_TENANT_ID}" if AAD_TENANT_ID else ""
    AAD_REDIRECT_PATH = "/auth/callback"
    AAD_SCOPE = ["User.Read"]

    # --- Management bypass group -----------------------------------------
    # Entra ID security-group object IDs whose members see everything
    # (Bob + leadership), regardless of Solution Area / AM restriction.
    MANAGEMENT_GROUP_IDS = [
        g.strip() for g in os.environ.get("MANAGEMENT_GROUP_IDS", "").split(",") if g.strip()
    ]

    # --- Local development sign-in -----------------------------------------
    # Lets you run the app on a laptop before Entra ID is set up.
    # Never enable in Azure: create_app() refuses to start if you try.
    DEV_LOGIN_ENABLED = os.environ.get("DEV_LOGIN_ENABLED", "false").lower() == "true"
    IS_PRODUCTION = os.environ.get("FLASK_ENV", "development") == "production"

    # --- Money ----------------------------------------------------------------
    # Every money cell in the source workbook is formatted "$"#,##0.00, and
    # its Summary tab prints totals in $, so amounts are US dollars.
    CURRENCY = os.environ.get("CURRENCY", "USD")



class DevConfig(Config):
    DEBUG = True
    SESSION_COOKIE_SECURE = False


class ProdConfig(Config):
    DEBUG = False


def get_config():
    env = os.environ.get("FLASK_ENV", "development")
    return ProdConfig if env == "production" else DevConfig
