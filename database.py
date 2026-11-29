import os
import re
import sqlite3
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from werkzeug.security import generate_password_hash

from config import Config

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - optional only if driver isn't installed
    psycopg = None
    dict_row = None


VALID_EVENT_STATUSES = ("draft", "open", "closed")


class DuplicateRecordError(Exception):
    """Raised when inserting a duplicate unique record in SQLite or PostgreSQL."""


class EventClosedError(Exception):
    """Raised when attempting to register for an unpublished, closed, or past event."""


class EventCapacityFullError(Exception):
    """Raised when an event has reached its maximum registration capacity."""


def _resolve_database_url(db_path=None, database_url=None):
    """
    Determine whether to connect to PostgreSQL or local SQLite.
    If an explicit SQLite db_path is passed without database_url (e.g., isolated tests),
    SQLite is used even if DATABASE_URL is present in the environment.
    """
    if database_url is not None:
        return database_url.strip()
    if db_path is not None:
        return ""
    return Config.DATABASE_URL


def is_postgres(db_path=None, database_url=None):
    """Return True when the active database backend is PostgreSQL."""
    url = _resolve_database_url(db_path=db_path, database_url=database_url)
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _prepare_postgres_dsn(database_url):
    """Normalize postgres:// URLs and enforce SSL for Supabase connections."""
    dsn = database_url.strip()
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]

    parsed = urlparse(dsn)
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if "sslmode" not in query_params:
        query_params["sslmode"] = "require"
    new_query = urlencode(query_params)
    return urlunparse(parsed._replace(query=new_query))


def get_db_connection(db_path=None, database_url=None):
    """
    Create and return a database connection for either PostgreSQL (Supabase)
    or local SQLite.
    """
    pg_url = _resolve_database_url(db_path=db_path, database_url=database_url)
    if pg_url.startswith("postgres://") or pg_url.startswith("postgresql://"):
        if psycopg is None:
            raise RuntimeError(
                "psycopg is required for PostgreSQL connections. Install psycopg[binary]."
            )
        dsn = _prepare_postgres_dsn(pg_url)
        # prepare_threshold=None disables prepared statements for Supabase PgBouncer transaction pooler
        return psycopg.connect(
            dsn,
            row_factory=dict_row,
            prepare_threshold=None,
            connect_timeout=10,
        )

    path = db_path or Config.DATABASE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def current_timestamp():
    """Return a clean human-readable timestamp string."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def current_date_str():
    """Return today's YYYY-MM-DD date string."""
    return datetime.now().strftime("%Y-%m-%d")


def format_event_date(date_str):
    """Format an ISO YYYY-MM-DD date string for clean display."""
    if not date_str:
        return ""
    try:
        return datetime.strptime(str(date_str), "%Y-%m-%d").strftime("%B %d, %Y")
    except ValueError:
        return str(date_str)


def _format_single_time(time_str):
    if not time_str:
        return ""
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(str(time_str), fmt).strftime("%I:%M %p").lstrip("0")
        except ValueError:
            continue
    return str(time_str)


def format_event_time(start_time, end_time):
    """Format start and end 24-hour times into '9:00 AM - 5:00 PM'."""
    s = _format_single_time(start_time)
    e = _format_single_time(end_time)
    if s and e:
        return f"{s} - {e}"
    return s or e


def is_event_past(event_date_str):
    """Return True if the event date is strictly before today."""
    if not event_date_str:
        return False
    return str(event_date_str) < current_date_str()


