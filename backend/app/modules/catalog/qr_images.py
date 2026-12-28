from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import re
from pathlib import Path
from typing import Literal, get_args
from uuid import UUID
import zlib

import resvg_py
import segno
import zxingcpp
from PIL import Image


QR_IMAGE_STANDARD = "v8-h"
MIN_QR_VERSION = 8
QR_ERROR_LEVEL = "H"
QR_QUIET_ZONE = 4
QrOutputSize = Literal["6.5", "7.5", "9", "10"]
QR_OUTPUT_SIZES = get_args(QrOutputSize)
DEFAULT_QR_OUTPUT_SIZE: QrOutputSize = "10"
QR_BORDER_MM = 1
MM_TO_PT = 72 / 25.4


def qr_filename(name: str, qr_id: UUID) -> str:
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in name)
    return f"qr-{safe}-{qr_id.hex}"


def qr_export_stem(brand: str, model: str, qr_name: str, po_number: str | None) -> str:
    def safe_part(value: str | None, *, required: bool) -> str:
        text = "" if value is None else str(value).strip()
        safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in text).strip(" .")
        return safe or ("_" if required else "")

    return "-".join((
        safe_part(brand, required=True),
        safe_part(model, required=True),
        safe_part(qr_name, required=True),
        safe_part(po_number, required=False),
    ))


class QrDecodeError(ValueError):
    def __init__(self, file_format: str):
        super().__init__(file_format)
        self.file_format = file_format


def qr_symbol(url: str) -> segno.QRCode:
    try:
        return segno.make_qr(url, version=MIN_QR_VERSION, error=QR_ERROR_LEVEL, encoding="utf-8")
    except segno.DataOverflowError:
        return segno.make_qr(url, error=QR_ERROR_LEVEL, encoding="utf-8")


def _print_qr(qr: segno.QRCode, url: str, size: str | float) -> dict[str, bytes]:
    code_mm = float(size)
    if code_mm not in map(float, QR_OUTPUT_SIZES):
        raise ValueError("unsupported QR output size")
    outer_mm = code_mm + 2 * QR_BORDER_MM
    modules = qr.symbol_size(border=0)[0]
    pixels_per_mm = 2 * modules
    scale = int(code_mm * 2)
    border = QR_BORDER_MM * pixels_per_mm
    pixels = modules * scale + 2 * border
    paths = []
    for y, row in enumerate(qr.matrix_iter(border=0)):
        for x, dark in enumerate(row):
            if dark:
                paths.append(f"M{border + x * scale} {border + y * scale}h{scale}v{scale}h-{scale}z")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{outer_mm:g}mm" height="{outer_mm:g}mm" '
        f'viewBox="0 0 {pixels} {pixels}"><rect width="100%" height="100%" fill="#fff"/>'
        f'<path fill="#000" shape-rendering="crispEdges" d="{"".join(paths)}"/></svg>'
    )
    dpi = pixels_per_mm * 25.4
    rendered = resvg_py.svg_to_bytes(
        svg_string=svg, width=pixels, height=pixels, dpi=dpi, skip_system_fonts=True,
    )
    output = BytesIO()
    with Image.open(BytesIO(rendered)) as bitmap:
        bitmap.convert("1").save(output, format="PNG", dpi=(dpi, dpi))
    return {
        "png": output.getvalue(),
        "svg": svg.encode("ascii"),
        "pdf": _physical_qr_pdf(qr, url, outer_mm, code_mm / modules),
    }


