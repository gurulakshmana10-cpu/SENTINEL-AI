"""Flask application factory for SENTINEL AI."""

from typing import Optional

from flask import Flask, jsonify

from app.config import Config
from app.database import init_db
from app.monitoring import MonitoringScheduler
from app.routes import bp


def create_app(config_object: Optional[type] = None) -> Flask:
    """Create and configure the SENTINEL AI Flask application."""
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    cfg = config_object or Config
    app.config.from_object(cfg)

    init_db(
        db_path=str(app.config["DATABASE_PATH"]),
        default_interval=int(app.config.get("DEFAULT_MONITORING_INTERVAL", 15)),
        request_timeout=int(app.config.get("DEFAULT_REQUEST_TIMEOUT", 8)),
    )

    app.register_blueprint(bp)

    scheduler = MonitoringScheduler(
        db_path=str(app.config["DATABASE_PATH"]),
        api_key=app.config.get("ADAPTION_API_KEY"),
        model=str(app.config.get("ADAPTION_MODEL", "qwen3.5-397b")),
        demo_service_url=str(app.config.get("DEMO_SERVICE_URL", "http://127.0.0.1:5050")),
        tick_seconds=float(app.config.get("MONITORING_SCHEDULER_TICK", 2.0)),
    )
    app.extensions["monitoring_scheduler"] = scheduler

    if app.config.get("ENABLE_BACKGROUND_SCHEDULER", True) and not app.config.get("TESTING", False):
        scheduler.start()

    @app.errorhandler(404)
    def handle_404(_err):
        return jsonify({"error": "Resource not found."}), 404

    @app.errorhandler(500)
    def handle_500(_err):
        return jsonify({"error": "An internal server error occurred."}), 500

    return app