def slugify_event_name(name):
    """Convert an event name into a URL-safe slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "event"


def _now_for_db(use_pg):
    """Return UTC datetime for PostgreSQL TIMESTAMPTZ or formatted string for SQLite."""
    if use_pg:
        return datetime.now(timezone.utc)
    return current_timestamp()


def _normalize_row(row):
    """Convert SQLite Row or PostgreSQL dict row into a JSON/template-safe dict."""
    if row is None:
        return None
    record = dict(row)
    for key in ("registration_date", "check_in_time", "created_at", "updated_at"):
        val = record.get(key)
        if isinstance(val, datetime):
            if val.tzinfo is not None:
                val = val.astimezone()
            record[key] = val.strftime("%Y-%m-%d %H:%M:%S")
    return record


def _enrich_event(row):
    """Add computed display fields and attendance metrics to an event row."""
    if row is None:
        return None
    ev = _normalize_row(row)
    total = int(ev.get("registered_count") or 0)
    checked_in = int(ev.get("checked_in_count") or 0)
    not_checked_in = max(total - checked_in, 0)
    ev["registered_count"] = total
    ev["checked_in_count"] = checked_in
    ev["not_checked_in_count"] = not_checked_in
    ev["attendance_percentage"] = round((checked_in / total) * 100, 1) if total > 0 else 0.0

    capacity = ev.get("capacity")
    if capacity is not None:
        capacity = int(capacity)
        ev["capacity"] = capacity
        ev["spots_remaining"] = max(capacity - total, 0)
        ev["is_full"] = total >= capacity
    else:
        ev["spots_remaining"] = None
        ev["is_full"] = False

    ev["is_past"] = is_event_past(ev.get("event_date"))
    ev["formatted_date"] = format_event_date(ev.get("event_date"))
    ev["formatted_time"] = format_event_time(ev.get("start_time"), ev.get("end_time"))
    ev["is_registerable"] = (
        ev.get("status") == "open" and not ev["is_past"] and not ev["is_full"]
    )
    return ev


def _adapt_sql(sql, use_pg):
    """Translate '?' positional parameters to '%s' when executing on PostgreSQL."""
    if not use_pg:
        return sql
    return sql.replace("?", "%s")


def _execute(conn, sql, params=(), use_pg=False):
    """Execute a parameterized query cleanly across SQLite and psycopg3."""
    return conn.execute(_adapt_sql(sql, use_pg), params)


def _is_integrity_error(exc):
    """Check whether an exception is a SQLite or PostgreSQL unique/integrity error."""
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    if psycopg is not None and isinstance(exc, psycopg.IntegrityError):
        return True
    return False


def _migrate_sqlite_participants_to_multi_event(conn):
    """
    Safely migrate an existing single-event SQLite participants table to include
    event_id and per-event email uniqueness without deleting any existing records.
    """
    existing_event = conn.execute("SELECT id FROM events ORDER BY id ASC LIMIT 1").fetchone()
    if existing_event:
        default_event_id = existing_event["id"]
    else:
        now = current_timestamp()
        cur = conn.execute(
            """
            INSERT INTO events (
                slug, name, description, event_date, start_time, end_time,
                venue, status, capacity, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', NULL, ?, ?)
            """,
            (
                "evesy-default-event",
                "Evesy General Event",
                "Migrated default event for pre-existing Evesy registrations.",
                current_date_str(),
                "09:00",
                "17:00",
                "Main Venue",
                now,
                now,
            ),
        )
        default_event_id = cur.lastrowid

    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute(
            """
            CREATE TABLE participants_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
                registration_id TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE,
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
            INSERT INTO participants_new (
                id, event_id, registration_id, full_name, email, organization,
                contact_number, qr_token, qr_code_path, registration_date,
                attendance_status, check_in_time, email_status
            )
            SELECT
                id, ?, registration_id, full_name, email, organization,
                contact_number, qr_token, qr_code_path, registration_date,
                attendance_status, check_in_time, email_status
            FROM participants;
            """,
            (default_event_id,),
        )
        conn.execute("DROP TABLE participants;")
        conn.execute("ALTER TABLE participants_new RENAME TO participants;")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_participants_event_email_lower
            ON participants (event_id, LOWER(email));
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_participants_event_id
            ON participants (event_id);
            """
        )
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db(db_path=None, database_url=None, seed_default_event=False):
    """Initialize database tables/indexes, safely upgrade v1 schemas, and seed admin."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        if use_pg:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    event_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    capacity INTEGER,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS participants (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
                    registration_id TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    organization TEXT NOT NULL,
                    contact_number TEXT NOT NULL,
                    qr_token TEXT NOT NULL UNIQUE,
                    qr_code_path TEXT NOT NULL,
                    registration_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    attendance_status TEXT NOT NULL DEFAULT 'Not Checked In',
                    check_in_time TIMESTAMPTZ,
                    email_status TEXT NOT NULL DEFAULT 'Pending'
                );
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_participants_event_email_lower
                ON participants (event_id, LOWER(email));
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_participants_event_id
                ON participants (event_id);
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_participants_attendance_status
                ON participants (attendance_status);
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS admins (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    username TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_admins_username_lower
                ON admins (LOWER(username));
                """
            )
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    event_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    capacity INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_status ON events (status);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_date ON events (event_date ASC);"
            )

            table_exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='participants'"
            ).fetchone()

            if not table_exists:
                conn.execute(
                    """
                    CREATE TABLE participants (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
                        registration_id TEXT NOT NULL UNIQUE,
                        full_name TEXT NOT NULL,
                        email TEXT NOT NULL COLLATE NOCASE,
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
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_participants_event_email_lower
                    ON participants (event_id, LOWER(email));
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_participants_event_id
                    ON participants (event_id);
                    """
                )
            else:
                cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(participants)").fetchall()
                }
                if "event_id" not in cols:
                    _migrate_sqlite_participants_to_multi_event(conn)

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

    seed_initial_admin(db_path=db_path, database_url=database_url)
    if seed_default_event:
        seed_sample_event_if_empty(db_path=db_path, database_url=database_url)


