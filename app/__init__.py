import logging
import os

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from app.config import get_config
from app.models import db, User

login_manager = LoginManager()
migrate = Migrate()
# Cross-site request forgery protection: every POST must carry a secret
# token that only our own pages know (forms: a hidden field; JavaScript: the
# X-CSRFToken header, read from the meta tag in layout.html).
csrf = CSRFProtect()
_monitoring_started = False


def _start_monitoring():
    """Send requests, errors, slow database calls and log lines to Azure
    Application Insights, when Azure gives us its connection string.
    Must run before Flask() is created so Flask is instrumented. Once per
    process; never on a laptop or in tests (no connection string there)."""
    global _monitoring_started
    if _monitoring_started or not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        return
    from azure.monitor.opentelemetry import configure_azure_monitor
    configure_azure_monitor(logger_name="app")
    _monitoring_started = True


def create_app(config_overrides=None):
    """Build the app. config_overrides (used by tests) are applied before
    the database is connected, so a test can point at its own database."""
    _start_monitoring()
    app = Flask(__name__)
    app.config.from_object(get_config())
    if config_overrides:
        app.config.update(config_overrides)

    if app.config["DEV_LOGIN_ENABLED"] and app.config["IS_PRODUCTION"]:
        raise RuntimeError(
            "DEV_LOGIN_ENABLED=true is not allowed when FLASK_ENV=production."
        )
    if app.config["IS_PRODUCTION"]:
        _check_production_config(app.config)
        # INFO and above reach App Service logs and Application Insights
        # (exports, sign-ins and role changes are logged at INFO).
        app.logger.setLevel(logging.INFO)
        # Azure's front end terminates HTTPS and forwards plain HTTP with
        # X-Forwarded-* headers. ProxyFix trusts one such hop so that
        # url_for(..., _external=True) builds https:// links, which the
        # Entra ID redirect URI must match exactly.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    from app import audit as _audit  # noqa: F401  registers the automatic change-history hook
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"

    from app.security import init_security
    init_security(app)

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        # A deactivated person is signed out on their very next click.
        return user if user is not None and user.is_active else None

    from app.auth import auth_bp
    from app.routes.opportunities import opportunities_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.views import views_bp
    from app.routes.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(opportunities_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(views_bp)
    app.register_blueprint(admin_bp)

    from app.routes.records import records_bp
    app.register_blueprint(records_bp)

    from app.routes.tasks import tasks_bp, open_task_counts
    app.register_blueprint(tasks_bp)

    from app.routes.team import team_bp
    app.register_blueprint(team_bp)

    from app.routes.export import export_bp
    app.register_blueprint(export_bp)

    @app.template_filter("local")
    def _local_time(value, fmt="%d %b %Y %H:%M"):
        """Show a stored UTC time in the office's time zone."""
        from datetime import timezone as _tz
        from app.models import LOCAL_TZ
        if value is None:
            return "—"
        if value.tzinfo is None:
            value = value.replace(tzinfo=_tz.utc)
        return value.astimezone(LOCAL_TZ).strftime(fmt)

    @app.context_processor
    def _task_badge():
        # Lazy: only runs the count if a template actually shows the badge.
        from flask_login import current_user
        return {"my_task_counts": lambda: open_task_counts(current_user)}

    from app.health import health_bp
    app.register_blueprint(health_bp)

    from app.routes.admin import grant_admin_command
    app.cli.add_command(grant_admin_command)

    from app.reporting_cli import reporting_reader_command
    app.cli.add_command(reporting_reader_command)

    if not app.config["IS_PRODUCTION"]:
        from app.sql_cli import sql_command
        app.cli.add_command(sql_command)

    if app.config["DEV_LOGIN_ENABLED"]:
        from app.dev_auth import dev_auth_bp, create_dev_users
        app.register_blueprint(dev_auth_bp)
        app.cli.add_command(create_dev_users)
        from app.demo_data import demo_data_command
        app.cli.add_command(demo_data_command)
        login_manager.login_view = "dev_auth.login"

    return app


def _check_production_config(config):
    """Refuse to start in production with settings that would be unsafe.
    Failing loudly at start is far better than running with a guessable
    session key or quietly writing to the wrong database."""
    problems = []
    if config["SECRET_KEY"] in ("", "dev-only-change-me") or len(config["SECRET_KEY"]) < 32:
        problems.append("SECRET_KEY must be set to a random value of at least 32 characters")
    uri = config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("postgresql") or "localhost" in uri:
        problems.append("DATABASE_URL must point at the production Postgres server")
    if not config["SESSION_COOKIE_SECURE"]:
        problems.append("SESSION_COOKIE_SECURE must be true")
    if problems:
        raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))
