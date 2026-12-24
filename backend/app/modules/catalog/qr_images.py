from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from uuid import UUID

import resvg_py
import segno
import zxingcpp
from PIL import Image


QR_IMAGE_STANDARD = "v8-h"
MIN_QR_VERSION = 8
QR_ERROR_LEVEL = "H"
QR_QUIET_ZONE = 4


def qr_filename(name: str, qr_id: UUID) -> str:
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in name)
    return f"qr-{safe}-{qr_id.hex}"


class QrDecodeError(ValueError):
    def __init__(self, file_format: str):
        super().__init__(file_format)
        self.file_format = file_format


def qr_symbol(url: str) -> segno.QRCode:
    try:
        return segno.make_qr(url, version=MIN_QR_VERSION, error=QR_ERROR_LEVEL, encoding="utf-8")
    except segno.DataOverflowError:
        return segno.make_qr(url, error=QR_ERROR_LEVEL, encoding="utf-8")


def encode_qr(url: str) -> dict[str, bytes]:
    qr = qr_symbol(url)
    images = {}
    for file_format in ("png", "svg"):
        buffer = BytesIO()
        qr.save(buffer, kind=file_format, scale=10, border=QR_QUIET_ZONE, dark="#000", light="#fff")
        images[file_format] = buffer.getvalue()
    return images


@lru_cache(maxsize=512)
def encode_qr_thumbnail(url: str) -> bytes:
    buffer = BytesIO()
    qr_symbol(url).save(buffer, kind="png", scale=4, border=QR_QUIET_ZONE, dark="#000", light="#fff")
    return buffer.getvalue()


def encode_qr_preview(url: str) -> str:
    return "data:image/png;base64," + b64encode(encode_qr_thumbnail(url)).decode("ascii")


def verify_qr(file_format: str, image: bytes, expected_url: str) -> int:
    try:
        pixels = resvg_py.svg_to_bytes(svg_string=image.decode("utf-8"), skip_system_fonts=True) if file_format == "svg" else image
        with Image.open(BytesIO(pixels)) as bitmap:
            matches = zxingcpp.read_barcodes(bitmap.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode)
    except (ValueError, OSError, RuntimeError) as error:
        raise QrDecodeError(file_format) from error
    if len(matches) != 1:
        raise QrDecodeError(file_format)
    match = matches[0]
    version = (match.extra or {}).get("Version", "")
    if (
        match.bytes != expected_url.encode("utf-8")
        or match.ec_level != QR_ERROR_LEVEL
        or not str(version).isdecimal()
        or int(version) < MIN_QR_VERSION
    ):
        raise QrDecodeError(file_format)
    return int(version)


def verify_generated_qr(url: str) -> dict[str, str | int]:
    images = encode_qr(url)
    png_version = verify_qr("png", images["png"], url)
    svg_version = verify_qr("svg", images["svg"], url)
    if png_version != svg_version:
        raise QrDecodeError("svg")
    return {
        "image_standard": QR_IMAGE_STANDARD,
        "qr_version": png_version,
        "png_sha256": sha256(images["png"]).hexdigest(),
        "svg_sha256": sha256(images["svg"]).hexdigest(),
    }