def seed_sample_event_if_empty(db_path=None, database_url=None):
    """Create one starter open event if the events table is completely empty."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM events").fetchone()
        if int(cnt_row["cnt"] or 0) == 0:
            now = _now_for_db(use_pg)
            _execute(
                conn,
                """
                INSERT INTO events (
                    slug, name, description, event_date, start_time, end_time,
                    venue, status, capacity, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', NULL, ?, ?)
                """,
                (
                    "evesy-tech-innovation-summit-2026",
                    "Evesy Tech & Innovation Summit 2026",
                    "Annual technology summit featuring keynotes, hands-on workshops, and networking sessions.",
                    "2026-12-15",
                    "09:00",
                    "17:00",
                    "University Convention Hall, Main Campus",
                    now,
                    now,
                ),
                use_pg=use_pg,
            )
            conn.commit()
    finally:
        conn.close()


def seed_initial_admin(db_path=None, database_url=None):
    """Create the initial admin account from environment variables if none exists."""
    username = Config.ADMIN_USERNAME
    password = Config.ADMIN_PASSWORD
    if not username or not password:
        return

    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM admins").fetchone()
        if existing["cnt"] == 0:
            password_hash = generate_password_hash(password)
            _execute(
                conn,
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, password_hash, _now_for_db(use_pg)),
                use_pg=use_pg,
            )
            conn.commit()
    finally:
        conn.close()


def create_or_update_admin(username, password, db_path=None, database_url=None):
    """Create a new admin user or update an existing admin's password hash."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    password_hash = generate_password_hash(password)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        existing = _execute(
            conn,
            "SELECT id FROM admins WHERE LOWER(username) = LOWER(?)",
            (username.strip(),),
            use_pg=use_pg,
        ).fetchone()
        if existing:
            _execute(
                conn,
                "UPDATE admins SET password_hash = ? WHERE id = ?",
                (password_hash, existing["id"]),
                use_pg=use_pg,
            )
        else:
            _execute(
                conn,
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (username.strip(), password_hash, _now_for_db(use_pg)),
                use_pg=use_pg,
            )
        conn.commit()
    finally:
        conn.close()


