# Evesy – Event Registration and Attendance Management System

**Tagline:** *Every Event, Easily.*  
**Repository:** https://github.com/YzP0616/Evesy

Evesy is a full-stack multi-event registration and attendance management web application built with Python and Flask. It enables organizers to publish and manage multiple independent events, accept participant registrations with duplicate-email and capacity safeguards, generate unique QR code tickets in memory, send automated confirmation emails, and verify on-site attendance via webcam QR scanning or manual Registration ID lookup.

The codebase supports **local Windows development** (SQLite + Gmail SMTP) and **production serverless deployment** (Vercel + Supabase PostgreSQL + Resend).

---

## Table of Contents

1. [Project Overview & Purpose](#1-project-overview--purpose)
2. [Main Features & Capabilities](#2-main-features--capabilities)
3. [User Roles & Permissions](#3-user-roles--permissions)
4. [Technology Stack](#4-technology-stack)
5. [System Architecture & Data Flow](#5-system-architecture--data-flow)
6. [Project Directory Structure](#6-project-directory-structure)
7. [System Requirements & Prerequisites](#7-system-requirements--prerequisites)
8. [Windows Local Installation & Setup](#8-windows-local-installation--setup)
9. [Environment Variable Reference](#9-environment-variable-reference)
10. [SQLite vs. Supabase PostgreSQL](#10-sqlite-vs-supabase-postgresql)
11. [Supabase Setup & Database Migrations](#11-supabase-setup--database-migrations)
12. [Resend Email Setup & Sender Verification](#12-resend-email-setup--sender-verification)
13. [Admin Account Initialization](#13-admin-account-initialization)
14. [Running Locally & Running Tests](#14-running-locally--running-tests)
15. [Deploying to Vercel & GitHub Workflow](#15-deploying-to-vercel--github-workflow)
16. [Security Considerations](#16-security-considerations)
17. [Troubleshooting](#17-troubleshooting)
18. [Known Limitations & Unverified Integrations](#18-known-limitations--unverified-integrations)
19. [Future Improvements](#19-future-improvements)
20. [License](#20-license)

---

## 1. Project Overview & Purpose

Evesy streamlines the complete event lifecycle—from online sign-ups to front-desk check-in—inside a single lightweight Flask application:

- **Public Attendees** browse published events, register under a specific event, receive a unique Registration ID (`EVS-YYYY-XXXXXX`) and scannable QR ticket on screen and via email, and download their PNG ticket.
- **Event Administrators** manage multiple events, monitor live attendance statistics, search/filter participant lists, scan QR codes using any webcam or mobile browser camera, perform manual check-ins, and export event-scoped CSV reports.

---

## 2. Main Features & Capabilities

- **Multi-Event Management (`/admin/events`)**: Create, edit, publish/open, close registration, or keep events as unpublished drafts; set optional participant capacity limits; view event-specific KPIs and public share links.
- **Public Event Directory & Registration (`/` & `/events/<slug>/register`)**: Lists only `open` events publicly; blocks registration for `draft` (HTTP 404), `closed`, past-date, or full-capacity events; enforces per-event email uniqueness (attendees may register for multiple distinct events, but not twice for the same event).
- **Cryptographic QR Tickets (`/qr-image/<registration_id>` & `/download-qr/<registration_id>`)**: Encodes only an unpredictable `secrets.token_urlsafe(32)` verification token (never personal data) and renders PNG images in memory.
- **Automated Email Confirmation (`email_service.py`)**: Sends branded HTML confirmation emails with inline + attached PNG QR tickets via **Resend** (production) or **Gmail SMTP** (local development), tracking real delivery status (`Sent` or `Failed (...)`) and preventing duplicate sends when `email_status == 'Sent'`.
- **Event-Scoped QR Scanner & Manual Check-In (`/admin/scanner`)**: Uses `html5-qrcode` for live camera scanning plus a manual Registration ID form. Requires selecting an active event and validates tokens server-side (`POST /api/verify-qr`, `POST /api/manual-checkin`), blocking tickets from other events (`wrong_event`) and duplicate check-ins (`already_checked_in`).
- **Reporting & CSV Export (`/admin/dashboard`, `/admin/participants`, `/admin/attendance`, `/admin/export`)**: Real-time statistics, event/status filtering, sorting, pagination, and UTF-8 BOM CSV exports (`registrations` or `attendance`) with spreadsheet formula-injection protection.
- **Health Endpoint (`/health`)**: Returns JSON database connectivity status (`{"status": "ok", "database": "ok", "backend": "sqlite"|"postgresql"}`).

---

## 3. User Roles & Permissions

| Role | Accessible Routes | Capabilities & Restrictions |
| :--- | :--- | :--- |
| **Public Attendee** *(Unauthenticated)* | `GET /`, `GET/POST /events/<slug>/register`, `POST /register`, `GET /success/<registration_id>`, `GET /qr-image/<registration_id>`, `GET /download-qr/<registration_id>`, `GET /health` | View `open` events, register when open/under capacity/not past, view own confirmation page and download QR PNG. Cannot access `/admin/*` or `/api/*`, and draft events return HTTP 404. |
| **Administrator** *(Authenticated Session)* | `GET/POST /admin/login`, `GET /admin/logout`, `GET /admin/dashboard`, `GET /admin/events*`, `GET /admin/participants`, `GET /admin/scanner`, `GET /admin/attendance`, `GET /admin/export`, `POST /api/verify-qr`, `POST /api/manual-checkin` | Full multi-event CRUD, status management, participant inspection, QR/manual check-in, and CSV export. Protected by `@admin_required` and CSRF tokens. |

---

## 4. Technology Stack

- **Backend:** Python 3, Flask (`>=3.1.0`), Jinja2, Werkzeug (`>=3.1.0`, PBKDF2 password hashing + `ProxyFix`), `python-dotenv` (`>=1.0.1`)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript, local `html5-qrcode` (`v2.3.8`)
- **QR Code Generation:** `qrcode` (`>=8.0`), `Pillow` (`>=11.0.0`), Python `secrets`
- **Databases:** SQLite (`sqlite3`, local development) and Supabase PostgreSQL via `psycopg[binary]` (`>=3.2.0`)
- **Email Delivery:** Resend Python SDK (`resend>=2.0.0`) for production; Gmail SMTP (`smtplib` + `EmailMessage`) for local development
- **Hosting:** Vercel Serverless Functions (root `app.py` zero-config entrypoint)

---

## 5. System Architecture & Data Flow

```text
Attendee Browser                       Flask App (app.py)                      PostgreSQL / SQLite
----------------                       ------------------                      ---------------------
GET /events/<slug>/register ---------> Validate event status & capacity -----> Query events table
POST /events/<slug>/register --------> Validate fields + duplicate email ----> Atomic transaction:
                                       Generate reg_id + qr_token              lock event, check capacity,
                                       Generate QR PNG bytes in memory         insert participant
                                       Send ticket via Resend / Gmail SMTP --> Update email_status
GET /success/<reg_id> <--------------- Render ticket + /qr-image/<reg_id>

Organizer Browser (/admin/scanner)
----------------------------------
Select Event + Scan QR (html5-qrcode)
POST /api/verify-qr -----------------> Verify @admin_required + CSRF --------> Transaction lock row:
  { event_id, qr_token }               Check participant.event_id == event_id  check attendance_status,
                                       Reject wrong_event / already_checked_in update check_in_time
```

---

## 6. Project Directory Structure

```text
evesy/
├── app.py                        # Flask application factory, routes, auth, CSRF, APIs
├── config.py                     # Environment-based configuration (Config class)
├── database.py                   # Dual SQLite & PostgreSQL data access + v1 migration
├── qr_generator.py               # Secure tokens, IDs, in-memory & local PNG QR generation
├── email_service.py              # Resend & Gmail SMTP confirmation email delivery
├── requirements.txt              # Python dependencies
├── vercel.json                   # Vercel security headers & schema configuration
├── .vercelignore                 # Excludes venv, tests, .env, local DBs & PNGs from Vercel
├── .env.example                  # Environment variable template (no real secrets)
├── .gitignore                    # Git exclusions
├── README.md                     # Project technical documentation
├── docs/
│   ├── Evesy_User_Guide.md       # Editable Markdown source for the user manual
│   └── Evesy_User_Guide.pdf      # Formatted SaaS-style PDF user guide
├── migrations/
│   ├── 001_init_supabase.sql     # Base PostgreSQL schema + RLS policies
│   └── 002_multi_event_supabase.sql # Multi-event schema migration + backfill + RLS
├── templates/
│   ├── base.html                 # Shared public/admin layout & sidebar navigation
│   ├── events_public.html        # Public published events directory (/)
│   ├── register.html             # Event-specific registration form
│   ├── success.html              # Confirmation & QR ticket page
│   ├── login.html                # Admin sign-in page
│   ├── dashboard.html            # Multi-event admin dashboard
│   ├── events.html               # Admin events list & status controls
│   ├── event_form.html           # Create / edit event form
│   ├── event_detail.html         # Event overview, share link & CSV actions
│   ├── participants.html         # Searchable/filterable participants table & QR modal
│   ├── scanner.html              # Event-scoped QR camera & manual check-in page
│   ├── attendance.html           # Event-scoped attendance log & CSV export links
│   └── error.html                # Branded 404 / 500 error page
├── static/
│   ├── css/style.css             # Evesy Navy/Blue responsive stylesheet
│   ├── js/html5-qrcode.min.js    # Bundled QR scanner library
│   ├── js/scanner.js             # Event-aware camera & manual check-in client logic
│   ├── images/evesy-logo.svg     # Vector Evesy logo
│   └── qr_codes/                 # Local-dev QR PNG output directory (gitignored)
├── database/                     # Local SQLite database directory (gitignored)
└── tests/
    └── test_evesy.py             # Automated unittest suite
```

---

## 7. System Requirements & Prerequisites

- **Operating System (Local):** Windows 10 / 11 (or macOS / Linux)
- **Python:** Python 3.10+ (tested locally on Python 3.14.3)
- **Browser (Admin QR Scanner):** Modern Chrome, Edge, Firefox, or Safari with webcam access over `http://127.0.0.1`, `http://localhost`, or `https://`
- **Production Accounts (for deployment):** GitHub, Vercel, Supabase, and Resend accounts

---

## 8. Windows Local Installation & Setup

Open **Windows PowerShell** and run the following commands:

### 1. Navigate to the Project Directory
```powershell
cd "c:\Users\ACER\Downloads\SIA Projects\evesy"
```

### 2. Create and Activate the Virtual Environment
```powershell
python -m venv venv
venv\Scripts\activate
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Local Environment (`.env`)
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
Edit `.env` for local development:
- Keep `APP_ENV=development` and leave `DATABASE_URL=` blank to use SQLite.
- Set a strong random `SECRET_KEY`:
  ```powershell
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- Set `ADMIN_USERNAME` and `ADMIN_PASSWORD` for initial admin seeding.
- Keep `EMAIL_PROVIDER=smtp` and enter your Gmail address + **16-character Gmail App Password** in `MAIL_USERNAME` and `MAIL_PASSWORD` (requires 2-Step Verification on your Google Account).

---

## 9. Environment Variable Reference

All configuration values are loaded in `config.py` from `.env` (local) or Vercel Project Settings (production).

| Variable | Required | Default / Example | Purpose |
| :--- | :--- | :--- | :--- |
| `APP_ENV` | Recommended | `development` / `production` | Controls production cookie security (`SESSION_COOKIE_SECURE`), `PREFERRED_URL_SCHEME`, and default email provider. |
| `SECRET_KEY` | **Yes** | 64-char hex string | Signs Flask session cookies and CSRF tokens. Must be set explicitly in production so sessions persist across serverless instances. |
| `DATABASE_URL` | Prod only | Empty locally; Supabase Pooler URI in prod | When set (`postgres://` or `postgresql://`), switches `database.py` to PostgreSQL; when empty, uses local SQLite. |
| `ADMIN_USERNAME` | Initial setup | `admin` | Username seeded into `admins` on startup when the `admins` table is empty. |
| `ADMIN_PASSWORD` | Initial setup | Strong password | Plaintext password hashed via Werkzeug (`generate_password_hash`) during initial seeding only. |
| `EMAIL_PROVIDER` | Recommended | `smtp` (dev) / `resend` (prod) | Selects email backend (`smtp` or `resend`). Auto-defaults to `resend` if `APP_ENV=production` or `RESEND_API_KEY` is set. |
| `RESEND_API_KEY` | When `resend` | `re_...` | API key for the Resend Python SDK. |
| `EMAIL_FROM` | When `resend` | `Evesy Events <tickets@yourdomain.com>` | Verified sender address used by Resend (and optional `From` header for SMTP). |
| `MAIL_SERVER` | When `smtp` | `smtp.gmail.com` | SMTP server hostname for local email delivery. |
| `MAIL_PORT` | When `smtp` | `587` | STARTTLS SMTP port for local email delivery. |
| `MAIL_USERNAME` | When `smtp` | `your_email@gmail.com` | Gmail address used for SMTP login. |
| `MAIL_PASSWORD` | When `smtp` | Gmail App Password | 16-character Gmail App Password used for SMTP login. |

> **Note:** Single-event variables (`EVENT_NAME`, `EVENT_DATE`, `EVENT_TIME`, `EVENT_VENUE`) from earlier versions are no longer used by `config.py`; all event details are stored in the `events` table. Vercel also injects `VERCEL=1` automatically in serverless environments.

---

## 10. SQLite vs. Supabase PostgreSQL

| Aspect | Local SQLite (`database/event_registration.db`) | Production Supabase PostgreSQL |
| :--- | :--- | :--- |
| **Activation** | `DATABASE_URL` is empty | `DATABASE_URL` starts with `postgres://` or `postgresql://` |
| **Driver** | Python built-in `sqlite3` | `psycopg[binary]` (`dict_row`, `connect_timeout=10`) |
| **SSL & Pooling** | Local file access | Forces `sslmode=require` and `prepare_threshold=None` for Supabase PgBouncer transaction pooler (port `6543`) |
| **Concurrency Locking** | `BEGIN IMMEDIATE;` transaction lock | Row-level locking (`SELECT ... FOR UPDATE` / `FOR UPDATE OF p`) |
| **Schema Initialization** | Auto-initialized and auto-migrated from v1 in `init_db()` | Managed explicitly via SQL scripts in `migrations/` (`init_db()` logs and defers if unreachable at import) |
| **QR PNG Storage** | Writes local copy to `static/qr_codes/` and serves in-memory | Skips disk writes on Vercel (`IS_PRODUCTION` / `VERCEL=1`); generates QR PNGs in memory on demand |

---

## 11. Supabase Setup & Database Migrations

1. Create a free project in **Supabase**.
2. Open **SQL Editor** in your Supabase dashboard and run the migration scripts **in exact order**:
   - **First:** [migrations/001_init_supabase.sql](file:///c:/Users/ACER/Downloads/SIA%20Projects/evesy/migrations/001_init_supabase.sql) — creates `public.participants` and `public.admins`, sets indexes, enables Row Level Security (RLS), and revokes `anon`/`authenticated` PostgREST access.
   - **Second:** [migrations/002_multi_event_supabase.sql](file:///c:/Users/ACER/Downloads/SIA%20Projects/evesy/migrations/002_multi_event_supabase.sql) — creates `public.events` with RLS enabled, safely adds `participants.event_id` (backfilling any pre-existing rows into a default event without deleting data), enforces `fk_participants_event`, and replaces the global email unique index with per-event `idx_participants_event_email_lower`.
3. In Supabase, open **Connect** (or **Project Settings → Database**) and copy the **Transaction pooler** connection URI (port `6543`, IPv4-compatible for Vercel serverless functions):
   ```text
   postgresql://postgres.<project-ref>:<db-password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require
   ```

---

## 12. Resend Email Setup & Sender Verification

1. Create an account on **Resend** and generate an API key (`RESEND_API_KEY`).
2. Add and verify your sending domain in **Resend → Domains** (configure the required SPF/DKIM DNS records).
3. Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, and `EMAIL_FROM` (using an address on your verified domain, e.g., `Evesy Events <tickets@yourdomain.com>`).

> **Important:** Resend's unverified test sender (`onboarding@resend.dev`) only permits sending to the email address of your own Resend account. Sending to external attendee emails with an unverified domain or `onboarding@resend.dev` will cause Resend to return a `ValidationError` (recorded by Evesy as `Failed (Resend ValidationError)` without losing the registration).

---

## 13. Admin Account Initialization

- **Automatic Seeding:** On application startup, `seed_initial_admin()` checks `SELECT COUNT(*) FROM admins`. If the table has 0 rows and both `ADMIN_USERNAME` and `ADMIN_PASSWORD` are set, it hashes the password with Werkzeug (`generate_password_hash`) and creates the initial admin.
- **Interactive CLI Setup:** Create or reset an admin account anytime against whichever database (`SQLite` or `DATABASE_URL`) is currently configured in `.env`:
  ```powershell
  venv\Scripts\activate
  python app.py --create-admin
  ```
- In production, after verifying you can sign in to `/admin/login`, you may optionally remove `ADMIN_PASSWORD` from Vercel environment variables.

---

## 14. Running Locally & Running Tests

### Run the Application Locally
```powershell
venv\Scripts\activate
python app.py
```
- Public Events Portal: `http://127.0.0.1:5000/`
- Admin Login: `http://127.0.0.1:5000/admin/login`
- Health Check: `http://127.0.0.1:5000/health`

### Run Automated Tests
```powershell
venv\Scripts\python.exe -m unittest discover -s tests -v
```
The test suite in [tests/test_evesy.py](file:///c:/Users/ACER/Downloads/SIA%20Projects/evesy/tests/test_evesy.py) runs against isolated temporary SQLite databases and covers event CRUD, capacity/closed/draft/past blocks, per-event duplicate email prevention, in-memory QR rendering/download, mocked Resend & SMTP email content, event-scoped QR/manual check-in (`wrong_event` and `already_checked_in`), v1-to-multi-event SQLite migration, CSV export escaping, auth/CSRF, `/health`, and mocked PostgreSQL adapter checks.

---

## 15. Deploying to Vercel & GitHub Workflow

### Vercel Serverless Constraints
- **Read-only / Ephemeral Filesystem:** Vercel functions cannot persist SQLite files or generated PNGs in `static/qr_codes/` across requests. Evesy addresses this by connecting to Supabase PostgreSQL via `DATABASE_URL` and generating QR PNGs in memory (`qr_generator.generate_qr_bytes`) for `/qr-image/<id>`, `/download-qr/<id>`, and email attachments.
- **Entrypoint & Bundling:** Vercel zero-config Python support detects `app` in root `app.py`, installs `requirements.txt`, applies security headers from `vercel.json`, and excludes `venv/`, `tests/`, `.env*`, `.git/`, `database/*.db`, and `static/qr_codes/*.png` via `.vercelignore`.
- **Reverse Proxy:** `ProxyFix` in `app.py` handles Vercel HTTPS termination so secure cookies and external URLs resolve with `https://`.

### GitHub & Vercel Deployment Steps
1. Keep `.env`, `venv/`, `database/*.db`, and `static/qr_codes/*.png` untracked (verified via `.gitignore`).
2. Merge or push your ready branch (e.g., `feature/multi-event` into `deploy/vercel-supabase-resend` or `main`) to https://github.com/YzP0616/Evesy.
3. In **Vercel → Add New Project**, import `YzP0616/Evesy` (set **Root Directory** to `evesy` if the repo contains a parent folder, or `.` if `app.py` is at repo root).
4. Add the environment variables from [Section 9](#9-environment-variable-reference) in **Vercel → Settings → Environment Variables** (ensure legacy `EVENT_NAME`, `EVENT_DATE`, `EVENT_TIME`, `EVENT_VENUE` are removed).
5. Deploy and verify `https://<your-vercel-domain>/health` returns `{"status": "ok", "database": "ok", "backend": "postgresql"}`.

---

## 16. Security Considerations

- **Password Hashing:** Uses `werkzeug.security.generate_password_hash` and `check_password_hash`; plaintext passwords are never stored.
- **Route Authorization & CSRF:** Every `/admin/*` (except `/admin/login` and `/admin/logout`) and `/api/*` endpoint is protected by `@admin_required`. All `POST`/`PUT`/`PATCH`/`DELETE` requests validate a session-bound CSRF token (`hmac.compare_digest`) via hidden form inputs or `X-CSRF-Token` headers.
- **Session Cookies:** `HttpOnly=True`, `SameSite="Lax"`, and `Secure=True` in production (`IS_PRODUCTION`).
- **Supabase Data API Lockdown:** Both `001_init_supabase.sql` and `002_multi_event_supabase.sql` enable Row Level Security on `participants`, `admins`, and `events` and revoke `anon`/`authenticated` privileges so database passwords, QR tokens, and PII never reach browser JavaScript.
- **QR Token Secrecy:** QR payloads contain only `qr_token`; `/success/<registration_id>` never exposes `email`, `contact_number`, or `qr_token` in HTML.
- **CSV Formula Injection Defense:** `_safe_csv_cell()` prefixes values starting with `=`, `+`, `-`, or `@` with `'`.
- **Security Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and `Referrer-Policy: strict-origin-when-cross-origin` are applied on responses and in `vercel.json`.

---

## 17. Troubleshooting

- **`Failed (Resend ValidationError)` on confirmation page:** Ensure `EMAIL_FROM` uses a domain verified in Resend (or send only to your own Resend account email when testing with `onboarding@resend.dev`).
- **`Failed (SMTP Authentication Error)` locally:** Enable 2-Step Verification on your Google account and use a 16-character Gmail App Password in `MAIL_PASSWORD`.
- **Camera does not start in `/admin/scanner`:** Browsers require HTTPS (automatic on `*.vercel.app`) or `http://127.0.0.1` / `http://localhost` for `getUserMedia`. Confirm no other app is locking the webcam, or use **Manual Registration ID Lookup**.
- **PostgreSQL SSL or pooler errors:** Verify `DATABASE_URL` uses the Supabase **Transaction pooler** (port `6543`) and includes `sslmode=require`.
- **Admin session expires immediately on Vercel:** Verify `SECRET_KEY` is explicitly configured in Vercel Environment Variables (without it, each serverless cold start generates a new random key).

---

## 18. Known Limitations & Unverified Integrations

- **Live External Integrations:** In this repository, automated unit tests verify Resend (`resend.Emails.send`) and PostgreSQL (`psycopg.connect`) using mocks. End-to-end live integration with a production Supabase instance, verified Resend domain, Vercel serverless deployment, and physical webcam hardware requires live environment configuration and manual confirmation.
- **No Self-Service Email Resend UI:** If an initial email fails due to temporary SMTP/Resend misconfiguration, the participant can still download their QR ticket immediately on `/success/<registration_id>` or from `/admin/participants`; there is currently no "Resend Email" button in the admin table.
- **No Event Delete UI:** Events can be moved to `draft` (hidden publicly) or `closed`, and edited, but deletion is intentionally omitted (`ON DELETE RESTRICT`) to protect participant/attendance integrity.
- **Single-Event `POST /register` Compatibility:** `POST /register` remains only as a compatibility endpoint when `event_slug` or `event_id` is posted; standard registration uses `/events/<slug>/register`.

---

## 19. Future Improvements

- Add an admin **"Resend Confirmation Email"** action on `/admin/participants` for records with `Failed (...)` email status.
- Support multiple admin accounts / role management inside the admin UI (currently managed via `python app.py --create-admin`).
- Add a **Draft/Past Event Archive** filter on `/admin/events` and optional pagination as event volume grows.

---

## 20. License

No license has been specified for this repository.
