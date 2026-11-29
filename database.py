import os
import sqlite3
from datetime import datetime
from werkzeug.security import generate_password_hash
from config import Config


def get_db_connection(db_path=None):
    """Create and return a SQLite database connection with row mapping."""
    path = db_path or Config.DATABASE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def current_timestamp():
    """Return a clean human-readable local timestamp string."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db(db_path=None):
    """Initialize SQLite tables and seed initial admin if environment credentials exist."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS participants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                registration_id TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                organization TEXT NOT NULL,
                contact_number TEXT NOT NULL,
                qr_token TEXT NOT NULL UNIQUE,
                qr_code_path TEXT NOT NULL,
                registration_date TEXT NOT NULL,
                attendance_status TEXT NOT NULL DEFAULT 'Not Checked In',
                check_in_time TEXT,
                email_status TEXT NOT NULL DEFAULT 'Pending'
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    seed_initial_admin(db_path)


def seed_initial_admin(db_path=None):
    """Create the initial admin account from environment variables if none exists."""
    username = Config.ADMIN_USERNAME
    password = Config.ADMIN_PASSWORD
    if not username or not password:
        return

    conn = get_db_connection(db_path)
    try:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM admins").fetchone()
        if existing["cnt"] == 0:
            password_hash = generate_password_hash(password)
            conn.execute(
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, password_hash, current_timestamp()),
            )
            conn.commit()
    finally:
        conn.close()