def get_admin_by_username(username, db_path=None, database_url=None):
    """Fetch an admin record by username (case-insensitive)."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            "SELECT * FROM admins WHERE LOWER(username) = LOWER(?)",
            (username.strip(),),
            use_pg=use_pg,
        ).fetchone()
        return _normalize_row(row)
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Event Management
# ----------------------------------------------------------------------
def _generate_unique_slug(conn, base_name, exclude_event_id=None, use_pg=False):
    base_slug = slugify_event_name(base_name)
    candidate = base_slug
    counter = 2
    while True:
        if exclude_event_id is not None:
            row = _execute(
                conn,
                "SELECT id FROM events WHERE slug = ? AND id != ?",
                (candidate, exclude_event_id),
                use_pg=use_pg,
            ).fetchone()
        else:
            row = _execute(
                conn,
                "SELECT id FROM events WHERE slug = ?",
                (candidate,),
                use_pg=use_pg,
            ).fetchone()
        if not row:
            return candidate
        candidate = f"{base_slug}-{counter}"
        counter += 1


def create_event(
    name,
    description,
    event_date,
    start_time,
    end_time,
    venue,
    status="draft",
    capacity=None,
    slug=None,
    db_path=None,
    database_url=None,
):
    """Create a new event and return its enriched record."""
    if status not in VALID_EVENT_STATUSES:
        raise ValueError(f"Invalid event status: {status}")

    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    now = _now_for_db(use_pg)
    try:
        chosen_slug = (
            slugify_event_name(slug)
            if slug
            else _generate_unique_slug(conn, name, use_pg=use_pg)
        )
        if slug:
            exists = _execute(
                conn, "SELECT 1 FROM events WHERE slug = ?", (chosen_slug,), use_pg=use_pg
            ).fetchone()
            if exists:
                chosen_slug = _generate_unique_slug(conn, chosen_slug, use_pg=use_pg)

        if use_pg:
            row = _execute(
                conn,
                """
                INSERT INTO events (
                    slug, name, description, event_date, start_time, end_time,
                    venue, status, capacity, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                (
                    chosen_slug,
                    name.strip(),
                    (description or "").strip(),
                    event_date.strip(),
                    start_time.strip(),
                    end_time.strip(),
                    venue.strip(),
                    status,
                    capacity,
                    now,
                    now,
                ),
                use_pg=True,
            ).fetchone()
            new_id = row["id"]
        else:
            cur = _execute(
                conn,
                """
                INSERT INTO events (
                    slug, name, description, event_date, start_time, end_time,
                    venue, status, capacity, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chosen_slug,
                    name.strip(),
                    (description or "").strip(),
                    event_date.strip(),
                    start_time.strip(),
                    end_time.strip(),
                    venue.strip(),
                    status,
                    capacity,
                    now,
                    now,
                ),
                use_pg=False,
            )
            new_id = cur.lastrowid
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if _is_integrity_error(exc):
            raise DuplicateRecordError("An event with that slug already exists.") from exc
        raise
    finally:
        conn.close()

    return get_event_by_id(new_id, db_path=db_path, database_url=database_url)


def update_event(
    event_id,
    name,
    description,
    event_date,
    start_time,
    end_time,
    venue,
    status,
    capacity=None,
    db_path=None,
    database_url=None,
):
    """Update an existing event's details and return the updated event dict."""
    if status not in VALID_EVENT_STATUSES:
        raise ValueError(f"Invalid event status: {status}")

    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    now = _now_for_db(use_pg)
    try:
        _execute(
            conn,
            """
            UPDATE events
            SET name = ?, description = ?, event_date = ?, start_time = ?,
                end_time = ?, venue = ?, status = ?, capacity = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                name.strip(),
                (description or "").strip(),
                event_date.strip(),
                start_time.strip(),
                end_time.strip(),
                venue.strip(),
                status,
                capacity,
                now,
                event_id,
            ),
            use_pg=use_pg,
        )
        conn.commit()
    finally:
        conn.close()

    return get_event_by_id(event_id, db_path=db_path, database_url=database_url)


def update_event_status(event_id, status, db_path=None, database_url=None):
    """Update only an event's registration status ('draft', 'open', or 'closed')."""
    if status not in VALID_EVENT_STATUSES:
        raise ValueError(f"Invalid event status: {status}")

    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        _execute(
            conn,
            "UPDATE events SET status = ?, updated_at = ? WHERE id = ?",
            (status, _now_for_db(use_pg), event_id),
            use_pg=use_pg,
        )
        conn.commit()
    finally:
        conn.close()

    return get_event_by_id(event_id, db_path=db_path, database_url=database_url)


_EVENT_WITH_COUNTS_SQL = """
    SELECT
        e.*,
        COUNT(p.id) AS registered_count,
        SUM(CASE WHEN p.attendance_status = 'Checked In' THEN 1 ELSE 0 END) AS checked_in_count
    FROM events e
    LEFT JOIN participants p ON p.event_id = e.id
"""


def get_event_by_id(event_id, db_path=None, database_url=None):
    """Retrieve an event by numeric ID along with attendance counts."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            f"{_EVENT_WITH_COUNTS_SQL} WHERE e.id = ? GROUP BY e.id",
            (event_id,),
            use_pg=use_pg,
        ).fetchone()
        return _enrich_event(row)
    finally:
        conn.close()


def get_event_by_slug(slug, db_path=None, database_url=None):
    """Retrieve an event by URL slug along with attendance counts."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            f"{_EVENT_WITH_COUNTS_SQL} WHERE LOWER(e.slug) = LOWER(?) GROUP BY e.id",
            (slug.strip(),),
            use_pg=use_pg,
        ).fetchone()
        return _enrich_event(row)
    finally:
        conn.close()


def list_events(public_only=False, db_path=None, database_url=None):
    """List events with registration and attendance totals."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        where_sql = "WHERE e.status = 'open'" if public_only else ""
        order_sql = "e.event_date ASC, e.id ASC" if public_only else "e.event_date DESC, e.id DESC"
        rows = _execute(
            conn,
            f"{_EVENT_WITH_COUNTS_SQL} {where_sql} GROUP BY e.id ORDER BY {order_sql}",
            (),
            use_pg=use_pg,
        ).fetchall()
        return [_enrich_event(r) for r in rows]
    finally:
        conn.close()


# ----------------------------------------------------------------------
# Participant Registration & Verification
# ----------------------------------------------------------------------
def email_exists_for_event(event_id, email, db_path=None, database_url=None):
    """Check whether an email address is already registered for a specific event."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            "SELECT 1 FROM participants WHERE event_id = ? AND LOWER(email) = LOWER(?)",
            (event_id, email.strip()),
            use_pg=use_pg,
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def registration_id_exists(registration_id, db_path=None, database_url=None):
    """Check whether a registration ID already exists."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            "SELECT 1 FROM participants WHERE registration_id = ?",
            (registration_id,),
            use_pg=use_pg,
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def create_participant(
    event_id,
    registration_id,
    full_name,
    email,
    organization,
    contact_number,
    qr_token,
    qr_code_path,
    email_status="Pending",
    db_path=None,
    database_url=None,
):
    """
    Atomically validate event status/capacity and insert a newly registered
    participant under the given event.
    """
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    reg_date = _now_for_db(use_pg)
    try:
        if not use_pg:
            conn.execute("BEGIN IMMEDIATE;")

        for_update = " FOR UPDATE" if use_pg else ""
        ev_row = _execute(
            conn,
            f"SELECT id, status, event_date, capacity FROM events WHERE id = ?{for_update}",
            (event_id,),
            use_pg=use_pg,
        ).fetchone()

        if not ev_row:
            conn.rollback()
            raise EventClosedError("The selected event does not exist.")

        if ev_row["status"] != "open":
            conn.rollback()
            raise EventClosedError("Registration for this event is currently closed.")

        if is_event_past(ev_row["event_date"]):
            conn.rollback()
            raise EventClosedError("Registration is closed because this event date has passed.")

        if ev_row["capacity"] is not None:
            cnt_row = _execute(
                conn,
                "SELECT COUNT(*) AS cnt FROM participants WHERE event_id = ?",
                (event_id,),
                use_pg=use_pg,
            ).fetchone()
            if int(cnt_row["cnt"] or 0) >= int(ev_row["capacity"]):
                conn.rollback()
                raise EventCapacityFullError(
                    "Registration is full. This event has reached maximum capacity."
                )

        try:
            _execute(
                conn,
                """
                INSERT INTO participants (
                    event_id,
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Not Checked In', NULL, ?)
                """,
                (
                    event_id,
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
                use_pg=use_pg,
            )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            if _is_integrity_error(exc):
                raise DuplicateRecordError("Duplicate registration detected.") from exc
            raise

        row = _execute(
            conn,
            """
            SELECT p.*, e.name AS event_name, e.slug AS event_slug,
                   e.event_date, e.start_time, e.end_time, e.venue
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE p.registration_id = ?
            """,
            (registration_id,),
            use_pg=use_pg,
        ).fetchone()
        return _normalize_row(row)
    except (EventClosedError, EventCapacityFullError, DuplicateRecordError):
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_email_status(registration_id, email_status, db_path=None, database_url=None):
    """Update the email delivery status for a participant."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        _execute(
            conn,
            "UPDATE participants SET email_status = ? WHERE registration_id = ?",
            (email_status, registration_id),
            use_pg=use_pg,
        )
        conn.commit()
    finally:
        conn.close()


def get_participant_by_registration_id(registration_id, db_path=None, database_url=None):
    """Retrieve a participant record along with its event metadata by registration_id."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            """
            SELECT p.*, e.name AS event_name, e.slug AS event_slug,
                   e.event_date, e.start_time, e.end_time, e.venue, e.status AS event_status
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE UPPER(p.registration_id) = UPPER(?)
            """,
            (registration_id.strip(),),
            use_pg=use_pg,
        ).fetchone()
        return _normalize_row(row)
    finally:
        conn.close()


def get_participant_by_qr_token(qr_token, db_path=None, database_url=None):
    """Retrieve a participant record along with its event metadata by QR token."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        row = _execute(
            conn,
            """
            SELECT p.*, e.name AS event_name, e.slug AS event_slug,
                   e.event_date, e.start_time, e.end_time, e.venue, e.status AS event_status
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE p.qr_token = ?
            """,
            (qr_token.strip(),),
            use_pg=use_pg,
        ).fetchone()
        return _normalize_row(row)
    finally:
        conn.close()


