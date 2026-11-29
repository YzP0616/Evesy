# Evesy – Event Registration and Attendance Management System

**Tagline:** *Every Event, Easily.*

Evesy is a full-stack Flask web application built for event registration, unique QR code ticket generation, automated email confirmation, and on-site QR attendance scanning. It supports **local Windows development (SQLite + Gmail SMTP)** and **public serverless deployment (Vercel + Supabase PostgreSQL + Resend)**.

---

## System Features

1. **Public Attendee Registration (`/` & `/register`)**
   - Validated registration form (Full Name, Email Address, Organization/School/Company, Contact Number).
   - Case-insensitive duplicate email prevention enforced in application logic and database constraints.
   - Automatic generation of a unique Registration ID (`EVS-YYYY-XXXXXX`) and cryptographically random QR verification token (`secrets.token_urlsafe(32)`).
   - Instant confirmation page (`/success/<registration_id>`) with in-memory QR rendering (`/qr-image/<registration_id>`) and PNG download (`/download-qr/<registration_id>`).

2. **QR Code Ticket Generation (`qr_generator.py`)**
   - Encodes only the unpredictable verification token (never personal data).
   - Generates PNG bytes in memory (`generate_qr_bytes`) so serverless deployments on Vercel do not depend on mutable local storage, while still writing local PNG copies under `static/qr_codes/` in local development.

3. **Automated Email Confirmation (`email_service.py`)**
   - **Production (`EMAIL_PROVIDER=resend`)**: Sends branded HTML tickets via the Resend HTTPS API with in-memory PNG QR attachments.
   - **Local Development (`EMAIL_PROVIDER=smtp`)**: Sends branded HTML tickets via Gmail SMTP (`smtplib` + `EmailMessage` + STARTTLS).
   - Tracks real delivery status (`Sent` or detailed `Failed (...)`) in the database and skips duplicate sends when `email_status` is already `Sent`.

4. **On-Site QR Attendance Scanner (`/admin/scanner`)**
   - Live browser webcam scanning via `html5-qrcode` with camera selection and Start/Stop controls.
   - Backend verification (`POST /api/verify-qr`) and manual Registration ID fallback (`POST /api/manual-checkin`).
   - Atomic transaction row locking (`BEGIN IMMEDIATE` on SQLite, `SELECT ... FOR UPDATE` on PostgreSQL) prevents duplicate check-ins even under concurrent scans.

5. **Authenticated Admin Portal (`/admin/*`)**
   - Werkzeug password hashing, protected admin routes, CSRF protection, secure session cookies, and `/health` check endpoint.
   - **Dashboard (`/admin/dashboard`)**: Real-time statistics and recent activity feed.
   - **Participant Management (`/admin/participants`)**: Search, filter, sort, pagination, details modal, and QR ticket download.
   - **Attendance Records & Export (`/admin/attendance` & `/admin/export`)**: Filtered attendance logs and UTF-8 BOM CSV export with spreadsheet formula-injection protection.

---

## Technology Stack

- **Frontend:** HTML5, CSS3, Vanilla JavaScript, `html5-qrcode`
- **Backend:** Python, Flask, Jinja2, Werkzeug (`ProxyFix` + password hashing), `python-dotenv`
- **Databases:** SQLite (local development) / Supabase PostgreSQL via `psycopg[binary]` (production)
- **QR Generation:** `qrcode`, `Pillow`, `secrets`
- **Email Delivery:** Resend Python SDK (`resend`) for production / Gmail SMTP for local dev
- **Hosting:** Vercel Serverless Functions (zero-config root `app.py`)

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
│   └── 001_init_supabase.sql
├── templates/
│   ├── base.html
│   ├── register.html
│   ├── success.html
│   ├── login.html
│   ├── dashboard.html
│   ├── participants.html
│   ├── scanner.html
│   ├── attendance.html
│   └── error.html
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   │   ├── html5-qrcode.min.js
│   │   └── scanner.js
│   ├── images/
│   │   └── evesy-logo.svg
│   └── qr_codes/
├── database/
│   └── event_registration.db
└── tests/
    └── test_evesy.py
```

---

## Local Windows Setup (SQLite + Gmail SMTP)

### 1. Create Virtual Environment & Install Dependencies
```powershell
cd "c:\Users\ACER\Downloads\SIA Projects\evesy"
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Local `.env`
Copy `.env.example` to `.env`. For local SQLite development, leave `DATABASE_URL` empty and keep `APP_ENV=development`:

```env
APP_ENV=development
SECRET_KEY=replace_with_a_random_hex_key
DATABASE_URL=
ADMIN_USERNAME=admin
ADMIN_PASSWORD=YourStrongLocalPassword
EMAIL_PROVIDER=smtp
MAIL_USERNAME=your_email@gmail.com
MAIL_PASSWORD=your_16_char_gmail_app_password
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
```

### 3. Initialize Admin & Run Locally
The SQLite database (`database/event_registration.db`) initializes automatically on startup. To create or update an admin manually:
```powershell
python app.py --create-admin
```
Start the server:
```powershell
python app.py
```
Access `http://127.0.0.1:5000/` (registration) and `http://127.0.0.1:5000/admin/login` (admin portal).

---

## Production Setup: Supabase + Resend + Vercel

### Step 1: Supabase PostgreSQL Setup
1. Create a free project in [Supabase](https://supabase.com/).
2. Open **SQL Editor** in your Supabase dashboard, paste the contents of [migrations/001_init_supabase.sql](migrations/001_init_supabase.sql), and click **Run**.
   - This creates `public.participants`, `public.admins`, case-insensitive unique indexes, lookup indexes, and enables **Row Level Security (RLS)** revoking `anon` and `authenticated` PostgREST access so all data remains strictly server-side.
3. Go to **Connect** (or **Project Settings → Database**) and copy the **Transaction pooler** connection string (port `6543`, IPv4-compatible for Vercel serverless functions):
   ```text
   postgresql://postgres.<project-ref>:<your-db-password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require
   ```

### Step 2: Resend Email Setup
1. Create an account at [Resend](https://resend.com/) and create an **API Key** (`RESEND_API_KEY`).
2. Add and verify your sending domain in Resend (for initial testing to your own Resend account email only, Resend provides `onboarding@resend.dev`; for public attendees, verify a custom domain such as `tickets@yourdomain.com`).
3. Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, and `EMAIL_FROM` in Vercel Environment Variables.

### Step 3: Deploy to Vercel
1. Push your repository to **GitHub** (ensure `.env`, `venv/`, `database/*.db`, and `static/qr_codes/*.png` are excluded via `.gitignore`).
2. In **Vercel**, click **Add New → Project** and import your GitHub repository.
3. Leave the Framework Preset / Root Directory as the `evesy` folder (Vercel automatically detects `app` in `app.py` and installs `requirements.txt`).
4. Add the following **Environment Variables** in Vercel Project Settings (Production & Preview):
   - `APP_ENV` = `production`
   - `SECRET_KEY` = strong 64-char random hex string (`python -c "import secrets; print(secrets.token_hex(32))"`)
   - `DATABASE_URL` = your Supabase **Transaction Pooler** PostgreSQL URI (port `6543`, `sslmode=require`)
   - `EMAIL_PROVIDER` = `resend`
   - `RESEND_API_KEY` = your Resend API key
   - `EMAIL_FROM` = `Evesy Events <tickets@yourdomain.com>`
   - `ADMIN_USERNAME` = initial admin username (seeded once if `admins` is empty)
   - `ADMIN_PASSWORD` = strong initial admin password
   - `EVENT_NAME`, `EVENT_DATE`, `EVENT_TIME`, `EVENT_VENUE`
5. Deploy! Visit `https://your-app.vercel.app/health` to confirm `{"status": "ok", "database": "ok", "backend": "postgresql"}`.

---

## Testing

Run the automated test suite locally:
```powershell
venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Production Security Notes
- **Admin Initialization:** Once the initial admin user is seeded in Supabase, you may remove `ADMIN_PASSWORD` from Vercel environment variables or rotate it anytime via `python app.py --create-admin` pointing to `DATABASE_URL`.
- **HTTPS & Cookies:** `APP_ENV=production` automatically enables `SESSION_COOKIE_SECURE=True`, `HttpOnly`, `SameSite=Lax`, and `ProxyFix` for Vercel HTTPS termination.
- **No Exposed Supabase Keys:** Evesy connects directly from Flask on the server via `DATABASE_URL` and locks down Supabase PostgREST (`anon` / `authenticated`) via RLS.
- **Camera Permissions:** Browser webcam scanning in `html5-qrcode` requires HTTPS (provided automatically by Vercel `*.vercel.app` domains) or `localhost` / `127.0.0.1`.
