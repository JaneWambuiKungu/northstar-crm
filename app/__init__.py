from flask import Flask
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


def create_app(config_overrides=None):
    """Build the app. config_overrides (used by tests) are applied before
    the database is connected, so a test can point at its own database."""
    app = Flask(__name__)
    app.config.from_object(get_config())
    if config_overrides:
        app.config.update(config_overrides)

    if app.config["DEV_LOGIN_ENABLED"] and app.config["IS_PRODUCTION"]:
        raise RuntimeError(
            "DEV_LOGIN_ENABLED=true is not allowed when FLASK_ENV=production."
        )

    db.init_app(app)
    from app import audit as _audit  # noqa: F401  registers the automatic change-history hook
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"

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

    from app.routes.admin import grant_admin_command
    app.cli.add_command(grant_admin_command)

    if not app.config["IS_PRODUCTION"]:
        from app.sql_cli import sql_command
        app.cli.add_command(sql_command)

    if app.config["DEV_LOGIN_ENABLED"]:
        from app.dev_auth import dev_auth_bp, create_dev_users
        app.register_blueprint(dev_auth_bp)
        app.cli.add_command(create_dev_users)
        login_manager.login_view = "dev_auth.login"

    return app