def _perform_atomic_checkin(
    lookup_column,
    lookup_value,
    expected_event_id=None,
    db_path=None,
    database_url=None,
):
    """
    Atomically verify and check in a participant for expected_event_id.
    Returns (status, participant_dict) where status is one of:
    'checked_in', 'already_checked_in', 'wrong_event', 'not_found'.
    """
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        if not use_pg:
            conn.execute("BEGIN IMMEDIATE;")

        for_update = " FOR UPDATE OF p" if use_pg else ""
        where_expr = (
            "UPPER(p.registration_id) = UPPER(?)"
            if lookup_column == "registration_id"
            else "p.qr_token = ?"
        )
        row = _execute(
            conn,
            f"""
            SELECT p.*, e.name AS event_name, e.slug AS event_slug
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE {where_expr}{for_update}
            """,
            (lookup_value.strip(),),
            use_pg=use_pg,
        ).fetchone()

        if not row:
            conn.rollback()
            return "not_found", None

        participant = _normalize_row(row)

        if expected_event_id is not None and int(participant["event_id"]) != int(expected_event_id):
            conn.rollback()
            return "wrong_event", participant

        if participant["attendance_status"] == "Checked In":
            conn.rollback()
            return "already_checked_in", participant

        now = _now_for_db(use_pg)
        _execute(
            conn,
            """
            UPDATE participants
            SET attendance_status = 'Checked In', check_in_time = ?
            WHERE id = ? AND attendance_status != 'Checked In'
            """,
            (now, participant["id"]),
            use_pg=use_pg,
        )
        conn.commit()

        updated = _execute(
            conn,
            """
            SELECT p.*, e.name AS event_name, e.slug AS event_slug
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE p.id = ?
            """,
            (participant["id"],),
            use_pg=use_pg,
        ).fetchone()
        return "checked_in", _normalize_row(updated)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def check_in_by_qr_token(
    qr_token, expected_event_id=None, db_path=None, database_url=None
):
    """Verify QR token against the selected event and record attendance if valid."""
    return _perform_atomic_checkin(
        "qr_token",
        qr_token,
        expected_event_id=expected_event_id,
        db_path=db_path,
        database_url=database_url,
    )


