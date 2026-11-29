import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid
from config import Config


def _is_smtp_configured():
    """Verify that Gmail SMTP credentials are provided and not placeholder values."""
    username = Config.MAIL_USERNAME
    password = Config.MAIL_PASSWORD
    if not username or not password:
        return False
    placeholder_users = {"your_email@gmail.com", "example@gmail.com"}
    placeholder_passwords = {"your_gmail_app_password", "your_app_password"}
    if username.lower() in placeholder_users or password in placeholder_passwords:
        return False
    return True


def _build_confirmation_html(participant, qr_cid):
    """Build a responsive, branded HTML email body for the confirmation ticket."""
    safe_name = html.escape(participant["full_name"])
    safe_reg_id = html.escape(participant["registration_id"])
    safe_org = html.escape(participant["organization"])
    safe_event = html.escape(Config.EVENT_NAME)
    safe_date = html.escape(Config.EVENT_DATE)
    safe_time = html.escape(Config.EVENT_TIME)
    safe_venue = html.escape(Config.EVENT_VENUE)

    return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Evesy Registration Confirmed</title>
</head>
<body style="margin:0;padding:0;background-color:#F8FAFC;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#0F172A;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#F8FAFC;padding:32px 16px;">
    <tr>
      <td align="center">
        <table role="presentation" width="600" cellspacing="0" cellpadding="0" style="max-width:600px;width:100%;background-color:#FFFFFF;border-radius:14px;border:1px solid #E2E8F0;overflow:hidden;">
          <!-- Header -->
          <tr>
            <td style="background-color:#172554;padding:24px 32px;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                <tr>
                  <td>
                    <span style="display:inline-block;background-color:#2563EB;color:#FFFFFF;font-weight:800;font-size:18px;width:34px;height:34px;line-height:34px;text-align:center;border-radius:8px;vertical-align:middle;">E</span>
                    <span style="color:#FFFFFF;font-size:20px;font-weight:700;letter-spacing:-0.3px;vertical-align:middle;margin-left:10px;">Evesy</span>
                  </td>
                  <td align="right" style="color:#CBD5E1;font-size:12px;">
                    Every Event, Easily.
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Confirmation Banner -->
          <tr>
            <td style="padding:32px 32px 16px 32px;">
              <div style="display:inline-block;background-color:#DCFCE7;color:#16A34A;font-size:12px;font-weight:700;padding:5px 12px;border-radius:999px;margin-bottom:14px;">
                REGISTRATION CONFIRMED
              </div>
              <h1 style="margin:0 0 12px 0;font-size:24px;line-height:1.3;color:#172554;">
                Hello, {safe_name}!
              </h1>
              <p style="margin:0;font-size:15px;line-height:1.6;color:#475569;">
                Thank you for registering with <strong>Evesy</strong>. Your spot is officially reserved and your personal QR code ticket is ready below.
              </p>
            </td>
          </tr>

          <!-- Participant & Event Details -->
          <tr>
            <td style="padding:8px 32px 24px 32px;">
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#F8FAFC;border:1px solid #E2E8F0;border-radius:10px;padding:18px 20px;">
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;width:140px;">Registration ID</td>
                  <td style="padding:6px 0;font-size:14px;font-weight:700;color:#172554;font-family:monospace;">{safe_reg_id}</td>
                </tr>
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;">Participant</td>
                  <td style="padding:6px 0;font-size:14px;font-weight:600;color:#0F172A;">{safe_name}</td>
                </tr>
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;">Organization</td>
                  <td style="padding:6px 0;font-size:14px;color:#0F172A;">{safe_org}</td>
                </tr>
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;">Event</td>
                  <td style="padding:6px 0;font-size:14px;font-weight:600;color:#0F172A;">{safe_event}</td>
                </tr>
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;">Date &amp; Time</td>
                  <td style="padding:6px 0;font-size:14px;color:#0F172A;">{safe_date} &bull; {safe_time}</td>
                </tr>
                <tr>
                  <td style="padding:6px 0;font-size:13px;color:#64748B;">Venue</td>
                  <td style="padding:6px 0;font-size:14px;color:#0F172A;">{safe_venue}</td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- QR Ticket -->
          <tr>
            <td align="center" style="padding:0 32px 24px 32px;">
              <div style="border:1px dashed #CBD5E1;border-radius:12px;padding:24px;background-color:#FFFFFF;">
                <p style="margin:0 0 12px 0;font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:0.6px;color:#2563EB;">
                  Your Event Check-In QR Ticket
                </p>
                <img src="cid:{qr_cid}" alt="QR Code Ticket for {safe_reg_id}" width="210" height="210" style="display:block;margin:0 auto 12px auto;border:1px solid #E2E8F0;border-radius:8px;padding:8px;background:#FFFFFF;">
                <p style="margin:0;font-size:13px;color:#64748B;">
                  ID: <strong style="color:#172554;">{safe_reg_id}</strong>
                </p>
              </div>
            </td>
          </tr>

          <!-- Instructions -->
          <tr>
            <td style="padding:0 32px 28px 32px;">
              <h2 style="margin:0 0 8px 0;font-size:15px;color:#172554;">Check-In Instructions</h2>
              <ul style="margin:0;padding-left:18px;font-size:14px;line-height:1.65;color:#475569;">
                <li>Save this email or download the attached QR code image before arriving at the venue.</li>
                <li>Present your QR code to the event organizer at the Evesy check-in desk.</li>
                <li>If your screen cannot be scanned, share your Registration ID (<strong>{safe_reg_id}</strong>) for manual verification.</li>
              </ul>
              <p style="margin:18px 0 0 0;font-size:14px;color:#475569;">
                We look forward to seeing you! Thank you for using <strong>Evesy</strong>.
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="background-color:#F8FAFC;border-top:1px solid #E2E8F0;padding:18px 32px;text-align:center;font-size:12px;color:#64748B;">
              Evesy &mdash; Every Event, Easily.<br>
              This is an automated confirmation email. Please keep your QR ticket secure.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""


