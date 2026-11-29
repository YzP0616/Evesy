# Evesy – Event Registration and Attendance Management System
## User Guide & Administrator Manual

**Tagline:** *Every Event, Easily.*  
**Repository:** https://github.com/YzP0616/Evesy

---

## Table of Contents

1. [Document Purpose and Intended Audience](#1-document-purpose-and-intended-audience)
2. [System Overview](#2-system-overview)
3. [System Requirements and Browser Recommendations](#3-system-requirements-and-browser-recommendations)
4. [Participant Guide: Accessing the Event Portal](#4-participant-guide-accessing-the-event-portal)
5. [Participant Guide: Registering for an Event](#5-participant-guide-registering-for-an-event)
6. [Participant Guide: Receiving and Using QR Tickets](#6-participant-guide-receiving-and-using-qr-tickets)
7. [Administrator Guide: Accessing the Admin Login](#7-administrator-guide-accessing-the-admin-login)
8. [Administrator Guide: Dashboard Overview](#8-administrator-guide-dashboard-overview)
9. [Creating a New Event](#9-creating-a-new-event)
10. [Editing Event Information](#10-editing-event-information)
11. [Publishing, Closing, and Managing Event Status](#11-publishing-closing-and-managing-event-status)
12. [Viewing Event Details and Event Participants](#12-viewing-event-details-and-event-participants)
13. [Searching, Filtering, and Managing Participants](#13-searching-filtering-and-managing-participants)
14. [Scanning QR Codes During an Event](#14-scanning-qr-codes-during-an-event)
15. [Manual Participant Check-In](#15-manual-participant-check-in)
16. [Handling Invalid, Duplicate, or Wrong-Event QR Codes](#16-handling-invalid-duplicate-or-wrong-event-qr-codes)
17. [Viewing Attendance Records](#17-viewing-attendance-records)
18. [Exporting Participant and Attendance Data](#18-exporting-participant-and-attendance-data)
19. [Troubleshooting and Frequently Asked Questions](#19-troubleshooting-and-frequently-asked-questions)
20. [Security and Privacy Reminders](#20-security-and-privacy-reminders)
21. [Support and Maintenance Notes](#21-support-and-maintenance-notes)

---

## 1. Document Purpose and Intended Audience

This manual provides step-by-step operating instructions for **Evesy – Event Registration and Attendance Management System**.

- **Primary Audience (Event Administrators & Check-In Staff):** Organizers responsible for creating events, publishing registration pages, monitoring attendance metrics, scanning QR tickets at the venue, and exporting reports.
- **Secondary Audience (Event Participants):** Attendees browsing open events, completing registration forms, and presenting QR tickets for admission.

---

## 2. System Overview

Evesy manages multiple independent events inside one unified web application:

1. **Public Events Portal (`/`):** Displays all published (`Open`) events with schedule, venue, and remaining spot counts.
2. **Event-Specific Registration (`/events/<slug>/register`):** Collects participant details, validates uniqueness per event and capacity limits, generates a unique Registration ID (`EVS-YYYY-XXXXXX`) and cryptographic QR token, and triggers an email confirmation.
3. **Digital QR Ticket (`/success/<registration_id>`):** Displays the participant's QR check-in pass and provides a one-click PNG download (`/download-qr/<registration_id>`).
4. **Admin Portal (`/admin/*`):** Authenticated workspace for Dashboard analytics, Events Management, Participant Management, Event-Scoped QR Attendance Scanning, Attendance Logs, and CSV Exports.

---

## 3. System Requirements and Browser Recommendations

- **Participant Devices:** Any smartphone, tablet, or desktop computer with a modern web browser (Google Chrome, Microsoft Edge, Mozilla Firefox, or Apple Safari).
- **Administrator & Check-In Desk Devices:** Laptop, desktop, or mobile device with an integrated or USB webcam for QR scanning.
- **Browser Camera Requirement:** Live webcam scanning (`html5-qrcode`) requires a secure context—either `https://` (such as a Vercel deployment) or `http://127.0.0.1` / `http://localhost` during local use.
- **Offline Fallback:** If camera hardware is unavailable at the check-in desk, administrators can use **Manual Registration ID Lookup** on the same scanner screen.

---

## 4. Participant Guide: Accessing the Event Portal

1. Open the Evesy home URL (`/` — e.g., `http://127.0.0.1:5000/` locally or your public `https://<domain>/` URL).
2. Review the cards under **Browse & Register for Events**. Only events marked **Open for Registration** accept new attendees.
3. Click **Register for Event** on the event you wish to attend.

---

## 5. Participant Guide: Registering for an Event

1. On the event's registration page (`/events/<slug>/register`), confirm the event name, date, time, venue, and remaining spots in the navy summary panel.
2. Fill in all four required fields:
   - **Full Name** (2–120 characters)
   - **Email Address** (valid format; one registration per email address per event)
   - **Organization / School / Company** (2–150 characters)
   - **Contact Number** (7–15 digits; `+`, spaces, `-`, and parentheses allowed)
3. Click **Complete Registration & Get QR Ticket**.
4. Wait briefly while the button shows *"Generating QR Ticket & Sending Email..."* (multiple clicks are blocked automatically to prevent duplicate submissions).

> **Note:** You may register for multiple *different* events using the same email address, but you cannot register twice for the same event. Closed, past, or full-capacity events will display a notice instead of the form.

---

## 6. Participant Guide: Receiving and Using QR Tickets

1. After submitting, Evesy redirects you to `/success/<registration_id>`.
2. Your page displays:
   - Your **Full Name** and **Event Name**
   - A green confirmation banner if the email was sent, or an amber notice showing the delivery status if email delivery could not complete (your ticket is still valid!)
   - Your **QR Code Check-In Pass** and **Registration ID** (e.g., `EVS-2026-D1001A`)
3. Click **Download QR Code** to save `Evesy_Ticket_<registration_id>.png` to your device.
4. On event day, present the QR image (on your phone or printed) at the check-in desk, or provide your Registration ID if manual lookup is needed.

---

## 7. Administrator Guide: Accessing the Admin Login

1. Click **Admin Portal** in the top-right header of the public pages, or visit `/admin/login`.
2. Enter your administrator **Username** and **Password**.
3. Click **Sign In to Dashboard**.
4. Unauthenticated attempts to open any `/admin/*` page automatically redirect back to `/admin/login`. Always click **Logout** in the sidebar when leaving a shared check-in computer.

---

## 8. Administrator Guide: Dashboard Overview

After signing in, `/admin/dashboard` displays:

- **Scope Selector Bar:** Switch between **All Events Combined** or any specific event to scope the KPI cards and Recent Activity feed.
- **Statistics Cards:** Total Registered Participants, Checked-In Participants, Not Checked-In Participants, and Attendance Percentage.
- **Events Overview Table:** Summary of every event's date, venue, status badge (`Open`, `Closed`, `Draft`, `Full`), registration count, attendance percentage, and quick links (**Details**, **Participants**, **Scanner**, **CSV**).
- **Recent Activity & Attendance Overview:** Live feed of recent registrations and check-ins paired with a completion progress bar and email delivery count.

---

## 9. Creating a New Event

1. Click **Events** in the left sidebar (or **+ New Event** in the top bar) and click **+ Create New Event** (`/admin/events/new`).
2. Complete the event form:
   - **Event Name** *(required, 3–150 characters)*
   - **Description** *(optional, up to 1,500 characters)*
   - **Event Date** *(required, YYYY-MM-DD)*
   - **Venue** *(required, 2–200 characters)*
   - **Start Time** and **End Time** *(required; End Time must be later than Start Time)*
   - **Registration Status:** `Open`, `Closed`, or `Draft`
   - **Registration Capacity** *(optional positive integer; leave blank for unlimited)*
3. Click **Create Event**. Evesy generates a clean URL slug (e.g., `/events/bsit-web-cloud-workshop/register`) and opens the Event Overview page.

---

## 10. Editing Event Information

1. Open **Events** (`/admin/events`) and click **Edit** next to an event (or **Edit Event** on `/admin/events/<id>`).
2. Update any field (title, schedule, venue, status, or capacity) and click **Save Event Changes**.
3. **Capacity Safeguard:** Evesy prevents lowering an event's capacity below its current number of registered participants.

---

## 11. Publishing, Closing, and Managing Event Status

Evesy supports three event statuses:

- **Open:** Visible on the public `/` portal and accepting registrations (unless the event date has passed or capacity is full).
- **Closed:** Public URL displays a *"Registration Closed"* message and blocks new submissions; hidden from the public open-events directory.
- **Draft:** Unpublished work-in-progress; hidden from `/` and returns HTTP 404 on the public registration URL.

You can switch status anytime using the **Open** / **Close** buttons on `/admin/events`, on `/admin/events/<id>`, or inside the **Edit Event** form.

---

## 12. Viewing Event Details and Event Participants

1. Click any event name in **Events** (`/admin/events`) or **Dashboard** to open `/admin/events/<id>`.
2. On the Event Overview page, you can:
   - Copy the **Public Registration Link** with **Copy Link** or preview it with **Open Page**.
   - Review event-specific registration, check-in, and attendance percentage KPIs.
   - Jump directly to **View Event Participants**, **View Attendance Records**, **Scan QR for This Event**, or export event-specific CSV reports.

---

## 13. Searching, Filtering, and Managing Participants

1. Open **Participants** (`/admin/participants`).
2. Use the filter toolbar to narrow records by:
   - **Event** (`All Events` or a specific event)
   - **Search text** (Registration ID, Full Name, Email, Organization, Contact Number, or Event Name)
   - **Attendance Status** (`All Statuses`, `Checked In`, `Not Checked In`)
   - **Sort Order** (`Newest Registered`, `Oldest Registered`, `Name A–Z`, `Name Z–A`, `Latest Check-In`)
3. Click **Apply** (or **Reset** to clear filters). Table results paginate at 10 participants per page.
4. Click **Details / QR** on any row to open a modal showing the participant's full profile, email delivery status, and QR code, or click **Download QR** to save their ticket PNG.

---

## 14. Scanning QR Codes During an Event

1. Open **QR Scanner** (`/admin/scanner`) or click **Scan** on a specific event.
2. **Select the Active Check-In Event** in the top dropdown. Live counters (`Event Registered`, `Checked In`, `Attendance Rate`) update to reflect that event.
3. Choose a camera from **Select Camera** (click **Refresh Cameras** if you connected a USB webcam after opening the page).
4. Click **Start Scanning** and grant browser camera permissions when prompted.
5. Hold the attendee's QR ticket steady inside the camera preview frame. Evesy automatically decodes the token, verifies it on the server against the selected event, and logs the check-in timestamp.
6. Click **Stop Scanning** when finished.

---

## 15. Manual Participant Check-In

If an attendee's screen is dim, cracked, or no webcam is available:

1. Ensure the correct event is selected under **Active Check-In Event**.
2. In **Manual Registration ID Lookup**, type the attendee's Registration ID (e.g., `EVS-2026-D1003C`—case-insensitive).
3. Click **Check In Manually**. Evesy validates that the ID belongs to the selected event and updates attendance immediately.

---

## 16. Handling Invalid, Duplicate, or Wrong-Event QR Codes

The **Verification Result** card displays color-coded feedback for every scan or manual lookup:

| Scenario | Visual Result | System Behavior & Staff Action |
| :--- | :--- | :--- |
| **Valid Ticket** | Green (`Check-In Successful`) | Marks participant `Checked In`, records timestamp, updates live counters, and adds entry to Session Scan History. |
| **Duplicate Scan** | Amber (`Already Checked In`) | Blocks duplicate check-in and displays the original check-in timestamp. Verify whether the person already entered. |
| **Wrong Event** | Red (`Wrong Event Ticket`) | Rejects tickets belonging to a different event without altering attendance. Ask the attendee to verify their event or switch the scanner dropdown if you are at the wrong desk. |
| **Unrecognized Ticket** | Red (`Verification Failed`) | Displays *"Invalid QR Code – Participant Not Found."* or *"Registration ID Not Found."* Double-check the ID or ask the attendee to register if spots remain. |

---

## 17. Viewing Attendance Records

1. Open **Attendance Records** (`/admin/attendance`).
2. Use the status pills (**All Participants**, **Checked In**, **Not Checked In**), the **Event** dropdown, and the search input to inspect attendance logs.
3. The table shows Event Name, Participant Name, Registration ID, Organization, Attendance Status badge, and Check-in Time.

---

## 18. Exporting Participant and Attendance Data

Evesy provides clean, event-isolated CSV exports (with UTF-8 BOM encoding for Microsoft Excel and formula-injection protection):

- **From Event Overview (`/admin/events/<id>`):** Click **Export Event Registrations CSV** or **Export Event Attendance CSV**.
- **From Attendance Records (`/admin/attendance`) or Participants (`/admin/participants`):** Select an event and filters first, then click **Export Registrations CSV** or **Export Attendance CSV**.
- **From Sidebar (`Export Reports`):** Exports all events combined unless an `event_id` filter is active.

Exported files are named automatically using the event slug (e.g., `evesy_evesy-tech-innovation-summit-2026_attendance_report.csv`).

---

## 19. Troubleshooting and Frequently Asked Questions

- **Q: A participant says they didn't receive their confirmation email (`Failed (...)` alert). Are they still registered?**  
  **A:** Yes. Registrations and QR tickets are saved in the database even if email delivery fails. Participants can click **Download QR Code** directly on the confirmation page, or an organizer can download their QR code from **Participants**.
- **Q: Why does Resend show `Failed (Resend ValidationError)`?**  
  **A:** In production, `EMAIL_FROM` must use a verified domain in Resend. Resend's default `onboarding@resend.dev` test address only delivers to your own Resend account email.
- **Q: Why does the scanner say *"Unable to enumerate cameras"*?**  
  **A:** Allow camera permissions in your browser address bar, ensure no other app (Zoom, Teams, Windows Camera) is using the webcam, and access Evesy over `https://` or `http://127.0.0.1` / `http://localhost`.
- **Q: Can one person register for two different events using the same email?**  
  **A:** Yes. Duplicate email checks are enforced per event, so attendees can register once for each separate event.

---

## 20. Security and Privacy Reminders

- Never share administrator login credentials or leave an authenticated `/admin/*` session open on an unattended check-in station.
- QR codes encode only a random verification token—no email addresses or phone numbers are embedded inside the QR image.
- Exported CSV reports contain participant PII (names, emails, phone numbers); handle downloaded spreadsheets according to your institution's data-privacy policy.
- Never commit `.env` files, database backups, or API keys to public repositories.

---

## 21. Support and Maintenance Notes

- **Health Check:** Visit `/health` to verify application and database connectivity (`{"status": "ok", "database": "ok", "backend": "sqlite"|"postgresql"}`).
- **Admin Password Rotation:** Run `python app.py --create-admin` in the project directory (pointing to the target database via `.env`) to create or update an admin password securely.
- **Source Repository:** https://github.com/YzP0616/Evesy