def check_in_by_registration_id(
    registration_id, expected_event_id=None, db_path=None, database_url=None
):
    """Verify registration ID against the selected event and record attendance."""
    return _perform_atomic_checkin(
        "registration_id",
        registration_id,
        expected_event_id=expected_event_id,
        db_path=db_path,
        database_url=database_url,
    )


# ----------------------------------------------------------------------
# Statistics, Activity & Reporting
# ----------------------------------------------------------------------
def get_dashboard_stats(event_id=None, db_path=None, database_url=None):
    """Compute real-time registration, attendance, and event statistics."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        if event_id is not None:
            row = _execute(
                conn,
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN attendance_status = 'Checked In' THEN 1 ELSE 0 END) AS checked_in,
                    SUM(CASE WHEN attendance_status != 'Checked In' THEN 1 ELSE 0 END) AS not_checked_in,
                    SUM(CASE WHEN email_status = 'Sent' THEN 1 ELSE 0 END) AS emails_sent
                FROM participants
                WHERE event_id = ?
                """,
                (event_id,),
                use_pg=use_pg,
            ).fetchone()
        else:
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

        ev_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_events,
                SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_events,
                SUM(CASE WHEN status = 'closed' THEN 1 ELSE 0 END) AS closed_events,
                SUM(CASE WHEN status = 'draft' THEN 1 ELSE 0 END) AS draft_events
            FROM events
            """
        ).fetchone()

        total = int(row["total"] or 0)
        checked_in = int(row["checked_in"] or 0)
        not_checked_in = int(row["not_checked_in"] or 0)
        emails_sent = int(row["emails_sent"] or 0)
        attendance_pct = round((checked_in / total) * 100, 1) if total > 0 else 0.0
        return {
            "total": total,
            "checked_in": checked_in,
            "not_checked_in": not_checked_in,
            "attendance_percentage": attendance_pct,
            "emails_sent": emails_sent,
            "total_events": int(ev_row["total_events"] or 0),
            "open_events": int(ev_row["open_events"] or 0),
            "closed_events": int(ev_row["closed_events"] or 0),
            "draft_events": int(ev_row["draft_events"] or 0),
        }
    finally:
        conn.close()


def get_recent_activity(limit=8, event_id=None, db_path=None, database_url=None):
    """Return recent registration and check-in events ordered newest first."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        filter_sql = "AND p.event_id = ?" if event_id is not None else ""
        reg_filter_sql = "WHERE p.event_id = ?" if event_id is not None else ""
        params = (
            (event_id, event_id, limit)
            if event_id is not None
            else (limit,)
        )

        rows = _execute(
            conn,
            f"""
            SELECT
                p.registration_id,
                p.full_name,
                p.organization,
                p.event_id,
                e.name AS event_name,
                'Checked In' AS activity_type,
                p.check_in_time AS activity_time
            FROM participants p
            JOIN events e ON e.id = p.event_id
            WHERE p.attendance_status = 'Checked In' AND p.check_in_time IS NOT NULL {filter_sql}

            UNION ALL

            SELECT
                p.registration_id,
                p.full_name,
                p.organization,
                p.event_id,
                e.name AS event_name,
                'Registered' AS activity_type,
                p.registration_date AS activity_time
            FROM participants p
            JOIN events e ON e.id = p.event_id
            {reg_filter_sql}

            ORDER BY activity_time DESC
            LIMIT ?
            """,
            params,
            use_pg=use_pg,
        ).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            val = item.get("activity_time")
            if isinstance(val, datetime):
                if val.tzinfo is not None:
                    val = val.astimezone()
                item["activity_time"] = val.strftime("%Y-%m-%d %H:%M:%S")
            results.append(item)
        return results
    finally:
        conn.close()


