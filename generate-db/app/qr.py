"""QR code for the buyer-facing passport URL, rendered as standalone SVG."""
from __future__ import annotations

import qrcode
import qrcode.image.svg


def passport_url(base_url: str, product_code: str) -> str:
    base = (base_url or "").rstrip("/")
    return f"{base}/passport/{product_code}"


def passport_qr_svg(url: str) -> str:
    """Standalone SVG string that renders a scannable QR for the URL."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       image_factory=qrcode.image.svg.SvgPathImage, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image().to_string()
