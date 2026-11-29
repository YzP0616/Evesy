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


def generate_qr_code(qr_token, registration_id, output_dir=None):
    """
    Generate a PNG QR code encoding ONLY the participant's secure verification token.
    Personal information is intentionally omitted from the QR payload.

    Returns the path relative to the Flask 'static' folder (e.g. 'qr_codes/EVS-2026-XXXXXX.png').
    """
    target_dir = output_dir or Config.QR_CODES_DIR
    os.makedirs(target_dir, exist_ok=True)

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

    filename = f"{registration_id}.png"
    file_path = os.path.join(target_dir, filename)
    img.save(file_path, format="PNG")

    return f"qr_codes/{filename}"