def send_confirmation_email(participant, qr_file_path):
    """
    Send an automated confirmation email with the participant's QR ticket.

    Returns (success: bool, status_text: str).
    Never raises uncaught exceptions so registration remains resilient.
    """
    if not _is_smtp_configured():
        return False, "Failed (SMTP not configured)"

    if not os.path.isfile(qr_file_path):
        return False, "Failed (QR file missing)"

    msg = EmailMessage()
    msg["Subject"] = "Your Evesy Registration is Confirmed – Your QR Code Ticket"
    msg["From"] = f"Evesy Events <{Config.MAIL_USERNAME}>"
    msg["To"] = participant["email"]

    plain_text = (
        f"Hello {participant['full_name']},\n\n"
        f"Your registration for {Config.EVENT_NAME} is confirmed!\n\n"
        f"Registration ID: {participant['registration_id']}\n"
        f"Organization: {participant['organization']}\n"
        f"Date & Time: {Config.EVENT_DATE} | {Config.EVENT_TIME}\n"
        f"Venue: {Config.EVENT_VENUE}\n\n"
        "Please present the attached QR code ticket at the event check-in counter.\n"
        "Thank you for registering with Evesy — Every Event, Easily.\n"
    )
    msg.set_content(plain_text)

    qr_cid = make_msgid(domain="evesy.local")[1:-1]
    html_body = _build_confirmation_html(participant, qr_cid)
    msg.add_alternative(html_body, subtype="html")

    with open(qr_file_path, "rb") as f:
        qr_bytes = f.read()

    # Embed QR image inline for HTML email clients
    msg.get_payload()[1].add_related(
        qr_bytes,
        maintype="image",
        subtype="png",
        cid=f"<{qr_cid}>",
        filename=f"{participant['registration_id']}_ticket.png",
    )

    # Also attach the PNG so participants can easily save/download it
    msg.add_attachment(
        qr_bytes,
        maintype="image",
        subtype="png",
        filename=f"{participant['registration_id']}_ticket.png",
    )

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
            server.send_message(msg)
        return True, "Sent"
    except smtplib.SMTPAuthenticationError:
        return False, "Failed (SMTP Authentication Error)"
    except smtplib.SMTPException as exc:
        return False, f"Failed ({type(exc).__name__})"
    except OSError as exc:
        return False, f"Failed ({type(exc).__name__})"
