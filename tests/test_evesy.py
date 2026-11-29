import os
import re
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

import database
import email_service
from app import create_app


class EvesyTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "event_registration.db")
        self.qr_dir = os.path.join(self.temp_dir, "qr_codes")
        os.makedirs(self.qr_dir, exist_ok=True)

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test_secret_key_for_evesy_suite",
                "DATABASE_PATH": self.db_path,
                "QR_CODES_DIR": self.qr_dir,
            }
        )
        # Override static folder QR lookup cleanly by placing qr_dir inside a temp static root
        self.static_dir = os.path.join(self.temp_dir, "static")
        self.static_qr_dir = os.path.join(self.static_dir, "qr_codes")
        os.makedirs(self.static_qr_dir, exist_ok=True)
        self.app.static_folder = self.static_dir
        self.app.config["QR_CODES_DIR"] = self.static_qr_dir

        database.create_or_update_admin("admin", "StrongTestPass123", db_path=self.db_path)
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

    def _register_participant(self, name, email, org="BSIT Dept", phone="+63 917 555 0101"):
        csrf = self._get_csrf("/")
        return self.client.post(
            "/register",
            data={
                "csrf_token": csrf,
                "full_name": name,
                "email": email,
                "organization": org,
                "contact_number": phone,
            },
            follow_redirects=False,
        )

    def test_01_02_03_registration_qr_and_duplicate_email_prevention(self):
        # TEST 1 & 2: Register first participant and check SQLite + PNG QR file
        resp1 = self._register_participant("Alice Santos", "Alice@Example.edu")
        self.assertEqual(resp1.status_code, 302)
        self.assertIn("/success/EVS-", resp1.headers["Location"])

        reg_id_1 = resp1.headers["Location"].split("/success/")[-1]
        p1 = database.get_participant_by_registration_id(reg_id_1, db_path=self.db_path)
        self.assertIsNotNone(p1)
        self.assertEqual(p1["full_name"], "Alice Santos")
        self.assertEqual(p1["email"], "alice@example.edu")
        self.assertEqual(p1["attendance_status"], "Not Checked In")
        self.assertIsNone(p1["check_in_time"])
        self.assertGreaterEqual(len(p1["qr_token"]), 32)

        qr_path_1 = os.path.join(self.static_dir, p1["qr_code_path"])
        self.assertTrue(os.path.isfile(qr_path_1))
        with Image.open(qr_path_1) as img:
            self.assertEqual(img.format, "PNG")

        # Download QR endpoint works
        dl_resp = self.client.get(f"/download-qr/{reg_id_1}")
        self.assertEqual(dl_resp.status_code, 200)
        self.assertEqual(dl_resp.mimetype, "image/png")
        dl_resp.close()

        # Public success page does not expose email, contact_number, or raw qr_token
        succ_resp = self.client.get(f"/success/{reg_id_1}")
        self.assertEqual(succ_resp.status_code, 200)
        succ_html = succ_resp.get_data(as_text=True)
        self.assertIn("Alice Santos", succ_html)
        self.assertIn(reg_id_1, succ_html)
        self.assertNotIn("alice@example.edu", succ_html)
        self.assertNotIn(p1["qr_token"], succ_html)

        # TEST 3: Register second participant -> unique ID, unique token, unique QR image
        resp2 = self._register_participant("Bob Reyes", "bob@example.edu", phone="09171234567")
        self.assertEqual(resp2.status_code, 302)
        reg_id_2 = resp2.headers["Location"].split("/success/")[-1]
        p2 = database.get_participant_by_registration_id(reg_id_2, db_path=self.db_path)

        self.assertNotEqual(p1["registration_id"], p2["registration_id"])
        self.assertNotEqual(p1["qr_token"], p2["qr_token"])
        self.assertNotEqual(p1["qr_code_path"], p2["qr_code_path"])
        self.assertTrue(os.path.isfile(os.path.join(self.static_dir, p2["qr_code_path"])))

        # Duplicate email rejected (case-insensitive)
        dup_resp = self._register_participant("Alice Clone", "ALICE@EXAMPLE.EDU")
        self.assertEqual(dup_resp.status_code, 409 if dup_resp.status_code == 409 else 400)
        self.assertIn("already registered", dup_resp.get_data(as_text=True))

    def test_04_email_service_handles_smtp_and_unconfigured(self):
        resp = self._register_participant("Clara Lim", "clara@example.edu")
        reg_id = resp.headers["Location"].split("/success/")[-1]
        p = database.get_participant_by_registration_id(reg_id, db_path=self.db_path)
        qr_file = os.path.join(self.static_dir, p["qr_code_path"])

        # Unconfigured placeholder SMTP must not claim Sent
        with patch.object(email_service.Config, "MAIL_USERNAME", "your_email@gmail.com"), \
             patch.object(email_service.Config, "MAIL_PASSWORD", "your_gmail_app_password"):
            ok, status = email_service.send_confirmation_email(p, qr_file)
            self.assertFalse(ok)
            self.assertIn("Failed", status)

        # Mocked successful SMTP send
        mock_smtp_instance = MagicMock()
        mock_smtp_cls = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_instance

        with patch.object(email_service.Config, "MAIL_USERNAME", "evesy.test@gmail.com"), \
             patch.object(email_service.Config, "MAIL_PASSWORD", "abcd1234efgh5678"), \
             patch("email_service.smtplib.SMTP", mock_smtp_cls):
            ok, status = email_service.send_confirmation_email(p, qr_file)
            self.assertTrue(ok)
            self.assertEqual(status, "Sent")
            mock_smtp_instance.starttls.assert_called_once()
            mock_smtp_instance.login.assert_called_once_with("evesy.test@gmail.com", "abcd1234efgh5678")
            mock_smtp_instance.send_message.assert_called_once()
            sent_msg = mock_smtp_instance.send_message.call_args[0][0]
            self.assertEqual(
                sent_msg["Subject"],
                "Your Evesy Registration is Confirmed – Your QR Code Ticket",
            )
            self.assertEqual(sent_msg["To"], "clara@example.edu")

    def test_05_06_07_08_09_checkin_scanner_stats_and_export(self):
        # Register two participants
        r1 = self._register_participant("David Cruz", "david@example.edu", org="CCS")
        r2 = self._register_participant("Elena Gomez", "elena@example.edu", org="COE")
        reg1 = r1.headers["Location"].split("/success/")[-1]
        reg2 = r2.headers["Location"].split("/success/")[-1]
        p1 = database.get_participant_by_registration_id(reg1, db_path=self.db_path)

        # Login admin
        login_resp = self._login_admin()
        self.assertEqual(login_resp.status_code, 302)
        csrf = self._get_csrf("/admin/scanner")

        # TEST 5: Valid QR code check-in
        scan1 = self.client.post(
            "/api/verify-qr",
            json={"qr_token": p1["qr_token"]},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(scan1.status_code, 200)
        d1 = scan1.get_json()
        self.assertEqual(d1["status"], "checked_in")
        self.assertEqual(d1["participant"]["registration_id"], reg1)
        self.assertEqual(d1["participant"]["attendance_status"], "Checked In")
        first_checkin_time = d1["participant"]["check_in_time"]
        self.assertIsNotNone(first_checkin_time)

        # TEST 6: Duplicate QR scan prevented
        scan_dup = self.client.post(
            "/api/verify-qr",
            json={"qr_token": p1["qr_token"]},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(scan_dup.status_code, 200)
        d_dup = scan_dup.get_json()
        self.assertEqual(d_dup["status"], "already_checked_in")
        self.assertIn("Already Checked In", d_dup["message"])
        self.assertEqual(d_dup["participant"]["check_in_time"], first_checkin_time)

        # TEST 7: Invalid QR code rejected
        scan_invalid = self.client.post(
            "/api/verify-qr",
            json={"qr_token": "forged_invalid_token_12345"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(scan_invalid.status_code, 404)
        self.assertIn("Invalid QR Code", scan_invalid.get_json()["message"])

        # TEST 8: Dashboard statistics reflect 1 of 2 checked in (50.0%)
        dash = self.client.get("/admin/dashboard")
        self.assertEqual(dash.status_code, 200)
        dash_html = dash.get_data(as_text=True)
        self.assertIn("Evesy Admin Dashboard", dash_html)
        self.assertIn("50.0%", dash_html)

        # Manual check-in works for second participant
        manual = self.client.post(
            "/api/manual-checkin",
            json={"registration_id": reg2},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.get_json()["status"], "checked_in")

        # TEST 9: Search, filtering, and CSV export
        part_search = self.client.get("/admin/participants?q=David&status=checked_in")
        self.assertEqual(part_search.status_code, 200)
        part_html = part_search.get_data(as_text=True)
        self.assertIn("David Cruz", part_html)
        self.assertNotIn("Elena Gomez", part_html)

        csv_resp = self.client.get("/admin/export")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp.content_type)
        csv_text = csv_resp.get_data(as_text=True)
        self.assertIn("David Cruz", csv_text)
        self.assertIn("Elena Gomez", csv_text)
        self.assertIn("Checked In", csv_text)

    def test_10_admin_auth_and_csrf_protection(self):
        protected_routes = [
            "/admin/dashboard",
            "/admin/participants",
            "/admin/scanner",
            "/admin/attendance",
            "/admin/export",
        ]
        for route in protected_routes:
            resp = self.client.get(route, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, f"{route} should redirect unauthenticated users")
            self.assertIn("/admin/login", resp.headers["Location"])

        api_resp = self.client.post("/api/verify-qr", json={"qr_token": "abc"})
        self.assertIn(api_resp.status_code, (401, 403))

        # Login succeeds, then CSRF missing on API fails with 403
        self._login_admin()
        no_csrf_api = self.client.post("/api/verify-qr", json={"qr_token": "abc"})
        self.assertEqual(no_csrf_api.status_code, 403)

        # Logout clears session
        self.client.get("/admin/logout")
        after_logout = self.client.get("/admin/dashboard", follow_redirects=False)
        self.assertEqual(after_logout.status_code, 302)


if __name__ == "__main__":
    unittest.main()
