# Evesy – Event Registration and Attendance Management System

**Tagline:** *Every Event, Easily.*

Evesy is a full-stack web application built with Python, Flask, and SQLite to streamline event registration, unique QR code ticket generation, automated Gmail confirmation emails, and on-site QR code attendance scanning.

---

## System Features

1. **Public Attendee Registration (`/` & `/register`)**
   - Validated registration form (Full Name, Email Address, Organization/School/Company, Contact Number).
   - Duplicate email prevention (case-insensitive check + SQLite `UNIQUE` constraint).
   - Automatic generation of a unique Registration ID (`EVS-YYYY-XXXXXX`) and cryptographically random QR verification token (`secrets.token_urlsafe(32)`).
   - Instant confirmation ticket page (`/success/<registration_id>`) with QR ticket download (`/download-qr/<registration_id>`).

2. **QR Code Ticket Generation (`qr_generator.py`)**
   - Generates high-contrast PNG QR codes stored in `static/qr_codes/`.
   - Encodes only the unpredictable verification token (no personal data embedded in the QR code).

3. **Automated Email Confirmation (`email_service.py`)**
   - Sends branded HTML confirmation emails via Gmail SMTP (`EmailMessage` + `smtplib` + STARTTLS).
   - Embeds the QR code inline and attaches the PNG ticket for offline access.
   - Records real email delivery status (`Sent` or detailed failure status) in SQLite; registration still completes cleanly if SMTP is unconfigured or fails.

4. **On-Site QR Attendance Scanner (`/admin/scanner`)**
   - Live browser webcam scanning via `html5-qrcode` with Start/Stop controls and camera selector.
   - Backend verification (`POST /api/verify-qr`) and manual Registration ID fallback (`POST /api/manual-checkin`).
   - Atomic check-in locking prevents duplicate check-ins and displays clear status feedback for Valid, Already Checked In, Invalid QR, and Database Error scenarios.

5. **Authenticated Admin Portal (`/admin/*`)**
   - Werkzeug PBKDF2 password hashing, protected admin routes, session cookies, and CSRF token protection.
   - **Dashboard (`/admin/dashboard`)**: Real-time statistics (Total Registered, Checked In, Not Checked In, Attendance %) and recent activity feed.
   - **Participant Management (`/admin/participants`)**: Search, filter by status, sort, paginate, inspect participant details, and view/download QR codes.
   - **Attendance Records & Export (`/admin/attendance` & `/admin/export`)**: Filter attendance logs and export UTF-8 BOM CSV reports for Excel.

---

## Technology Stack

- **Frontend:** HTML5, CSS3, Vanilla JavaScript, `html5-qrcode`
- **Backend:** Python, Flask, Jinja2, Werkzeug, `python-dotenv`
- **Database:** SQLite (`database/event_registration.db`)
- **QR Generation:** `qrcode`, `Pillow`, `secrets`
- **Email Automation:** Gmail SMTP (`smtplib`, `email.message.EmailMessage`)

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
├── .env
├── .env.example
├── .gitignore
├── README.md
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
└── database/
    └── event_registration.db
```

---

## Installation Guide (Windows 10 / 11)

### 1. Open the Project Folder
```powershell
cd "c:\Users\ACER\Downloads\SIA Projects\evesy"
```

### 2. Create and Activate the Python Virtual Environment
```powershell
python -m venv venv
venv\Scripts\activate
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` (if not already present) and update the values:

```env
SECRET_KEY=your_long_random_secret_key
ADMIN_USERNAME=admin
ADMIN_PASSWORD=YourStrongAdminPassword
MAIL_USERNAME=your_email@gmail.com
MAIL_PASSWORD=your_gmail_app_password
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
EVENT_NAME=Evesy Tech & Innovation Summit 2026
EVENT_DATE=December 15, 2026
EVENT_TIME=9:00 AM - 5:00 PM
EVENT_VENUE=University Convention Hall, Main Campus
```

### 5. Database & Admin Initialization
The SQLite database (`database/event_registration.db`) and tables (`participants`, `admins`) are initialized automatically when the application starts for the first time. If the `admins` table is empty, `ADMIN_USERNAME` and `ADMIN_PASSWORD` from `.env` are hashed and seeded automatically.

You can also create or update an administrator account anytime via CLI:
```powershell
python app.py --create-admin
```

---

## Gmail SMTP & App Password Setup

Gmail requires a **16-character App Password** instead of your regular Google account password:

1. Sign in to your Google Account and go to **Security** (`https://myaccount.google.com/security`).
2. Enable **2-Step Verification** if it is not yet enabled.
3. Open **App passwords** (search for "App passwords" in Google Account settings).
4. Select an app name (e.g., `Evesy Flask App`) and click **Generate**.
5. Copy the 16-character password (without spaces) into `MAIL_PASSWORD` in your `.env` file, and set `MAIL_USERNAME` to your Gmail address.

> **Note:** If Gmail SMTP is not configured yet, Evesy still saves registrations and generates downloadable QR tickets, while accurately marking `email_status` as `Failed (SMTP not configured)`.

---

## Running the Application

```powershell
venv\Scripts\activate
python app.py
```

Open your browser and access:
- **Public Registration Page:** `http://127.0.0.1:5000/`
- **Admin Login Page:** `http://127.0.0.1:5000/admin/login`
- **Admin Dashboard:** `http://127.0.0.1:5000/admin/dashboard`
- **QR Attendance Scanner:** `http://127.0.0.1:5000/admin/scanner`

---

## Testing QR Code Generation & Camera Scanning

### Testing QR Code Generation
1. Open `http://127.0.0.1:5000/` and submit a participant registration.
2. Verify that you are redirected to `/success/<registration_id>` with a rendered QR code.
3. Check `static/qr_codes/` to confirm `<registration_id>.png` was created.
4. Click **Download QR Code** to verify the ticket downloads as a PNG file.

### Testing Camera Scanning
1. Sign in at `http://127.0.0.1:5000/admin/login`.
2. Navigate to **QR Scanner** (`http://127.0.0.1:5000/admin/scanner`).
3. Click **Start Scanning** and grant browser camera permissions (note: `localhost` / `127.0.0.1` is treated as a secure context by Chrome/Edge for webcam access).
4. Hold a generated QR ticket (on your phone screen or printed) in front of the webcam.
5. Verify the first scan marks the participant **Checked In** with a timestamp, and scanning the same QR code again reports **Already Checked In**.
6. If no webcam is connected, use the **Manual Registration ID Lookup** box on the same page.

---

## Troubleshooting

- **Camera permission denied or no camera found:** Ensure no other application (Zoom, Teams, Camera app) is locking the webcam, and access the site via `http://127.0.0.1:5000` or `http://localhost:5000`.
- **Gmail `SMTPAuthenticationError`:** Confirm 2-Step Verification is enabled and `MAIL_PASSWORD` is a Gmail App Password rather than your normal account password.
- **Database locked or schema reset needed:** Stop the server, delete `database/event_registration.db`, and run `python app.py` to re-initialize a clean database.
