import argparse
import csv
import getpass
import hmac
import io
import math
import os
import re
import secrets
from datetime import datetime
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
DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_REGEX = re.compile(r"^\d{2}:\d{2}$")


def create_app(test_config=None):
    """Application factory for the Evesy Multi-Event Registration & Attendance System."""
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

    seed_default = not bool(app.config.get("TESTING"))
    if not use_pg:
        os.makedirs(app.config["QR_CODES_DIR"], exist_ok=True)
        database.init_db(
            db_path=get_db_path(),
            database_url="",
            seed_default_event=seed_default,
        )
    else:
        try:
            database.init_db(
                database_url=get_database_url(),
                seed_default_event=seed_default,
            )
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
                return redirect(request.referrer or url_for("events_directory")), 403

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

    def validate_event_input(form, min_capacity=0):
        errors = {}
        name = form.get("name", "").strip()
        description = form.get("description", "").strip()
        event_date = form.get("event_date", "").strip()
        start_time = form.get("start_time", "").strip()
        end_time = form.get("end_time", "").strip()
        venue = form.get("venue", "").strip()
        status = form.get("status", "draft").strip().lower()
        capacity_raw = form.get("capacity", "").strip()

        if not name:
            errors["name"] = "Event name is required."
        elif len(name) < 3 or len(name) > 150:
            errors["name"] = "Event name must be between 3 and 150 characters."

        if len(description) > 1500:
            errors["description"] = "Description must not exceed 1500 characters."

        if not event_date or not DATE_REGEX.match(event_date):
            errors["event_date"] = "Please enter a valid event date (YYYY-MM-DD)."
        else:
            try:
                datetime.strptime(event_date, "%Y-%m-%d")
            except ValueError:
                errors["event_date"] = "Please enter a valid calendar date."

        if not start_time or not TIME_REGEX.match(start_time):
            errors["start_time"] = "Please enter a valid start time."
        if not end_time or not TIME_REGEX.match(end_time):
            errors["end_time"] = "Please enter a valid end time."
        if (
            "start_time" not in errors
            and "end_time" not in errors
            and end_time <= start_time
        ):
            errors["end_time"] = "End time must be after the start time."

        if not venue:
            errors["venue"] = "Event venue is required."
        elif len(venue) < 2 or len(venue) > 200:
            errors["venue"] = "Venue must be between 2 and 200 characters."

        if status not in database.VALID_EVENT_STATUSES:
            errors["status"] = "Please choose a valid event status."

        capacity = None
        if capacity_raw:
            try:
                capacity = int(capacity_raw)
                if capacity < 1:
                    errors["capacity"] = "Capacity must be at least 1."
                elif min_capacity and capacity < min_capacity:
                    errors["capacity"] = (
                        f"Capacity cannot be lower than current registrations ({min_capacity})."
                    )
            except ValueError:
                errors["capacity"] = "Capacity must be a whole number (or leave blank for unlimited)."

        cleaned = {
            "name": name,
            "description": description,
            "event_date": event_date,
            "start_time": start_time,
            "end_time": end_time,
            "venue": venue,
            "status": status,
            "capacity": capacity_raw,
            "capacity_int": capacity,
        }
        return cleaned, errors

    def _parse_optional_event_id(raw_value):
        if raw_value in (None, "", "all"):
            return None
        try:
            val = int(raw_value)
            return val if val > 0 else None
        except ValueError:
            return None

    def _safe_csv_cell(value):
        """Prevent spreadsheet formula injection when exporting CSV."""
        text = "" if value is None else str(value)
        if text.startswith(("=", "+", "-", "@")):
            return "'" + text
        return text

    def _serialize_participant_for_scanner(participant):
        """Return participant fields needed by the authenticated admin scanner UI."""
        return {
            "event_id": participant["event_id"],
            "event_name": participant.get("event_name", ""),
            "registration_id": participant["registration_id"],
            "full_name": participant["full_name"],
            "organization": participant["organization"],
            "attendance_status": participant["attendance_status"],
            "check_in_time": participant["check_in_time"],
            "registration_date": participant["registration_date"],
        }

    def _process_event_registration(event):
        db_path = get_db_path()
        db_url = get_database_url()

        if event["status"] != "open" or event["is_past"] or event["is_full"]:
            flash(
                "Registration is not open for this event.",
                "warning",
            )
            return (
                render_template(
                    "register.html",
                    event=event,
                    form_data={},
                    errors={},
                ),
                400,
            )

        cleaned, errors = validate_registration_input(request.form)

        if not errors and database.email_exists_for_event(
            event["id"], cleaned["email"], db_path=db_path, database_url=db_url
        ):
            errors["email"] = (
                "This email address is already registered for this event."
            )

        if errors:
            return (
                render_template(
                    "register.html",
                    event=event,
                    form_data=cleaned,
                    errors=errors,
                ),
                400,
            )

        registration_id = qr_generator.generate_registration_id()
        while database.registration_id_exists(
            registration_id, db_path=db_path, database_url=db_url
        ):
            registration_id = qr_generator.generate_registration_id()

        qr_token = qr_generator.generate_qr_token()
        qr_bytes = qr_generator.generate_qr_bytes(qr_token)

        save_local_qr = not (
            app.config.get("IS_PRODUCTION") or os.getenv("VERCEL") == "1"
        )
        qr_rel_path = qr_generator.generate_qr_code(
            qr_token=qr_token,
            registration_id=registration_id,
            output_dir=get_qr_dir(),
            save_to_disk=save_local_qr,
        )

        try:
            participant = database.create_participant(
                event_id=event["id"],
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
            errors["email"] = (
                "This email address is already registered for this event."
            )
            return (
                render_template(
                    "register.html",
                    event=event,
                    form_data=cleaned,
                    errors=errors,
                ),
                409,
            )
        except (database.EventClosedError, database.EventCapacityFullError) as exc:
            if save_local_qr:
                orphan_file = os.path.join(app.static_folder, qr_rel_path)
                if os.path.isfile(orphan_file):
                    os.remove(orphan_file)
            flash(str(exc), "warning")
            refreshed_event = database.get_event_by_id(
                event["id"], db_path=db_path, database_url=db_url
            )
            return (
                render_template(
                    "register.html",
                    event=refreshed_event or event,
                    form_data=cleaned,
                    errors={},
                ),
                400,
            )

        email_ok, email_status = email_service.send_confirmation_email(
            participant, event=event, qr_bytes=qr_bytes
        )
        database.update_email_status(
            registration_id, email_status, db_path=db_path, database_url=db_url
        )

        session["last_email_status"] = email_status
        session["last_email_ok"] = email_ok
        return redirect(url_for("registration_success", registration_id=registration_id))

    # ------------------------------------------------------------------
    # Health Check & Public Routes
    # ------------------------------------------------------------------
    @app.route("/health", methods=["GET"])
    def health_check():
        db_path = get_db_path()
        db_url = get_database_url()
        backend = (
            "postgresql"
            if database.is_postgres(db_path=db_path, database_url=db_url)
            else "sqlite"
        )
        try:
            database.check_db_health(db_path=db_path, database_url=db_url)
            return jsonify({"status": "ok", "database": "ok", "backend": backend}), 200
        except Exception:
            return jsonify({"status": "degraded", "database": "error", "backend": backend}), 503

    @app.route("/", methods=["GET"])
    def events_directory():
        """Public portal showing published events available for registration."""
        events = database.list_events(
            public_only=True, db_path=get_db_path(), database_url=get_database_url()
        )
        return render_template("events_public.html", events=events)

    @app.route("/events/<slug>/register", methods=["GET", "POST"])
    def event_register(slug):
        event = database.get_event_by_slug(
            slug, db_path=get_db_path(), database_url=get_database_url()
        )
        if not event or event["status"] == "draft":
            abort(404)

        if request.method == "POST":
            return _process_event_registration(event)

        return render_template(
            "register.html",
            event=event,
            form_data={},
            errors={},
        )

    @app.route("/register", methods=["POST"])
    def register_submit():
        """Compatibility endpoint accepting event_slug or event_id."""
        db_path = get_db_path()
        db_url = get_database_url()
        slug = request.form.get("event_slug", "").strip()
        event_id = _parse_optional_event_id(request.form.get("event_id"))

        event = None
        if slug:
            event = database.get_event_by_slug(slug, db_path=db_path, database_url=db_url)
        elif event_id:
            event = database.get_event_by_id(event_id, db_path=db_path, database_url=db_url)

        if not event or event["status"] == "draft":
            flash("Please select a valid published event to register.", "error")
            return redirect(url_for("events_directory")), 400

        return _process_event_registration(event)

    @app.route("/success/<registration_id>", methods=["GET"])
    def registration_success(registration_id):
        participant = database.get_participant_by_registration_id(
            registration_id, db_path=get_db_path(), database_url=get_database_url()
        )
        if not participant:
            abort(404)

        ticket = {
            "registration_id": participant["registration_id"],
            "full_name": participant["full_name"],
            "qr_code_path": participant["qr_code_path"],
            "registration_date": participant["registration_date"],
            "email_status": participant["email_status"],
            "event_name": participant["event_name"],
            "event_slug": participant["event_slug"],
            "event_date": database.format_event_date(participant["event_date"]),
            "event_time": database.format_event_time(
                participant["start_time"], participant["end_time"]
            ),
            "event_venue": participant["venue"],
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
    # Protected Admin Pages: Dashboard & Events Management
    # ------------------------------------------------------------------
    @app.route("/admin/dashboard", methods=["GET"])
    @admin_required
    def admin_dashboard():
        db_path = get_db_path()
        db_url = get_database_url()
        events = database.list_events(db_path=db_path, database_url=db_url)
        selected_event_id = _parse_optional_event_id(request.args.get("event_id"))
        selected_event = (
            database.get_event_by_id(selected_event_id, db_path=db_path, database_url=db_url)
            if selected_event_id
            else None
        )
        effective_event_id = selected_event["id"] if selected_event else None

        stats = database.get_dashboard_stats(
            event_id=effective_event_id, db_path=db_path, database_url=db_url
        )
        recent_activity = database.get_recent_activity(
            limit=8, event_id=effective_event_id, db_path=db_path, database_url=db_url
        )
        return render_template(
            "dashboard.html",
            stats=stats,
            recent_activity=recent_activity,
            events=events,
            selected_event=selected_event,
        )

    @app.route("/admin/events", methods=["GET"])
    @admin_required
    def admin_events():
        events = database.list_events(
            db_path=get_db_path(), database_url=get_database_url()
        )
        return render_template("events.html", events=events)

    @app.route("/admin/events/new", methods=["GET", "POST"])
    @admin_required
    def admin_event_create():
        if request.method == "POST":
            cleaned, errors = validate_event_input(request.form)
            if errors:
                return (
                    render_template(
                        "event_form.html",
                        mode="create",
                        event=None,
                        form_data=cleaned,
                        errors=errors,
                    ),
                    400,
                )

            created = database.create_event(
                name=cleaned["name"],
                description=cleaned["description"],
                event_date=cleaned["event_date"],
                start_time=cleaned["start_time"],
                end_time=cleaned["end_time"],
                venue=cleaned["venue"],
                status=cleaned["status"],
                capacity=cleaned["capacity_int"],
                db_path=get_db_path(),
                database_url=get_database_url(),
            )
            flash(f"Event '{created['name']}' created successfully.", "success")
            return redirect(url_for("admin_event_detail", event_id=created["id"]))

        return render_template(
            "event_form.html",
            mode="create",
            event=None,
            form_data={"status": "open"},
            errors={},
        )

    @app.route("/admin/events/<int:event_id>", methods=["GET"])
    @admin_required
    def admin_event_detail(event_id):
        db_path = get_db_path()
        db_url = get_database_url()
        event = database.get_event_by_id(event_id, db_path=db_path, database_url=db_url)
        if not event:
            abort(404)

        stats = database.get_dashboard_stats(
            event_id=event_id, db_path=db_path, database_url=db_url
        )
        recent_activity = database.get_recent_activity(
            limit=8, event_id=event_id, db_path=db_path, database_url=db_url
        )
        public_register_url = url_for(
            "event_register", slug=event["slug"], _external=True
        )
        return render_template(
            "event_detail.html",
            event=event,
            stats=stats,
            recent_activity=recent_activity,
            public_register_url=public_register_url,
        )

    @app.route("/admin/events/<int:event_id>/edit", methods=["GET", "POST"])
    @admin_required
    def admin_event_edit(event_id):
        db_path = get_db_path()
        db_url = get_database_url()
        event = database.get_event_by_id(event_id, db_path=db_path, database_url=db_url)
        if not event:
            abort(404)

        if request.method == "POST":
            cleaned, errors = validate_event_input(
                request.form, min_capacity=event["registered_count"]
            )
            if errors:
                return (
                    render_template(
                        "event_form.html",
                        mode="edit",
                        event=event,
                        form_data=cleaned,
                        errors=errors,
                    ),
                    400,
                )

            updated = database.update_event(
                event_id=event_id,
                name=cleaned["name"],
                description=cleaned["description"],
                event_date=cleaned["event_date"],
                start_time=cleaned["start_time"],
                end_time=cleaned["end_time"],
                venue=cleaned["venue"],
                status=cleaned["status"],
                capacity=cleaned["capacity_int"],
                db_path=db_path,
                database_url=db_url,
            )
            flash(f"Event '{updated['name']}' updated.", "success")
            return redirect(url_for("admin_event_detail", event_id=event_id))

        form_data = {
            "name": event["name"],
            "description": event["description"],
            "event_date": event["event_date"],
            "start_time": event["start_time"],
            "end_time": event["end_time"],
            "venue": event["venue"],
            "status": event["status"],
            "capacity": "" if event["capacity"] is None else str(event["capacity"]),
        }
        return render_template(
            "event_form.html",
            mode="edit",
            event=event,
            form_data=form_data,
            errors={},
        )

    @app.route("/admin/events/<int:event_id>/status", methods=["POST"])
    @admin_required
    def admin_event_status(event_id):
        db_path = get_db_path()
        db_url = get_database_url()
        event = database.get_event_by_id(event_id, db_path=db_path, database_url=db_url)
        if not event:
            abort(404)

        new_status = request.form.get("status", "").strip().lower()
        if new_status not in database.VALID_EVENT_STATUSES:
            flash("Invalid status value.", "error")
            return redirect(request.referrer or url_for("admin_events")), 400

        database.update_event_status(
            event_id, new_status, db_path=db_path, database_url=db_url
        )
        labels = {
            "open": "published and opened for registration",
            "closed": "closed for registration",
            "draft": "moved to draft",
        }
        flash(f"Event '{event['name']}' {labels[new_status]}.", "success")
        return redirect(request.referrer or url_for("admin_events"))

    # ------------------------------------------------------------------
    # Protected Admin Pages: Participants, Scanner, Attendance & Exports
    # ------------------------------------------------------------------
    @app.route("/admin/participants", methods=["GET"])
    @admin_required
    def admin_participants():
        db_path = get_db_path()
        db_url = get_database_url()
        search = request.args.get("q", "").strip()
        status = request.args.get("status", "all").strip()
        sort = request.args.get("sort", "newest").strip()
        selected_event_id = _parse_optional_event_id(request.args.get("event_id"))
        events = database.list_events(db_path=db_path, database_url=db_url)
        selected_event = (
            database.get_event_by_id(selected_event_id, db_path=db_path, database_url=db_url)
            if selected_event_id
            else None
        )
        effective_event_id = selected_event["id"] if selected_event else None

        try:
            page = max(int(request.args.get("page", 1)), 1)
        except ValueError:
            page = 1

        per_page = 10
        participants, total_count = database.list_participants(
            search=search,
            status=status,
            sort=sort,
            event_id=effective_event_id,
            page=page,
            per_page=per_page,
            db_path=db_path,
            database_url=db_url,
        )
        total_pages = max(math.ceil(total_count / per_page), 1)
        if page > total_pages:
            page = total_pages
            participants, total_count = database.list_participants(
                search=search,
                status=status,
                sort=sort,
                event_id=effective_event_id,
                page=page,
                per_page=per_page,
                db_path=db_path,
                database_url=db_url,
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
            events=events,
            selected_event=selected_event,
        )

    @app.route("/admin/scanner", methods=["GET"])
    @admin_required
    def admin_scanner():
        db_path = get_db_path()
        db_url = get_database_url()
        events = database.list_events(db_path=db_path, database_url=db_url)
        requested_event_id = _parse_optional_event_id(request.args.get("event_id"))

        selected_event = None
        if requested_event_id:
            selected_event = database.get_event_by_id(
                requested_event_id, db_path=db_path, database_url=db_url
            )
        elif events:
            open_events = [e for e in events if e["status"] == "open"]
            selected_event = open_events[0] if open_events else events[0]

        stats = (
            database.get_dashboard_stats(
                event_id=selected_event["id"], db_path=db_path, database_url=db_url
            )
            if selected_event
            else {"total": 0, "checked_in": 0, "not_checked_in": 0, "attendance_percentage": 0.0}
        )
        return render_template(
            "scanner.html",
            events=events,
            selected_event=selected_event,
            stats=stats,
        )

    @app.route("/admin/attendance", methods=["GET"])
    @admin_required
    def admin_attendance():
        db_path = get_db_path()
        db_url = get_database_url()
        status = request.args.get("status", "all").strip()
        search = request.args.get("q", "").strip()
        selected_event_id = _parse_optional_event_id(request.args.get("event_id"))
        events = database.list_events(db_path=db_path, database_url=db_url)
        selected_event = (
            database.get_event_by_id(selected_event_id, db_path=db_path, database_url=db_url)
            if selected_event_id
            else None
        )
        effective_event_id = selected_event["id"] if selected_event else None

        records = database.get_attendance_records(
            status=status,
            search=search,
            event_id=effective_event_id,
            db_path=db_path,
            database_url=db_url,
        )
        stats = database.get_dashboard_stats(
            event_id=effective_event_id, db_path=db_path, database_url=db_url
        )
        return render_template(
            "attendance.html",
            records=records,
            status=status,
            search=search,
            stats=stats,
            events=events,
            selected_event=selected_event,
        )

    @app.route("/admin/export", methods=["GET"])
    @admin_required
    def admin_export():
        db_path = get_db_path()
        db_url = get_database_url()
        status = request.args.get("status", "all").strip()
        search = request.args.get("q", "").strip()
        report_type = request.args.get("report_type", "attendance").strip().lower()
        selected_event_id = _parse_optional_event_id(request.args.get("event_id"))
        selected_event = (
            database.get_event_by_id(selected_event_id, db_path=db_path, database_url=db_url)
            if selected_event_id
            else None
        )
        effective_event_id = selected_event["id"] if selected_event else None

        records = database.get_attendance_records(
            status=status,
            search=search,
            event_id=effective_event_id,
            db_path=db_path,
            database_url=db_url,
        )

        output = io.StringIO()
        output.write("\ufeff")  # UTF-8 BOM for Microsoft Excel compatibility
        writer = csv.writer(output)

        if report_type == "registrations":
            writer.writerow(
                [
                    "Event Name",
                    "Event Date",
                    "Registration ID",
                    "Full Name",
                    "Email Address",
                    "Organization",
                    "Contact Number",
                    "Registration Date",
                    "Email Status",
                ]
            )
            for r in records:
                writer.writerow(
                    [
                        _safe_csv_cell(r["event_name"]),
                        _safe_csv_cell(r["event_date"]),
                        _safe_csv_cell(r["registration_id"]),
                        _safe_csv_cell(r["full_name"]),
                        _safe_csv_cell(r["email"]),
                        _safe_csv_cell(r["organization"]),
                        _safe_csv_cell(r["contact_number"]),
                        _safe_csv_cell(r["registration_date"]),
                        _safe_csv_cell(r["email_status"]),
                    ]
                )
        else:
            writer.writerow(
                [
                    "Event Name",
                    "Event Date",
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
                        _safe_csv_cell(r["event_name"]),
                        _safe_csv_cell(r["event_date"]),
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

        slug_part = selected_event["slug"] if selected_event else "all_events"
        type_part = "registrations" if report_type == "registrations" else "attendance"
        filename = f"evesy_{slug_part}_{type_part}_report.csv"

        return Response(
            output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    # ------------------------------------------------------------------
    # Protected API Endpoints for Event-Scoped Attendance Verification
    # ------------------------------------------------------------------
    @app.route("/api/verify-qr", methods=["POST"])
    @admin_required
    def api_verify_qr():
        db_path = get_db_path()
        db_url = get_database_url()
        payload = request.get_json(silent=True) or {}
        qr_token = str(payload.get("qr_token", "")).strip()
        event_id = _parse_optional_event_id(payload.get("event_id"))

        if not event_id:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Please select an event before scanning QR codes.",
                    }
                ),
                400,
            )

        selected_event = database.get_event_by_id(
            event_id, db_path=db_path, database_url=db_url
        )
        if not selected_event:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Selected event was not found.",
                    }
                ),
                404,
            )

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
                qr_token,
                expected_event_id=event_id,
                db_path=db_path,
                database_url=db_url,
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
            event_id=event_id, db_path=db_path, database_url=db_url
        )

        if result_status == "wrong_event":
            return (
                jsonify(
                    {
                        "status": "wrong_event",
                        "message": (
                            f"Wrong Event – This QR code belongs to '{participant['event_name']}', "
                            f"not '{selected_event['name']}'."
                        ),
                        "participant": _serialize_participant_for_scanner(participant),
                        "stats": stats,
                    }
                ),
                403,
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
                    "message": f"Check-in successful for {selected_event['name']}!",
                    "participant": _serialize_participant_for_scanner(participant),
                    "stats": stats,
                }
            ),
            200,
        )

    @app.route("/api/manual-checkin", methods=["POST"])
    @admin_required
    def api_manual_checkin():
        db_path = get_db_path()
        db_url = get_database_url()
        payload = request.get_json(silent=True) or {}
        registration_id = str(payload.get("registration_id", "")).strip()
        event_id = _parse_optional_event_id(payload.get("event_id"))

        if not event_id:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Please select an event before checking in a participant.",
                    }
                ),
                400,
            )

        selected_event = database.get_event_by_id(
            event_id, db_path=db_path, database_url=db_url
        )
        if not selected_event:
            return (
                jsonify(
                    {
                        "status": "invalid",
                        "message": "Selected event was not found.",
                    }
                ),
                404,
            )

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
                registration_id,
                expected_event_id=event_id,
                db_path=db_path,
                database_url=db_url,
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
            event_id=event_id, db_path=db_path, database_url=db_url
        )

        if result_status == "wrong_event":
            return (
                jsonify(
                    {
                        "status": "wrong_event",
                        "message": (
                            f"Wrong Event – Registration ID belongs to '{participant['event_name']}', "
                            f"not '{selected_event['name']}'."
                        ),
                        "participant": _serialize_participant_for_scanner(participant),
                        "stats": stats,
                    }
                ),
                403,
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
                    "message": f"Manual check-in successful for {selected_event['name']}!",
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
                message="The page, event, or ticket you requested could not be found.",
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
