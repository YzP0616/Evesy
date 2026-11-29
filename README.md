# Evesy – Multi-Event Registration and Attendance Management System

**Tagline:** *Every Event, Easily.*

Evesy is a full-stack Flask web application for managing **multiple independent events**, participant registrations, event-specific QR code tickets, automated confirmation emails, and on-site QR attendance scanning. It supports **local Windows development (SQLite + Gmail SMTP)** and **public serverless deployment (Vercel + Supabase PostgreSQL + Resend)**.

---

## System Features

1. **Multi-Event Management (`/admin/events`)**
   - Create, edit, publish/open, and close registration for unlimited independent events.
   - Configure event name, description, date, start/end time, venue, registration status (`open`, `closed`, `draft`), and optional registration capacity.
   - View event-specific KPIs, public registration links, recent activity, participant lists, and CSV reports.

2. **Event-Specific Public Registration (`/` & `/events/<slug>/register`)**
   - Public directory (`/`) lists all open events with remaining spot counts.
   - Each event has its own dedicated registration page (`/events/<slug>/register`).
   - Enforces per-event duplicate email prevention (same participant can register for multiple different events, but never twice for the same event).
   - Blocks registration for unpublished (`draft`), `closed`, past, or full-capacity events.

3. **In-Memory QR Code Generation (`qr_generator.py`)**
   - Generates unique `secrets.token_urlsafe(32)` tokens per registration.
   - Renders QR PNGs in memory (`/qr-image/<registration_id>` and `/download-qr/<registration_id>`) so serverless deployments on Vercel do not rely on mutable local storage.

4. **Event-Scoped QR Attendance Scanner (`/admin/scanner`)**
   - Administrator selects the active event before scanning (`html5-qrcode` camera or manual Registration ID lookup).
   - Rejects QR codes or Registration IDs belonging to a different event (`wrong_event`), prevents duplicate check-ins (`already_checked_in`), and updates live event counters.

5. **Dynamic Event Email Notifications (`email_service.py`)**
   - Dynamically embeds each event's name, date, time, venue, and QR ticket from the database.
   - Supports **Resend** (`EMAIL_PROVIDER=resend`) for production and **Gmail SMTP** (`EMAIL_PROVIDER=smtp`) for local development.

6. **Event-Scoped Reporting & CSV Exports (`/admin/attendance` & `/admin/export`)**
   - Filter dashboard, participants, and attendance records by event.
   - Export separate event-specific **Registrations CSV** and **Attendance CSV** reports with spreadsheet formula-injection protection.

---

## Project Structure

```text
evesy/
├── app.py
├── config.py
├── database.py
├── qr_generator.py
├── email_service.py
├── requirements.txt
├── vercel.json
├── .vercelignore
├── .env.example
├── .gitignore
├── README.md
├── migrations/
│   ├── 001_init_supabase.sql
│   └── 002_multi_event_supabase.sql
├── templates/
│   ├── base.html
│   ├── events_public.html
│   ├── register.html
│   ├── success.html
│   ├── login.html
│   ├── dashboard.html
│   ├── events.html
│   ├── event_form.html
│   ├── event_detail.html
│   ├── participants.html
│   ├── scanner.html
│   ├── attendance.html
│   └── error.html
├── static/
│   ├── css/style.css
│   ├── js/html5-qrcode.min.js
│   ├── js/scanner.js
│   └── images/evesy-logo.svg
├── database/
└── tests/
    └── test_evesy.py
```

---

## Local Windows Setup (SQLite + Gmail SMTP)

```powershell
cd "c:\Users\ACER\Downloads\SIA Projects\evesy"
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

- Copy `.env.example` to `.env` and leave `DATABASE_URL` empty for local SQLite (`database/event_registration.db`).
- Existing single-event SQLite databases are safely upgraded automatically on startup without deleting participant records.
- Create or update an admin account anytime via `python app.py --create-admin`.

---

## Production Setup: Supabase + Resend + Vercel

### 1. Apply Supabase SQL Migrations (In Order)
Open **Supabase → SQL Editor** and run:
1. [migrations/001_init_supabase.sql](migrations/001_init_supabase.sql) *(if setting up a brand-new database)*
2. [migrations/002_multi_event_supabase.sql](migrations/002_multi_event_supabase.sql) *(adds `events`, `participants.event_id`, backfills any existing rows safely, updates per-event email uniqueness, and locks down RLS)*

### 2. Environment Variables (Vercel Project Settings)
Event details now live in the database, so `EVENT_NAME`, `EVENT_DATE`, `EVENT_TIME`, and `EVENT_VENUE` are **no longer required**. Configure:
- `APP_ENV=production`
- `SECRET_KEY=<64-char random hex>`
- `DATABASE_URL=<Supabase Transaction Pooler URI on port 6543 with sslmode=require>`
- `EMAIL_PROVIDER=resend`
- `RESEND_API_KEY=<your Resend API key>`
- `EMAIL_FROM=Evesy Events <tickets@yourdomain.com>`
- `ADMIN_USERNAME=<initial admin username>`
- `ADMIN_PASSWORD=<initial admin password>`

### 3. Deploy to Vercel
Push your chosen branch to GitHub, import the repository in Vercel, set the environment variables above, and verify `https://<your-domain>/health` returns `{"status": "ok", "database": "ok", "backend": "postgresql"}`.

---

## Testing

```powershell
venv\Scripts\python.exe -m unittest discover -s tests -v
```