def list_participants(
    search="",
    status="all",
    sort="newest",
    event_id=None,
    page=1,
    per_page=10,
    db_path=None,
    database_url=None,
):
    """Query participants with event filter, search, status filtering, sorting, and pagination."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        where_clauses = []
        params = []

        if event_id is not None:
            where_clauses.append("p.event_id = ?")
            params.append(event_id)

        if search:
            like = f"%{search.strip()}%"
            where_clauses.append(
                "(LOWER(p.registration_id) LIKE LOWER(?) "
                "OR LOWER(p.full_name) LIKE LOWER(?) "
                "OR LOWER(p.email) LIKE LOWER(?) "
                "OR LOWER(p.organization) LIKE LOWER(?) "
                "OR LOWER(p.contact_number) LIKE LOWER(?) "
                "OR LOWER(e.name) LIKE LOWER(?))"
            )
            params.extend([like, like, like, like, like, like])

        if status == "checked_in":
            where_clauses.append("p.attendance_status = 'Checked In'")
        elif status == "not_checked_in":
            where_clauses.append("p.attendance_status = 'Not Checked In'")

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        sort_map = {
            "newest": "p.registration_date DESC, p.id DESC",
            "oldest": "p.registration_date ASC, p.id ASC",
            "name_asc": "LOWER(p.full_name) ASC, p.id ASC",
            "name_desc": "LOWER(p.full_name) DESC, p.id DESC",
            "checkin_desc": "CASE WHEN p.check_in_time IS NULL THEN 1 ELSE 0 END ASC, p.check_in_time DESC, p.id DESC",
        }
        order_sql = sort_map.get(sort, "p.registration_date DESC, p.id DESC")

        count_row = _execute(
            conn,
            f"""
            SELECT COUNT(*) AS cnt
            FROM participants p
            JOIN events e ON e.id = p.event_id
            {where_sql}
            """,
            tuple(params),
            use_pg=use_pg,
        ).fetchone()
        total_count = int(count_row["cnt"] or 0)

        offset = max(page - 1, 0) * per_page
        rows = _execute(
            conn,
            f"""
            SELECT p.*, e.name AS event_name, e.slug AS event_slug,
                   e.event_date, e.start_time, e.end_time, e.venue
            FROM participants p
            JOIN events e ON e.id = p.event_id
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            tuple(params + [per_page, offset]),
            use_pg=use_pg,
        ).fetchall()

        return [_normalize_row(r) for r in rows], total_count
    finally:
        conn.close()


