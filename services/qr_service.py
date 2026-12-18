import os
import secrets
import qrcode
from flask import current_app
from extensions import db
from models import Location


def generate_qr_token():
    """Generate a cryptographically random, URL-safe token for a QR location."""
    return secrets.token_urlsafe(18)


def get_qr_target_url(location, base_url=None):
    """
    Build the full scannable URL for a location using configurable APP_BASE_URL.
    Never hardcodes localhost.
    """
    configured_base = (base_url or current_app.config["APP_BASE_URL"]).rstrip("/")
    return f"{configured_base}/complaints/qr/{location.qr_token}"


def generate_qr_image(location, base_url=None):
    """
    Generate (or regenerate) the PNG QR code image for a Location and save it
    inside QR_FOLDER. Updates location.qr_image_path and returns (filename, target_url).
    """
    qr_folder = current_app.config["QR_FOLDER"]
    os.makedirs(qr_folder, exist_ok=True)

    if not location.qr_token:
        location.qr_token = generate_qr_token()

    target_url = get_qr_target_url(location, base_url=base_url)

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(target_url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#1a365d", back_color="white")
    filename = f"qr_loc_{location.id}_{location.qr_token[:8]}.png"
    save_path = os.path.join(qr_folder, filename)

    # Remove previous PNG if token changed
    if location.qr_image_path and location.qr_image_path != filename:
        old_path = os.path.join(qr_folder, location.qr_image_path)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    img.save(save_path)
    location.qr_image_path = filename
    return filename, target_url


def ensure_all_location_qrs():
    """Generate missing QR PNGs for any locations that do not yet have an image file."""
    qr_folder = current_app.config["QR_FOLDER"]
    locations = Location.query.all()
    updated = False
    for loc in locations:
        needs_gen = not loc.qr_image_path or not os.path.exists(
            os.path.join(qr_folder, loc.qr_image_path)
        )
        if needs_gen:
            generate_qr_image(loc)
            updated = True
    if updated:
        db.session.commit()


def regenerate_all_qr_codes(base_url=None):
    """Regenerate PNG QR codes for all locations (e.g., when APP_BASE_URL changes)."""
    locations = Location.query.all()
    for loc in locations:
        generate_qr_image(loc, base_url=base_url)
    db.session.commit()
    return len(locations)
