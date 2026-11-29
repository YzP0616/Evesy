import argparse
import csv
import getpass
import hmac
import io
import math
import os
import re
import secrets
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

import database
import email_service
import qr_generator
from config import Config

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
PHONE_ALLOWED_REGEX = re.compile(r"^[0-9+\-\s().]{7,25}$")


def create_app(test_config=None):
    """Application factory for the Evesy Event Registration & Attendance System."""
    app = Flask(__name__)
    app.config.from_object(Config)
    app.debug = False

    if test_config:
        app.config.update(test_config)

    # Trust reverse-proxy headers (Vercel HTTPS termination)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    def get_db_path():
        if test_config and "DATABASE_PATH" in test_config and "DATABASE_URL" not in test_config:
            return app.config["DATABASE_PATH"]
        if database.is_postgres(database_url=app.config.get("DATABASE_URL")):
            return None
        return app.config["DATABASE_PATH"]

    def get_database_url():
        if test_config and "DATABASE_PATH" in test_config and "DATABASE_URL" not in test_config:
            return ""
        return app.config.get("DATABASE_URL", "")

    def get_qr_dir():
        return app.config["QR_CODES_DIR"]

    use_pg = database.is_postgres(db_path=get_db_path(), database_url=get_database_url())

    if app.config.get("IS_PRODUCTION") and not app.config.get("HAS_EXPLICIT_SECRET_KEY"):
        app.logger.warning(
            "SECRET_KEY is not set in production. Sessions will not persist across serverless instances."
        )

    if not use_pg:
        os.makedirs(app.config["QR_CODES_DIR"], exist_ok=True)
        database.init_db(db_path=get_db_path(), database_url="")
    else:
        try:
            database.init_db(database_url=get_database_url())
        except Exception as exc:
            app.logger.warning("Deferred PostgreSQL init during startup: %s", type(exc).__name__)

    # ------------------------------------------------------------------
    # Security Headers, CSRF Protection & Template Context
    # ------------------------------------------------------------------
    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def get_csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_urlsafe(32)
        return session["_csrf_token"]

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": get_csrf_token(),
            "event_name": app.config.get("EVENT_NAME", Config.EVENT_NAME),
            "event_date": app.config.get("EVENT_DATE", Config.EVENT_DATE),
            "event_time": app.config.get("EVENT_TIME", Config.EVENT_TIME),
            "event_venue": app.config.get("EVENT_VENUE", Config.EVENT_VENUE),
            "admin_username": session.get("admin_username"),
        }

    @app.before_request
    def verify_csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            session_token = session.get("_csrf_token")
            submitted_token = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRF-Token")
                or ""
            )
            if not session_token or not hmac.compare_digest(
                str(session_token), str(submitted_token)
            ):
                if request.path.startswith("/api/"):
                    return (
                        jsonify(
                            {
                                "status": "error",
                                "message": "Security token expired. Please reload the page and try again.",
                            }
                        ),
                        403,
                    )
                flash(
                    "Your session security token expired. Please try submitting again.",
                    "error",
                )
                return redirect(request.referrer or url_for("register_page")), 403

    # ------------------------------------------------------------------
    # Authentication Decorator
    # ------------------------------------------------------------------
    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("admin_id"):
                if request.path.startswith("/api/"):
                    return (
                        jsonify(
                            {
                                "status": "error",
                                "message": "Administrator authentication required.",
                            }
                        ),
                        401,
                    )
                flash("Please sign in as an administrator to access that page.", "warning")
                return redirect(url_for("admin_login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    # ------------------------------------------------------------------
    # Validation & Formatting Helpers
    # ------------------------------------------------------------------
    def validate_registration_input(form):
        errors = {}
        full_name = form.get("full_name", "").strip()
        email = form.get("email", "").strip().lower()
        organization = form.get("organization", "").strip()
        contact_number = form.get("contact_number", "").strip()

        if not full_name:
            errors["full_name"] = "Full name is required."
        elif len(full_name) < 2 or len(full_name) > 120:
            errors["full_name"] = "Full name must be between 2 and 120 characters."

        if not email:
            errors["email"] = "Email address is required."
        elif len(email) > 150 or not EMAIL_REGEX.match(email):
            errors["email"] = "Please enter a valid email address."

        if not organization:
            errors["organization"] = "Organization / School / Company is required."
        elif len(organization) < 2 or len(organization) > 150:
            errors["organization"] = (
                "Organization must be between 2 and 150 characters."
            )

        digits_only = re.sub(r"\D", "", contact_number)
        if not contact_number:
            errors["contact_number"] = "Contact number is required."
        elif not PHONE_ALLOWED_REGEX.match(contact_number) or not (
            7 <= len(digits_only) <= 15
        ):
            errors["contact_number"] = (
                "Please enter a valid contact number (7 to 15 digits)."
            )

        cleaned = {
            "full_name": full_name,
            "email": email,
            "organization": organization,
            "contact_number": contact_number,
        }
        return cleaned, errors

    def _safe_csv_cell(value):
        """Prevent spreadsheet formula injection when exporting CSV."""
        text = "" if value is None else str(value)
        if text.startswith(("=", "+", "-", "@")):
            return "'" + text
        return text

    def _serialize_participant_for_scanner(participant):
        """Return participant fields needed by the authenticated admin scanner UI."""
        return {
            "registration_id": participant["registration_id"],
            "full_name": participant["full_name"],
            "organization": participant["organization"],
            "attendance_status": participant["attendance_status"],
            "check_in_time": participant["check_in_time"],
            "registration_date": participant["registration_date"],
        }

    # ------------------------------------------------------------------
    # Health Check & Public Routes
    # ------------------------------------------------------------------
    @app.route("/health", methods=["GET"])
    def health_check():
        db_path = get_db_path()
        db_url = get_database_url()
        backend = "postgresql" if database.is_postgres(db_path=db_path, database_url=db_url) else "sqlite"
        try:
            database.check_db_health(db_path=db_path, database_url=db_url)
            return jsonify({"status": "ok", "database": "ok", "backend": backend}), 200
        except Exception:
            return jsonify({"status": "degraded", "database": "error", "backend": backend}), 503

    @app.route("/", methods=["GET"])
    def register_page():
        return render_template("register.html", form_data={}, errors={})

    @app.route("/register", methods=["POST"])
    def register_submit():
        db_path = get_db_path()
        db_url = get_database_url()
        cleaned, errors = validate_registration_input(request.form)

        if not errors and database.email_exists(
            cleaned["email"], db_path=db_path, database_url=db_url
        ):
            errors["email"] = (
                "This email address is already registered for the event."
            )

        if errors:
            return (
                render_template(
                    "register.html",
                    form_data=cleaned,
                    errors=errors,
                ),
                400,
            )

        # Generate unique registration ID and cryptographically random QR token
        registration_id = qr_generator.generate_registration_id()
        while database.registration_id_exists(
            registration_id, db_path=db_path, database_url=db_url
        ):
            registration_id = qr_generator.generate_registration_id()

        qr_token = qr_generator.generate_qr_token()
        qr_bytes = qr_generator.generate_qr_bytes(qr_token)

        # Persist PNG to local disk only in local non-serverless development
        save_local_qr = not (app.config.get("IS_PRODUCTION") or os.getenv("VERCEL") == "1")
        qr_rel_path = qr_generator.generate_qr_code(
            qr_token=qr_token,
            registration_id=registration_id,
            output_dir=get_qr_dir(),
            save_to_disk=save_local_qr,
        )

        try:
            participant = database.create_participant(
                registration_id=registration_id,
                full_name=cleaned["full_name"],
                email=cleaned["email"],
                organization=cleaned["organization"],
                contact_number=cleaned["contact_number"],
                qr_token=qr_token,
                qr_code_path=qr_rel_path,
                email_status="Pending",
                db_path=db_path,
                database_url=db_url,
            )
        except database.DuplicateRecordError:
            if save_local_qr:
                orphan_file = os.path.join(app.static_folder, qr_rel_path)
                if os.path.isfile(orphan_file):
                    os.remove(orphan_file)
            errors["email"] = "This email address is already registered for the event."
            return (
                render_template(
                    "register.html",
                    form_data=cleaned,
                    errors=errors,
                ),
                409,
            )

        # Trigger automated confirmation email using in-memory QR PNG bytes
        email_ok, email_status = email_service.send_confirmation_email(
            participant, qr_bytes=qr_bytes
        )
        database.update_email_status(
            registration_id, email_status, db_path=db_path, database_url=db_url
        )

        session["last_email_status"] = email_status
        session["last_email_ok"] = email_ok
        return redirect(url_for("registration_success", registration_id=registration_id))

    @app.route("/success/<registration_id>", methods=["GET"])
    def registration_success(registration_id):
        participant = database.get_participant_by_registration_id(
            registration_id, db_path=get_db_path(), database_url=get_database_url()
        )
        if not participant:
            abort(404)

        # Only expose non-sensitive ticket display fields on this public page
        ticket = {
            "registration_id": participant["registration_id"],
            "full_name": participant["full_name"],
            "qr_code_path": participant["qr_code_path"],
            "registration_date": participant["registration_date"],
            "email_status": participant["email_status"],
        }
        return render_template("success.html", ticket=ticket)

    @app.route("/qr-image/<registration_id>", methods=["GET"])
    def qr_image(registration_id):
        """Render the participant's QR PNG in memory from its stored token."""
        participant = database.get_participant_by_registration_id(
            registration_id, db_path=get_db_path(), database_url=get_database_url()
        )
        if not participant:
            abort(404)

        qr_bytes = qr_generator.generate_qr_bytes(participant["qr_token"])
        response = send_file(
            io.BytesIO(qr_bytes),
            mimetype="image/png",
            download_name=f"{participant['registration_id']}.png",
        )
        response.headers["Cache-Control"] = "private, max-age=300"
        return response

    @app.route("/download-qr/<registration_id>", methods=["GET"])
    def download_qr(registration_id):
        participant = database.get_participant_by_registration_id(
            registration_id, db_path=get_db_path(), database_url=get_database_url()
        )
        if not participant:
            abort(404)

        qr_bytes = qr_generator.generate_qr_bytes(participant["qr_token"])
        return send_file(
            io.BytesIO(qr_bytes),
            mimetype="image/png",
            as_attachment=True,
            download_name=f"Evesy_Ticket_{participant['registration_id']}.png",
        )

    # ------------------------------------------------------------------
    # Admin Authentication Routes
    # ------------------------------------------------------------------
    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        if session.get("admin_id"):
            return redirect(url_for("admin_dashboard"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                flash("Please enter both username and password.", "error")
                return render_template("login.html", username=username), 400

            admin = database.get_admin_by_username(
                username, db_path=get_db_path(), database_url=get_database_url()
            )
            if not admin or not check_password_hash(admin["password_hash"], password):
                flash("Invalid username or password.", "error")
                return render_template("login.html", username=username), 401

            # Establish authenticated admin session and rotate CSRF token
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            session["_csrf_token"] = secrets.token_urlsafe(32)

            next_url = request.args.get("next") or request.form.get("next") or ""
            if next_url.startswith("/admin/"):
                return redirect(next_url)
            return redirect(url_for("admin_dashboard"))

        return render_template("login.html", username="")

    @app.route("/admin/logout", methods=["GET"])
    def admin_logout():
        session.clear()
        flash("You have been logged out securely.", "success")
        return redirect(url_for("admin_login"))

    # ------------------------------------------------------------------
    # Protected Admin Pages
    # ------------------------------------------------------------------
    @app.route("/admin/dashboard", methods=["GET"])
    @admin_required
    def admin_dashboard():
        stats = database.get_dashboard_stats(
            db_path=get_db_path(), database_url=get_database_url()
        )
        recent_activity = database.get_recent_activity(
            limit=8, db_path=get_db_path(), database_url=get_database_url()
        )
        return render_template(
            "dashboard.html",
            stats=stats,
            recent_activity=recent_activity,
        )

    @app.route("/admin/participants", methods=["GET"])
    @admin_required
    def admin_participants():
        search = request.args.get("q", "").strip()
        status = request.args.get("status", "all").strip()
        sort = request.args.get("sort", "newest").strip()
        try:
            page = max(int(request.args.get("page", 1)), 1)
        except ValueError:
            page = 1

        per_page = 10
        participants, total_count = database.list_participants(
            search=search,
            status=status,
            sort=sort,
            page=page,
            per_page=per_page,
            db_path=get_db_path(),
            database_url=get_database_url(),
        )
        total_pages = max(math.ceil(total_count / per_page), 1)
        if page > total_pages:
            page = total_pages
            participants, total_count = database.list_participants(
                search=search,
                status=status,
                sort=sort,
                page=page,
                per_page=per_page,
                db_path=get_db_path(),
                database_url=get_database_url(),
            )

        return render_template(
            "participants.html",
            participants=participants,
            total_count=total_count,
            page=page,
            total_pages=total_pages,
            search=search,
            status=status,
            sort=sort,
        )

    @app.route("/admin/scanner", methods=["GET"])
    @admin_required
    def admin_scanner():
        stats = database.get_dashboard_stats(
            db_path=get_db_path(), database_url=get_database_url()
        )
        return render_template("scanner.html", stats=stats)

    @app.route("/admin/attendance", methods=["GET"])
    @admin_required
    def admin_attendance():
        status = request.args.get("status", "all").strip()
        search = request.args.get("q", "").strip()
        records = database.get_attendance_records(
            status=status,
            search=search,
            db_path=get_db_path(),
            database_url=get_database_url(),
        )
        stats = database.get_dashboard_stats(
            db_path=get_db_path(), database_url=get_database_url()
        )
        return render_template(
            "attendance.html",
            records=records,
            status=status,
            search=search,
            stats=stats,
        )

    @app.route("/admin/export", methods=["GET"])
    @admin_required
    def admin_export():
        status = request.args.get("status", "all").strip()
        search = request.args.get("q", "").strip()
        records = database.get_attendance_records(
            status=status,
            search=search,
            db_path=get_db_path(),
            database_url=get_database_url(),
        )

        output = io.StringIO()
        output.write("\ufeff")  # UTF-8 BOM for Microsoft Excel compatibility
        writer = csv.writer(output)
        writer.writerow(
            [
                "Registration ID",
                "Full Name",
                "Email Address",
                "Organization",
                "Contact Number",
                "Registration Date",
                "Attendance Status",
                "Check-in Time",
                "Email Status",
            ]
        )

        for r in records:
            writer.writerow(
                [
                    _safe_csv_cell(r["registration_id"]),
                    _safe_csv_cell(r["full_name"]),
                    _safe_csv_cell(r["email"]),
                    _safe_csv_cell(r["organization"]),
                    _safe_csv_cell(r["contact_number"]),
                    _safe_csv_cell(r["registration_date"]),
                    _safe_csv_cell(r["attendance_status"]),
                    _safe_csv_cell(r["check_in_time"] or "—"),
                    _safe_csv_cell(r["email_status"]),
                ]
            )

        csv_data = output.getvalue()
        return Response(
            csv_data,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": "attachment; filename=evesy_attendance_report.csv"
            },
        )

    # ------------------------------------------------------------------
    # Protected API Endpoints for Attendance Verification
    # ------------------------------------------------------------------
    @app.route("/api/verify-qr", methods=["POST"])
    @admin_required
    def api_verify_qr():
        payload = request.get_json(silent=True) or {}
        qr_token = str(payload.get("qr_token", "")).strip()

        if not qr_token:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Invalid QR Code – Empty token received.",
                    }
                ),
                400,
            )

        try:
            result_status, participant = database.check_in_by_qr_token(
                qr_token, db_path=get_db_path(), database_url=get_database_url()
            )
        except Exception:
            app.logger.exception("Database error during QR check-in")
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "Database error occurred while verifying QR code. Please try again.",
                    }
                ),
                500,
            )

        if result_status == "not_found":
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Invalid QR Code – Participant Not Found.",
                    }
                ),
                404,
            )

        stats = database.get_dashboard_stats(
            db_path=get_db_path(), database_url=get_database_url()
        )

        if result_status == "already_checked_in":
            return (
                jsonify(
                    {
                        "status": "already_checked_in",
                        "message": f"Already Checked In at {participant['check_in_time']}.",
                        "participant": _serialize_participant_for_scanner(participant),
                        "stats": stats,
                    }
                ),
                200,
            )

        return (
            jsonify(
                {
                    "status": "checked_in",
                    "message": "Check-in successful! Participant verified.",
                    "participant": _serialize_participant_for_scanner(participant),
                    "stats": stats,
                }
            ),
            200,
        )

    @app.route("/api/manual-checkin", methods=["POST"])
    @admin_required
    def api_manual_checkin():
        payload = request.get_json(silent=True) or {}
        registration_id = str(payload.get("registration_id", "")).strip()

        if not registration_id:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Please enter a Registration ID.",
                    }
                ),
                400,
            )

        try:
            result_status, participant = database.check_in_by_registration_id(
                registration_id, db_path=get_db_path(), database_url=get_database_url()
            )
        except Exception:
            app.logger.exception("Database error during manual check-in")
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "Database error occurred during manual check-in. Please try again.",
                    }
                ),
                500,
            )

        if result_status == "not_found":
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Registration ID Not Found.",
                    }
                ),
                404,
            )

        stats = database.get_dashboard_stats(
            db_path=get_db_path(), database_url=get_database_url()
        )

        if result_status == "already_checked_in":
            return (
                jsonify(
                    {
                        "status": "already_checked_in",
                        "message": f"Already Checked In at {participant['check_in_time']}.",
                        "participant": _serialize_participant_for_scanner(participant),
                        "stats": stats,
                    }
                ),
                200,
            )

        return (
            jsonify(
                {
                    "status": "checked_in",
                    "message": "Manual check-in successful! Participant verified.",
                    "participant": _serialize_participant_for_scanner(participant),
                    "stats": stats,
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(404)
    def not_found(error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page or ticket you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return app


def _cli_create_admin():
    """Interactive helper to create or update an administrator account safely."""
    database.init_db()
    username = input("Admin username: ").strip()
    if not username:
        print("Error: Username cannot be empty.")
        return
    password = getpass.getpass("Admin password: ")
    if len(password) < 6:
        print("Error: Password must be at least 6 characters.")
        return
    database.create_or_update_admin(username, password)
    print(f"Administrator '{username}' saved successfully.")


app = create_app()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evesy Event Registration Server")
    parser.add_argument(
        "--create-admin",
        action="store_true",
        help="Create or update an administrator account interactively.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind")
    parser.add_argument("--port", type=int, default=5000, help="Port to listen on")
    args = parser.parse_args()

    if args.create_admin:
        _cli_create_admin()
    else:
        app.run(host=args.host, port=args.port, debug=False)