def get_attendance_records(
    status="all", search="", event_id=None, db_path=None, database_url=None
):
    """Retrieve attendance records filtered by event, status, and search term."""
    use_pg = is_postgres(db_path=db_path, database_url=database_url)
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        where_clauses = []
        params = []

        if event_id is not None:
            where_clauses.append("p.event_id = ?")
            params.append(event_id)

        if status == "checked_in":
            where_clauses.append("p.attendance_status = 'Checked In'")
        elif status == "not_checked_in":
            where_clauses.append("p.attendance_status = 'Not Checked In'")

        if search:
            like = f"%{search.strip()}%"
            where_clauses.append(
                "(LOWER(p.registration_id) LIKE LOWER(?) "
                "OR LOWER(p.full_name) LIKE LOWER(?) "
                "OR LOWER(p.organization) LIKE LOWER(?) "
                "OR LOWER(p.email) LIKE LOWER(?) "
                "OR LOWER(e.name) LIKE LOWER(?))"
            )
            params.extend([like, like, like, like, like])

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        rows = _execute(
            conn,
            f"""
            SELECT p.*, e.name AS event_name, e.slug AS event_slug,
                   e.event_date, e.start_time, e.end_time, e.venue
            FROM participants p
            JOIN events e ON e.id = p.event_id
            {where_sql}
            ORDER BY
                CASE WHEN p.attendance_status = 'Checked In' THEN 0 ELSE 1 END ASC,
                p.check_in_time DESC,
                p.registration_date DESC
            """,
            tuple(params),
            use_pg=use_pg,
        ).fetchall()
        return [_normalize_row(r) for r in rows]
    finally:
        conn.close()


def check_db_health(db_path=None, database_url=None):
    """Execute a lightweight connectivity check for the /health endpoint."""
    conn = get_db_connection(db_path=db_path, database_url=database_url)
    try:
        conn.execute("SELECT 1").fetchone()
        return True
    finally:
        conn.close()
