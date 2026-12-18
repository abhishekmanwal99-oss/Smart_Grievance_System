import atexit
import os
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, jsonify, render_template
from flask_login import current_user
from config import Config
from extensions import csrf, db, login_manager
from utils.auth_decorators import get_dashboard_url
from utils.time_utils import format_ist, utc_now


def _start_sla_scheduler(app):
    """
    Start APScheduler to run SLA checks every 5 minutes without duplicating
    across Flask debug reloader processes or pytest runs.
    """
    if app.config.get("TESTING"):
        return None

    # In Flask debug reloader mode, only the child serving process has WERKZEUG_RUN_MAIN=true
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return None

    interval_minutes = app.config.get("SLA_CHECK_INTERVAL_MINUTES", 5)
    scheduler = BackgroundScheduler(daemon=True)

    def _scheduled_job():
        from services.sla_service import run_sla_check

        with app.app_context():
            run_sla_check()

    scheduler.add_job(
        func=_scheduled_job,
        trigger="interval",
        minutes=interval_minutes,
        id="sla_monitor_job",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.start()
    atexit.register(lambda: scheduler.shutdown(wait=False) if scheduler.running else None)
    return scheduler


def create_app(config_class=Config):
    """Application factory that configures Flask, SQLite, auth, CSRF, and blueprints."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Ensure required runtime directories exist
    os.makedirs(os.path.join(app.root_path, "instance"), exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["QR_FOLDER"], exist_ok=True)

    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    # Register models and user loader for Flask-Login
    with app.app_context():
        import models  # noqa: F401
        from models import User

        @login_manager.user_loader
        def load_user(user_id):
            if user_id and str(user_id).isdigit():
                return db.session.get(User, int(user_id))
            return None

    # Register Jinja filters & template helpers
    from services.sla_service import get_sla_status_info

    app.jinja_env.filters["format_ist"] = format_ist
    app.jinja_env.globals["get_dashboard_url"] = get_dashboard_url
    app.jinja_env.globals["now_ist"] = lambda: format_ist(utc_now())
    app.jinja_env.globals["get_sla_status_info"] = get_sla_status_info

    @app.context_processor
    def inject_notifications():
        from models import Notification

        if current_user.is_authenticated:
            unread_count = Notification.query.filter_by(
                user_id=current_user.id, is_read=False
            ).count()
            recent_notifs = (
                Notification.query.filter_by(user_id=current_user.id)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(5)
                .all()
            )
            return {
                "unread_notifications_count": unread_count,
                "recent_notifications": recent_notifs,
            }
        return {"unread_notifications_count": 0, "recent_notifications": []}

    # Register Blueprints
    from routes.admin_routes import admin_bp
    from routes.auth_routes import auth_bp
    from routes.complaint_routes import complaint_bp
    from routes.notification_routes import notif_bp
    from routes.staff_routes import staff_bp
    from routes.student_routes import student_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(complaint_bp)
    app.register_blueprint(notif_bp)

    # Start background SLA monitoring scheduler
    scheduler = _start_sla_scheduler(app)
    app.extensions["sla_scheduler"] = scheduler

    # Preserved Phase 1 JSON Health-Check Endpoint
    @app.route("/health")
    def health():
        now_utc = utc_now()
        return jsonify(
            {
                "status": "ok",
                "phase": "Phase 6 - Analytics, Reporting & Complete System Ready",
                "app_base_url": app.config["APP_BASE_URL"],
                "sla_demo_mode_enabled": app.config["ENABLE_SLA_DEMO_MODE"],
                "server_time_utc": now_utc.isoformat() + "Z",
                "display_time_ist": format_ist(now_utc),
            }
        )

    # Friendly Error Pages
    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def file_too_large(_error):
        return render_template("errors/413.html"), 413

    @app.errorhandler(500)
    def server_error(_error):
        return render_template("errors/500.html"), 500

    return app


app = create_app()

if __name__ == "__main__":
    # Bind to 0.0.0.0 so mobile devices on the same Wi-Fi can scan QR codes
    app.run(host="0.0.0.0", port=5000, debug=True)
