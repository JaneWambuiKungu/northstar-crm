"""GET /healthz: Azure App Service calls this every minute. 200 means the
app is running and can reach its database; anything else and Azure stops
sending users to this instance and eventually restarts it."""
from flask import Blueprint, jsonify
from sqlalchemy import text

from app.models import db

health_bp = Blueprint("health", __name__)


@health_bp.route("/healthz")
def healthz():
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        return jsonify(status="database unreachable"), 503
    return jsonify(status="ok")
