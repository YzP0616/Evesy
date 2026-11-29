import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from PIL import Image

import database
import email_service
from app import create_app


class EvesyMultiEventTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "event_registration.db")
        self.static_dir = os.path.join(self.temp_dir, "static")
        self.static_qr_dir = os.path.join(self.static_dir, "qr_codes")
        os.makedirs(self.static_qr_dir, exist_ok=True)

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test_secret_key_for_evesy_suite",
                "DATABASE_PATH": self.db_path,
                "QR_CODES_DIR": self.static_qr_dir,
                "IS_PRODUCTION": False,
            }
        )
        self.app.static_folder = self.static_dir

        database.create_or_update_admin(
            "admin", "StrongTestPass123", db_path=self.db_path
        )
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _get_csrf(self, path="/"):
        resp = self.client.get(path)
        html = resp.get_data(as_text=True)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        if not match:
            match = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
        self.assertIsNotNone(match, f"CSRF token not found on {path}")
        return match.group(1)

    def _login_admin(self):
        csrf = self._get_csrf("/admin/login")
        return self.client.post(
            "/admin/login",
            data={
                "csrf_token": csrf,
                "username": "admin",
                "password": "StrongTestPass123",
            },
            follow_redirects=False,
        )

    def _create_event_via_db(
        self,
        name="Tech Summit 2026",
        event_date="2026-12-15",
        start_time="09:00",
        end_time="17:00",
        venue="Main Hall",
        status="open",
        capacity=None,
    ):
        return database.create_event(
            name=name,
            description=f"Description for {name}",
            event_date=event_date,
            start_time=start_time,
            end_time=end_time,
            venue=venue,
            status=status,
            capacity=capacity,
            db_path=self.db_path,
        )

    def _register_participant(
        self, slug, name, email, org="BSIT Dept", phone="+63 917 555 0101"
    ):
        csrf = self._get_csrf(f"/events/{slug}/register")
        return self.client.post(
            f"/events/{slug}/register",
            data={
                "csrf_token": csrf,
                "full_name": name,
                "email": email,
                "organization": org,
                "contact_number": phone,
            },
            follow_redirects=False,
        )

    def test_01_admin_create_edit_and_status_toggle_events(self):
        self._login_admin()
        csrf = self._get_csrf("/admin/events/new")

        # Create Event A via UI route
        resp_create = self.client.post(
            "/admin/events/new",
            data={
                "csrf_token": csrf,
                "name": "AI Innovation Forum",
                "description": "Hands-on AI summit.",
                "event_date": "2026-12-20",
                "start_time": "08:30",
                "end_time": "16:30",
                "venue": "Auditorium A",
                "status": "open",
                "capacity": "100",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp_create.status_code, 302)
        self.assertIn("/admin/events/", resp_create.headers["Location"])
        event_id = int(resp_create.headers["Location"].rstrip("/").split("/")[-1])

        ev = database.get_event_by_id(event_id, db_path=self.db_path)
        self.assertEqual(ev["name"], "AI Innovation Forum")
        self.assertEqual(ev["capacity"], 100)
        self.assertEqual(ev["status"], "open")

        # Edit Event A
        csrf_edit = self._get_csrf(f"/admin/events/{event_id}/edit")
        resp_edit = self.client.post(
            f"/admin/events/{event_id}/edit",
            data={
                "csrf_token": csrf_edit,
                "name": "AI Innovation Forum Updated",
                "description": "Updated description",
                "event_date": "2026-12-21",
                "start_time": "09:00",
                "end_time": "17:00",
                "venue": "Auditorium B",
                "status": "open",
                "capacity": "50",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp_edit.status_code, 302)
        ev_updated = database.get_event_by_id(event_id, db_path=self.db_path)
        self.assertEqual(ev_updated["name"], "AI Innovation Forum Updated")
        self.assertEqual(ev_updated["venue"], "Auditorium B")
        self.assertEqual(ev_updated["capacity"], 50)

        # Close registration via status endpoint
        resp_close = self.client.post(
            f"/admin/events/{event_id}/status",
            data={"csrf_token": csrf_edit, "status": "closed"},
            follow_redirects=False,
        )
        self.assertEqual(resp_close.status_code, 302)
        ev_closed = database.get_event_by_id(event_id, db_path=self.db_path)
        self.assertEqual(ev_closed["status"], "closed")

        # Events list renders cleanly
        list_resp = self.client.get("/admin/events")
        self.assertEqual(list_resp.status_code, 200)
        self.assertIn("AI Innovation Forum Updated", list_resp.get_data(as_text=True))

    def test_02_multi_event_registration_capacity_closed_draft_and_past(self):
        ev_open = self._create_event_via_db(name="Cybersecurity Camp", capacity=1)
        ev_second = self._create_event_via_db(name="Cloud Workshop")
        ev_closed = self._create_event_via_db(name="Closed Summit", status="closed")
        ev_draft = self._create_event_via_db(name="Secret Draft", status="draft")
        ev_past = self._create_event_via_db(name="Past Seminar", event_date="2020-01-10")

        # Public directory lists only open events
        dir_resp = self.client.get("/")
        self.assertEqual(dir_resp.status_code, 200)
        dir_html = dir_resp.get_data(as_text=True)
        self.assertIn("Cybersecurity Camp", dir_html)
        self.assertIn("Cloud Workshop", dir_html)
        self.assertNotIn("Secret Draft", dir_html)
        self.assertNotIn("Closed Summit", dir_html)

        # Draft event cannot be accessed publicly
        self.assertEqual(self.client.get(f"/events/{ev_draft['slug']}/register").status_code, 404)

        # Closed event rejects registration
        closed_csrf = self._get_csrf(f"/events/{ev_closed['slug']}/register")
        closed_post = self.client.post(
            f"/events/{ev_closed['slug']}/register",
            data={
                "csrf_token": closed_csrf,
                "full_name": "Test User",
                "email": "test@example.edu",
                "organization": "BSIT",
                "contact_number": "09171234567",
            },
        )
        self.assertEqual(closed_post.status_code, 400)

        # Past event rejects registration
        past_csrf = self._get_csrf(f"/events/{ev_past['slug']}/register")
        past_post = self.client.post(
            f"/events/{ev_past['slug']}/register",
            data={
                "csrf_token": past_csrf,
                "full_name": "Test User",
                "email": "test2@example.edu",
                "organization": "BSIT",
                "contact_number": "09171234567",
            },
        )
        self.assertEqual(past_post.status_code, 400)

        # Register Alice in Event 1 (capacity=1)
        r1 = self._register_participant(ev_open["slug"], "Alice Santos", "Alice@Example.edu")
        self.assertEqual(r1.status_code, 302)
        reg_id_1 = r1.headers["Location"].split("/success/")[-1]
        p1 = database.get_participant_by_registration_id(reg_id_1, db_path=self.db_path)
        self.assertEqual(p1["event_id"], ev_open["id"])
        self.assertEqual(p1["event_name"], "Cybersecurity Camp")

        # Duplicate email in Event 1 rejected
        csrf_dup = self._get_csrf(f"/events/{ev_open['slug']}/register")
        # Since capacity=1 is already full after Alice, form shows full on GET; test direct DB duplicate check too
        self.assertTrue(
            database.email_exists_for_event(ev_open["id"], "ALICE@EXAMPLE.EDU", db_path=self.db_path)
        )

        # Second registration for full Event 1 (capacity=1) is rejected
        r_full = self.client.post(
            f"/events/{ev_open['slug']}/register",
            data={
                "csrf_token": csrf_dup,
                "full_name": "Bob Reyes",
                "email": "bob@example.edu",
                "organization": "BSIT",
                "contact_number": "09171234567",
            },
        )
        self.assertEqual(r_full.status_code, 400)

        # SAME email (Alice@Example.edu) CAN register for a DIFFERENT event (Event 2)
        r2 = self._register_participant(ev_second["slug"], "Alice Santos", "alice@example.edu")
        self.assertEqual(r2.status_code, 302)
        reg_id_2 = r2.headers["Location"].split("/success/")[-1]
        p2 = database.get_participant_by_registration_id(reg_id_2, db_path=self.db_path)
        self.assertEqual(p2["event_id"], ev_second["id"])
        self.assertNotEqual(p1["qr_token"], p2["qr_token"])
        self.assertNotEqual(p1["registration_id"], p2["registration_id"])

        # Duplicate email within Event 2 is blocked
        r2_dup = self._register_participant(ev_second["slug"], "Alice Clone", "ALICE@EXAMPLE.EDU")
        self.assertIn(r2_dup.status_code, (400, 409))
        self.assertIn("already registered", r2_dup.get_data(as_text=True))

        # In-memory QR image & download endpoints work even if disk PNG is absent
        qr_file = os.path.join(self.static_dir, p1["qr_code_path"])
        if os.path.isfile(qr_file):
            os.remove(qr_file)
        qr_img = self.client.get(f"/qr-image/{reg_id_1}")
        self.assertEqual(qr_img.status_code, 200)
        self.assertEqual(qr_img.mimetype, "image/png")
        qr_img.close()

        dl = self.client.get(f"/download-qr/{reg_id_1}")
        self.assertEqual(dl.status_code, 200)
        dl.close()

    def test_03_event_scoped_email_content_smtp_and_resend(self):
        ev_a = self._create_event_via_db(
            name="Robotics Expo 2026",
            event_date="2026-12-22",
            start_time="10:00",
            end_time="15:00",
            venue="Engineering Atrium",
        )
        r1 = self._register_participant(ev_a["slug"], "Clara Lim", "clara@example.edu")
        reg_id = r1.headers["Location"].split("/success/")[-1]
        p = database.get_participant_by_registration_id(reg_id, db_path=self.db_path)
        qr_file = os.path.join(self.static_dir, p["qr_code_path"])
        with open(qr_file, "rb") as f:
            qr_bytes = f.read()

        # Mocked Resend includes dynamic event name, venue, date, time
        with patch.object(email_service.Config, "EMAIL_PROVIDER", "resend"), \
             patch.object(email_service.Config, "RESEND_API_KEY", "re_live_mock_key_123"), \
             patch.object(email_service.Config, "EMAIL_FROM", "Evesy <tickets@evesy.app>"), \
             patch("email_service.resend.Emails.send", return_value={"id": "email_789"}) as mock_resend:
            ok, status = email_service.send_confirmation_email(p, event=ev_a, qr_bytes=qr_bytes)
            self.assertTrue(ok)
            self.assertEqual(status, "Sent")
            params = mock_resend.call_args[0][0]
            self.assertIn("Robotics Expo 2026", params["subject"])
            self.assertIn("Robotics Expo 2026", params["html"])
            self.assertIn("Engineering Atrium", params["html"])
            self.assertIn("December 22, 2026", params["html"])
            self.assertIn("10:00 AM - 3:00 PM", params["html"])

        # Mocked Gmail SMTP also includes dynamic event metadata
        mock_smtp_instance = MagicMock()
        mock_smtp_cls = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_instance

        with patch.object(email_service.Config, "EMAIL_PROVIDER", "smtp"), \
             patch.object(email_service.Config, "MAIL_USERNAME", "evesy.test@gmail.com"), \
             patch.object(email_service.Config, "MAIL_PASSWORD", "abcd1234efgh5678"), \
             patch("email_service.smtplib.SMTP", mock_smtp_cls):
            ok, status = email_service.send_confirmation_email(p, event=ev_a, qr_bytes=qr_bytes)
            self.assertTrue(ok)
            sent_msg = mock_smtp_instance.send_message.call_args[0][0]
            self.assertIn("Robotics Expo 2026", sent_msg["Subject"])

        # Duplicate send guard when email_status is already Sent
        p_sent = dict(p)
        p_sent["email_status"] = "Sent"
        with patch("email_service.resend.Emails.send") as mock_resend_dup:
            ok, status = email_service.send_confirmation_email(p_sent, event=ev_a, qr_bytes=qr_bytes)
            self.assertTrue(ok)
            mock_resend_dup.assert_not_called()

    def test_04_event_scoped_qr_scanning_wrong_event_rejection_and_exports(self):
        ev_a = self._create_event_via_db(name="Event Alpha", venue="Room 101")
        ev_b = self._create_event_via_db(name="Event Beta", venue="Room 202")

        r_a = self._register_participant(ev_a["slug"], "David Cruz", "david@example.edu", org="CCS")
        r_b = self._register_participant(ev_b["slug"], "Elena Gomez", "elena@example.edu", org="=CMD()")
        reg_a = r_a.headers["Location"].split("/success/")[-1]
        reg_b = r_b.headers["Location"].split("/success/")[-1]

        p_a = database.get_participant_by_registration_id(reg_a, db_path=self.db_path)
        p_b = database.get_participant_by_registration_id(reg_b, db_path=self.db_path)

        self._login_admin()
        csrf = self._get_csrf(f"/admin/scanner?event_id={ev_b['id']}")

        # CRITICAL: Scanning Event A's QR code while Event B is selected MUST BE REJECTED
        wrong_scan = self.client.post(
            "/api/verify-qr",
            json={"event_id": ev_b["id"], "qr_token": p_a["qr_token"]},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(wrong_scan.status_code, 403)
        self.assertEqual(wrong_scan.get_json()["status"], "wrong_event")
        self.assertIn("Event Alpha", wrong_scan.get_json()["message"])
        # Confirm David was NOT checked in
        p_a_after = database.get_participant_by_registration_id(reg_a, db_path=self.db_path)
        self.assertEqual(p_a_after["attendance_status"], "Not Checked In")

        # Manual check-in of Event A's Registration ID under Event B MUST also be rejected
        wrong_manual = self.client.post(
            "/api/manual-checkin",
            json={"event_id": ev_b["id"], "registration_id": reg_a},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(wrong_manual.status_code, 403)
        self.assertEqual(wrong_manual.get_json()["status"], "wrong_event")

        # Scanning Event A's QR code while Event A is selected succeeds
        ok_scan = self.client.post(
            "/api/verify-qr",
            json={"event_id": ev_a["id"], "qr_token": p_a["qr_token"]},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(ok_scan.status_code, 200)
        self.assertEqual(ok_scan.get_json()["status"], "checked_in")
        self.assertEqual(ok_scan.get_json()["stats"]["checked_in"], 1)
        self.assertEqual(ok_scan.get_json()["stats"]["total"], 1)

        # Duplicate QR scan for Event A is blocked
        dup_scan = self.client.post(
            "/api/verify-qr",
            json={"event_id": ev_a["id"], "qr_token": p_a["qr_token"]},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(dup_scan.status_code, 200)
        self.assertEqual(dup_scan.get_json()["status"], "already_checked_in")

        # Event-specific participants list isolates Event A and Event B
        part_a_html = self.client.get(f"/admin/participants?event_id={ev_a['id']}").get_data(as_text=True)
        self.assertIn("David Cruz", part_a_html)
        self.assertNotIn("Elena Gomez", part_a_html)

        # Event-specific CSV export does NOT mix participants from different events
        csv_a = self.client.get(f"/admin/export?event_id={ev_a['id']}&report_type=attendance")
        self.assertEqual(csv_a.status_code, 200)
        csv_a_text = csv_a.get_data(as_text=True)
        self.assertIn("Event Alpha", csv_a_text)
        self.assertIn("David Cruz", csv_a_text)
        self.assertNotIn("Elena Gomez", csv_a_text)

        csv_b = self.client.get(f"/admin/export?event_id={ev_b['id']}&report_type=registrations")
        self.assertEqual(csv_b.status_code, 200)
        csv_b_text = csv_b.get_data(as_text=True)
        self.assertIn("Event Beta", csv_b_text)
        self.assertIn("Elena Gomez", csv_b_text)
        self.assertIn("'=CMD()", csv_b_text)
        self.assertNotIn("David Cruz", csv_b_text)

    def test_05_sqlite_v1_to_multi_event_migration_preserves_data(self):
        # Create a legacy v1 SQLite DB without events table or event_id column
        legacy_db = os.path.join(self.temp_dir, "legacy_v1.db")
        conn = sqlite3.connect(legacy_db)
        conn.execute(
            """
            CREATE TABLE participants (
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
            INSERT INTO participants (
                registration_id, full_name, email, organization, contact_number,
                qr_token, qr_code_path, registration_date, attendance_status,
                check_in_time, email_status
            ) VALUES (
                'EVS-2026-LEG001', 'Legacy Attendee', 'legacy@example.edu',
                'Old Dept', '09170001111', 'legacy_token_xyz', 'qr_codes/EVS-2026-LEG001.png',
                '2026-11-29 10:00:00', 'Checked In', '2026-11-29 10:30:00', 'Sent'
            );
            """
        )
        conn.commit()
        conn.close()

        # Run init_db migration
        database.init_db(db_path=legacy_db, database_url="", seed_default_event=False)

        migrated = database.get_participant_by_registration_id(
            "EVS-2026-LEG001", db_path=legacy_db
        )
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated["full_name"], "Legacy Attendee")
        self.assertEqual(migrated["attendance_status"], "Checked In")
        self.assertEqual(migrated["event_name"], "Evesy General Event")

        # Confirm same email can now register for a newly created second event
        ev2 = database.create_event(
            name="Second Event After Migration",
            description="",
            event_date="2026-12-28",
            start_time="09:00",
            end_time="12:00",
            venue="Room 2",
            status="open",
            db_path=legacy_db,
        )
        p2 = database.create_participant(
            event_id=ev2["id"],
            registration_id="EVS-2026-NEW002",
            full_name="Legacy Attendee",
            email="legacy@example.edu",
            organization="Old Dept",
            contact_number="09170001111",
            qr_token="new_token_xyz",
            qr_code_path="qr_codes/EVS-2026-NEW002.png",
            db_path=legacy_db,
        )
        self.assertEqual(p2["event_id"], ev2["id"])

    def test_06_auth_csrf_health_and_postgresql_compatibility(self):
        # Health check
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(
            health.get_json(),
            {"status": "ok", "database": "ok", "backend": "sqlite"},
        )

        # Auth protects new event routes too
        for route in [
            "/admin/dashboard",
            "/admin/events",
            "/admin/events/new",
            "/admin/participants",
            "/admin/scanner",
            "/admin/attendance",
            "/admin/export",
        ]:
            resp = self.client.get(route, follow_redirects=False)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/admin/login", resp.headers["Location"])

        # PostgreSQL adapter compatibility check
        normalized = database._prepare_postgres_dsn(
            "postgres://user:pass@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres"
        )
        self.assertTrue(normalized.startswith("postgresql://"))
        self.assertIn("sslmode=require", normalized)

        mock_conn = MagicMock()
        mock_cursor_select = MagicMock()
        mock_cursor_select.fetchone.return_value = {
            "id": 7,
            "event_id": 2,
            "event_name": "PG Event",
            "event_slug": "pg-event",
            "registration_id": "EVS-2026-PG0001",
            "full_name": "PG User",
            "organization": "BSIT",
            "attendance_status": "Not Checked In",
            "registration_date": datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc),
            "check_in_time": None,
        }
        mock_cursor_update = MagicMock()
        mock_cursor_final = MagicMock()
        mock_cursor_final.fetchone.return_value = {
            "id": 7,
            "event_id": 2,
            "event_name": "PG Event",
            "event_slug": "pg-event",
            "registration_id": "EVS-2026-PG0001",
            "full_name": "PG User",
            "organization": "BSIT",
            "attendance_status": "Checked In",
            "registration_date": datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc),
            "check_in_time": datetime(2026, 11, 30, 10, 5, 0, tzinfo=timezone.utc),
        }
        mock_conn.execute.side_effect = [
            mock_cursor_select,
            mock_cursor_update,
            mock_cursor_final,
        ]

        with patch("database.psycopg.connect", return_value=mock_conn) as mock_pg_connect:
            status, participant = database.check_in_by_qr_token(
                "pg_token_123",
                expected_event_id=2,
                database_url="postgresql://postgres:pw@pooler.supabase.com:6543/postgres",
            )
            self.assertEqual(status, "checked_in")
            self.assertEqual(participant["attendance_status"], "Checked In")
            self.assertIsNone(mock_pg_connect.call_args[1]["prepare_threshold"])
            first_sql = mock_conn.execute.call_args_list[0][0][0]
            self.assertIn("FOR UPDATE OF p", first_sql)


if __name__ == "__main__":
    unittest.main()
