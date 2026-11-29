import io
import os
import secrets
from datetime import datetime
import qrcode
from config import Config


# Characters excluding ambiguous 0/O and 1/I/L for readable registration IDs
_ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def generate_qr_token():
    """Generate a cryptographically secure, unpredictable verification token."""
    return secrets.token_urlsafe(32)


def generate_registration_id():
    """Generate a unique human-readable registration ID such as EVS-2026-A7K9M2."""
    year = datetime.now().strftime("%Y")
    suffix = "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))
    return f"EVS-{year}-{suffix}"


def generate_qr_bytes(qr_token):
    """
    Generate a PNG QR code in memory encoding ONLY the participant's secure
    verification token. Personal information is intentionally omitted.
    """
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(qr_token)
    qr.make(fit=True)

    # Render in Evesy Navy Blue (#172554) on crisp White (#FFFFFF) for strong contrast
    img = qr.make_image(fill_color="#172554", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_qr_code(qr_token, registration_id, output_dir=None, save_to_disk=True):
    """
    Generate a QR code PNG for a participant.
    In local development (`save_to_disk=True`), saves a copy under static/qr_codes/.
    In read-only serverless environments (Vercel), skips disk writes cleanly while
    still returning the logical reference path (`qr_codes/{registration_id}.png`).
    """
    filename = f"{registration_id}.png"
    rel_path = f"qr_codes/{filename}"

    if save_to_disk:
        qr_bytes = generate_qr_bytes(qr_token)
        target_dir = output_dir or Config.QR_CODES_DIR
        try:
            os.makedirs(target_dir, exist_ok=True)
            file_path = os.path.join(target_dir, filename)
            with open(file_path, "wb") as f:
                f.write(qr_bytes)
        except OSError:
            # Serverless read-only filesystem fallback: QR images are generated on demand in memory
            pass

    return rel_path
