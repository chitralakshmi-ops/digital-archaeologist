from flask import Flask
from flask_cors import CORS

from .config import Config


def create_app(config_class: type[Config] = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    CORS(app, resources={r"/api/*": {"origins": config_class.cors_origins()}})

    from .api.health import bp as health_bp
    from .api.investigations import bp as investigations_bp

    app.register_blueprint(health_bp, url_prefix="/api")
    app.register_blueprint(investigations_bp, url_prefix="/api")

    @app.errorhandler(404)
    def not_found(_error):
        return {
            "error": {
                "code": "not_found",
                "message": "The requested endpoint does not exist.",
            }
        }, 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return {
            "error": {
                "code": "method_not_allowed",
                "message": "The requested method is not allowed for this endpoint.",
            }
        }, 405

    return app