def create_or_update_admin(username, password, db_path=None):
    """Create a new admin user or update an existing admin's password hash."""
    password_hash = generate_password_hash(password)
    conn = get_db_connection(db_path)
    try:
        existing = conn.execute(
            "SELECT id FROM admins WHERE username = ?", (username,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE admins SET password_hash = ? WHERE id = ?",
                (password_hash, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, password_hash, current_timestamp()),
            )
        conn.commit()
    finally:
        conn.close()


def get_admin_by_username(username, db_path=None):
    """Fetch an admin record by username."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM admins WHERE username = ?", (username.strip(),)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def email_exists(email, db_path=None):
    """Check whether an email address is already registered (case-insensitive)."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM participants WHERE LOWER(email) = LOWER(?)",
            (email.strip(),),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def registration_id_exists(registration_id, db_path=None):
    """Check whether a registration ID already exists."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM participants WHERE registration_id = ?",
            (registration_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def create_participant(
    registration_id,
    full_name,
    email,
    organization,
    contact_number,
    qr_token,
    qr_code_path,
    email_status="Pending",
    db_path=None,
):
    """Insert a newly registered participant record into SQLite."""
    conn = get_db_connection(db_path)
    reg_date = current_timestamp()
    try:
        conn.execute(
            """
            INSERT INTO participants (
                registration_id,
                full_name,
                email,
                organization,
                contact_number,
                qr_token,
                qr_code_path,
                registration_date,
                attendance_status,
                check_in_time,
                email_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Not Checked In', NULL, ?)
            """,
            (
                registration_id,
                full_name,
                email.lower(),
                organization,
                contact_number,
                qr_token,
                qr_code_path,
                reg_date,
                email_status,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM participants WHERE registration_id = ?",
            (registration_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_email_status(registration_id, email_status, db_path=None):
    """Update the email delivery status for a participant."""
    conn = get_db_connection(db_path)
    try:
        conn.execute(
            "UPDATE participants SET email_status = ? WHERE registration_id = ?",
            (email_status, registration_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_participant_by_registration_id(registration_id, db_path=None):
    """Retrieve a participant record by registration_id."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM participants WHERE UPPER(registration_id) = UPPER(?)",
            (registration_id.strip(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_participant_by_qr_token(qr_token, db_path=None):
    """Retrieve a participant record by its unique QR token."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM participants WHERE qr_token = ?",
            (qr_token.strip(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _perform_atomic_checkin(lookup_column, lookup_value, db_path=None):
    """
    Atomically verify and check in a participant using SQLite transaction locking.
    Returns (status, participant_dict) where status is one of:
    'checked_in', 'already_checked_in', 'not_found'.
    """
    conn = get_db_connection(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        if lookup_column == "registration_id":
            row = conn.execute(
                "SELECT * FROM participants WHERE UPPER(registration_id) = UPPER(?)",
                (lookup_value.strip(),),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM participants WHERE qr_token = ?",
                (lookup_value.strip(),),
            ).fetchone()

        if not row:
            conn.rollback()
            return "not_found", None

        participant = dict(row)
        if participant["attendance_status"] == "Checked In":
            conn.rollback()
            return "already_checked_in", participant

        now = current_timestamp()
        conn.execute(
            """
            UPDATE participants
            SET attendance_status = 'Checked In', check_in_time = ?
            WHERE id = ? AND attendance_status != 'Checked In'
            """,
            (now, participant["id"]),
        )
        conn.commit()

        updated = conn.execute(
            "SELECT * FROM participants WHERE id = ?", (participant["id"],)
        ).fetchone()
        return "checked_in", dict(updated)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def check_in_by_qr_token(qr_token, db_path=None):
    """Verify QR token and record attendance if not yet checked in."""
    return _perform_atomic_checkin("qr_token", qr_token, db_path)


def check_in_by_registration_id(registration_id, db_path=None):
    """Verify registration ID manually and record attendance if not yet checked in."""
    return _perform_atomic_checkin("registration_id", registration_id, db_path)


def get_dashboard_stats(db_path=None):
    """Compute real-time attendance and registration statistics from SQLite."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN attendance_status = 'Checked In' THEN 1 ELSE 0 END) AS checked_in,
                SUM(CASE WHEN attendance_status != 'Checked In' THEN 1 ELSE 0 END) AS not_checked_in,
                SUM(CASE WHEN email_status = 'Sent' THEN 1 ELSE 0 END) AS emails_sent
            FROM participants
            """
        ).fetchone()
        total = row["total"] or 0
        checked_in = row["checked_in"] or 0
        not_checked_in = row["not_checked_in"] or 0
        emails_sent = row["emails_sent"] or 0
        attendance_pct = round((checked_in / total) * 100, 1) if total > 0 else 0.0
        return {
            "total": total,
            "checked_in": checked_in,
            "not_checked_in": not_checked_in,
            "attendance_percentage": attendance_pct,
            "emails_sent": emails_sent,
        }
    finally:
        conn.close()


def get_recent_activity(limit=8, db_path=None):
    """Return recent registration and check-in events ordered newest first."""
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                registration_id,
                full_name,
                organization,
                'Checked In' AS activity_type,
                check_in_time AS activity_time
            FROM participants
            WHERE attendance_status = 'Checked In' AND check_in_time IS NOT NULL

            UNION ALL

            SELECT
                registration_id,
                full_name,
                organization,
                'Registered' AS activity_type,
                registration_date AS activity_time
            FROM participants

            ORDER BY activity_time DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_participants(
    search="", status="all", sort="newest", page=1, per_page=10, db_path=None
):
    """Query participants with search, status filtering, sorting, and pagination."""
    conn = get_db_connection(db_path)
    try:
        where_clauses = []
        params = []

        if search:
            like = f"%{search.strip()}%"
            where_clauses.append(
                "(registration_id LIKE ? OR full_name LIKE ? OR email LIKE ? OR organization LIKE ? OR contact_number LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        if status == "checked_in":
            where_clauses.append("attendance_status = 'Checked In'")
        elif status == "not_checked_in":
            where_clauses.append("attendance_status = 'Not Checked In'")

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        sort_map = {
            "newest": "registration_date DESC, id DESC",
            "oldest": "registration_date ASC, id ASC",
            "name_asc": "LOWER(full_name) ASC, id ASC",
            "name_desc": "LOWER(full_name) DESC, id DESC",
            "checkin_desc": "CASE WHEN check_in_time IS NULL THEN 1 ELSE 0 END ASC, check_in_time DESC, id DESC",
        }
        order_sql = sort_map.get(sort, "registration_date DESC, id DESC")

        count_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM participants {where_sql}", params
        ).fetchone()
        total_count = count_row["cnt"]

        offset = max(page - 1, 0) * per_page
        rows = conn.execute(
            f"""
            SELECT * FROM participants
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [per_page, offset],
        ).fetchall()

        return [dict(r) for r in rows], total_count
    finally:
        conn.close()


def get_attendance_records(status="all", search="", db_path=None):
    """Retrieve attendance records filtered by status and search term."""
    conn = get_db_connection(db_path)
    try:
        where_clauses = []
        params = []

        if status == "checked_in":
            where_clauses.append("attendance_status = 'Checked In'")
        elif status == "not_checked_in":
            where_clauses.append("attendance_status = 'Not Checked In'")

        if search:
            like = f"%{search.strip()}%"
            where_clauses.append(
                "(registration_id LIKE ? OR full_name LIKE ? OR organization LIKE ? OR email LIKE ?)"
            )
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        rows = conn.execute(
            f"""
            SELECT * FROM participants
            {where_sql}
            ORDER BY
                CASE WHEN attendance_status = 'Checked In' THEN 0 ELSE 1 END ASC,
                check_in_time DESC,
                registration_date DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
