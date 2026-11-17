from flask import Flask
from flask_login import LoginManager
from flask_migrate import Migrate

from app.config import get_config
from app.models import db, User

login_manager = LoginManager()
migrate = Migrate()


def create_app():
    app = Flask(__name__)
    app.config.from_object(get_config())

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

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

    return app