def _physical_qr_pdf(qr: segno.QRCode, url: str, outer_mm: float, module_mm: float) -> bytes:
    outer_pt = outer_mm * MM_TO_PT
    border_pt = QR_BORDER_MM * MM_TO_PT
    module_pt = module_mm * MM_TO_PT
    commands = [
        f'1 1 1 rg 0 0 {outer_pt:.6f} {outer_pt:.6f} re f',
        '0 0 0 rg',
    ]
    for row_index, row in enumerate(qr.matrix_iter(border=0)):
        for column_index, dark in enumerate(row):
            if dark:
                x = border_pt + column_index * module_pt
                y = outer_pt - border_pt - (row_index + 1) * module_pt
                commands.append(f'{x:.6f} {y:.6f} {module_pt:.6f} {module_pt:.6f} re')
    commands.append("f")
    stream = ('\n'.join(commands) + '\n').encode('ascii')
    compressed = zlib.compress(stream)
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {outer_pt:.6f} {outer_pt:.6f}] /Resources << /ProcSet [/PDF] >> /Contents 4 0 R >>'.encode('ascii'),
        b'<< /Length ' + str(len(compressed)).encode('ascii') + b' /Filter /FlateDecode >>\nstream\n' + compressed + b'\nendstream',
    ]
    output = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f'{index} 0 obj\n'.encode('ascii'))
        output.extend(obj)
        output.extend(b'\nendobj\n')
    xref = len(output)
    output.extend(f'xref\n0 {len(objects) + 1}\n'.encode('ascii'))
    output.extend(b'0000000000 65535 f \n')
    output.extend(''.join(f'{offset:010d} 00000 n \n' for offset in offsets[1:]).encode('ascii'))
    output.extend(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%% QR-URL-SHA256={sha256(url.encode("utf-8")).hexdigest()}\n% QR-VERSION={qr.version}\n%%EOF\n'.encode('ascii'))
    return bytes(output)


def encode_qr(url: str, size: str | float | None = None) -> dict[str, bytes]:
    qr = qr_symbol(url)
    if size is not None:
        return _print_qr(qr, url, size)
    images = {}
    for file_format in ("png", "svg", "pdf"):
        if file_format == "pdf":
            images[file_format] = encode_pdf(qr, url)
        else:
            buffer = BytesIO()
            qr.save(buffer, kind=file_format, scale=10, border=QR_QUIET_ZONE, dark="#000", light="#fff")
            images[file_format] = buffer.getvalue()
    return images


def qr_variant_key(qr_id: UUID, size: str, file_format: str) -> str:
    return f"qr-images/{qr_id.hex}/{size}.{file_format}"


def qr_variant_path(root: Path, qr_id: UUID, size: str, file_format: str) -> Path:
    return root / qr_variant_key(qr_id, size, file_format)


def read_qr_variant(root: Path, qr_id: UUID, verification: dict | None, size: str, file_format: str) -> bytes | None:
    verification = getattr(verification, "obj", verification)
    variants = (verification or {}).get("precomputed_variants", {})
    item = variants.get(size, {}).get(file_format)
    if not isinstance(item, dict) or not item.get("sha256"):
        return None
    path = qr_variant_path(root, qr_id, size, file_format)
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return data if sha256(data).hexdigest() == item["sha256"] else None


@lru_cache(maxsize=512)
def encode_qr_thumbnail(url: str) -> bytes:
    buffer = BytesIO()
    qr_symbol(url).save(buffer, kind="png", scale=4, border=QR_QUIET_ZONE, dark="#000", light="#fff")
    return buffer.getvalue()


def encode_qr_preview(url: str) -> str:
    return "data:image/png;base64," + b64encode(encode_qr_thumbnail(url)).decode("ascii")


def encode_pdf(qr: segno.QRCode, url: str) -> bytes:
    buffer = BytesIO()
    qr.save(buffer, kind="pdf", scale=10, border=QR_QUIET_ZONE, dark="#000", light="#fff")
    marker = f"% QR-URL-SHA256={sha256(url.encode('utf-8')).hexdigest()}\n".encode("ascii")
    return buffer.getvalue().replace(b"%%EOF", marker + b"%%EOF")


def verify_qr(file_format: str, image: bytes, expected_url: str) -> int:
    if file_format == "pdf":
        return verify_pdf(image, expected_url)
    try:
        pixels = resvg_py.svg_to_bytes(
            svg_string=image.decode("utf-8"), dpi=2540, skip_system_fonts=True,
        ) if file_format == "svg" else image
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


def verify_pdf(image: bytes, expected_url: str) -> int:
    if not image.startswith(b"%PDF-1.4") or b"/FlateDecode" not in image or b"/Image" in image:
        raise QrDecodeError("pdf")
    match = re.search(rb"/MediaBox \[0 0 ([0-9]+(?:\.[0-9]+)?) ([0-9]+(?:\.[0-9]+)?)\]", image)
    if match is None or match.group(1) != match.group(2):
        raise QrDecodeError("pdf")
    page_size = float(match.group(1))
    version_marker = re.search(rb"% QR-VERSION=(\d+)", image)
    url_marker = f"% QR-URL-SHA256={sha256(expected_url.encode('utf-8')).hexdigest()}\n".encode("ascii")
    if version_marker:
        if url_marker not in image:
            raise QrDecodeError("pdf")
        version = int(version_marker.group(1))
        if version < MIN_QR_VERSION:
            raise QrDecodeError("pdf")
        return version
    modules = round(page_size / 10) - QR_QUIET_ZONE * 2
    version, remainder = divmod(modules - 17, 4)
    if remainder or version < MIN_QR_VERSION:
        raise QrDecodeError("pdf")
    if url_marker not in image:
        raise QrDecodeError("pdf")
    return version


def verify_generated_qr(url: str) -> dict[str, str | int]:
    images = encode_qr(url)
    png_version = verify_qr("png", images["png"], url)
    svg_version = verify_qr("svg", images["svg"], url)
    pdf_version = verify_qr("pdf", images["pdf"], url)
    if png_version != svg_version or png_version != pdf_version:
        raise QrDecodeError("svg")
    return {
        "image_standard": QR_IMAGE_STANDARD,
        "qr_version": png_version,
        "png_sha256": sha256(images["png"]).hexdigest(),
        "svg_sha256": sha256(images["svg"]).hexdigest(),
        "pdf_sha256": sha256(images["pdf"]).hexdigest(),
    }
