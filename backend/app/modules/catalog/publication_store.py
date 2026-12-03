import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from hashlib import file_digest, sha256
from html import escape
from pathlib import Path
from uuid import UUID, uuid4

from app.modules.catalog.entry_content import BASIC_FIELDS
from app.modules.catalog.identity import canonical_public_host


ROUTE_PATTERN = re.compile(r"/battery-info/(m-[a-f0-9]{32})/(b-[a-f0-9]{32})")
MEDIA_EXTENSIONS = {
    "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg",
    "image/webp": "webp", "image/gif": "gif",
}
FIELD_NAMES_ZH = {
    "product_name": "电池名称", "battery_category": "电池类别", "chemistry": "化学体系",
    "rated_voltage": "额定电压", "rated_capacity": "额定容量", "nominal_energy": "标称能量",
    "approximate_weight": "近似重量", "manufacture_location": "制造地点", "country_of_origin": "原产国",
}


class PublicationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ReleaseRoute:
    host: str
    path: str

    def parts(self) -> tuple[str, str]:
        matched = ROUTE_PATTERN.fullmatch(self.path)
        if matched is None or canonical_public_host(self.host) != self.host:
            raise PublicationError("PUBLICATION_ROUTE_INVALID")
        return matched[1], matched[2]

    def active(self, root: Path) -> Path:
        return root.joinpath("hosts", self.host, "battery-info", *self.parts())

    def releases(self, root: Path) -> Path:
        return root.joinpath("releases", self.host, *self.parts())


def encoded_json(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def fsync_parents(path: Path, root: Path) -> None:
    while path != root:
        sync_directory(path)
        path = path.parent
    sync_directory(root)


def write_bytes(path: Path, value: bytes) -> None:
    with path.open("xb") as output:
        output.write(value)
        output.flush()
        os.fsync(output.fileno())


def atomic_bytes(path: Path, value: bytes) -> None:
    pending = path.parent / f".{uuid4().hex}.tmp"
    try:
        write_bytes(pending, value)
        pending.replace(path)
        sync_directory(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def version_file(source: Path, path: Path, expected_size: int, expected_sha256: str) -> None:
    with source.open("rb") as incoming, path.open("xb") as output:
        digest = sha256()
        count = 0
        while chunk := incoming.read(1024 * 1024):
            count += len(chunk)
            if count > expected_size:
                raise PublicationError("PUBLICATION_FILE_MISMATCH")
            digest.update(chunk)
            output.write(chunk)
        if count != expected_size or digest.hexdigest() != expected_sha256:
            raise PublicationError("PUBLICATION_FILE_MISMATCH")
        output.flush()
        os.fsync(output.fileno())


def matches_file(path: Path, expected_size: int, expected_sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != expected_size:
        return False
    with path.open("rb") as blob:
        return file_digest(blob, "sha256").hexdigest() == expected_sha256


def ensure_object(root: Path, source: Path, info: dict) -> Path:
    checksum = info["sha256"]
    if re.fullmatch(r"[a-f0-9]{64}", checksum) is None:
        raise PublicationError("PUBLICATION_FILE_MISMATCH")
    folder = root / "objects" / checksum[:2]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / checksum
    if matches_file(path, info["byte_size"], checksum):
        return path
    scratch = folder / f".{uuid4().hex}.tmp"
    try:
        version_file(source, scratch, info["byte_size"], checksum)
        scratch.replace(path)
        fsync_parents(folder, root)
    except FileNotFoundError as error:
        raise PublicationError("PUBLICATION_FILE_UNAVAILABLE") from error
    finally:
        scratch.unlink(missing_ok=True)
    return path


def render_page(approved: dict, assets: dict[str, str], has_logo: bool) -> bytes:
    identity = approved["identity"]
    locale = approved["locale"]
    chinese = locale == "zh-CN"
    heading, information, documents = (
        ("电池资料", "基本资料", "附件") if chinese else ("Battery information", "Product information", "Documents")
    )
    labels = ("型号", "颜色", "批次", "制造年月") if chinese else ("Model", "Colour", "Batch", "Manufactured")
    summary = "".join(
        f"<div><dt>{label}</dt><dd>{escape(identity[key])}</dd></div>"
        for label, key in zip(labels, ("model", "color", "batch_code", "manufacture_month"), strict=True)
    )
    field_names = FIELD_NAMES_ZH if chinese else BASIC_FIELDS
    fields = "".join(
        f'<div><dt>{escape(field_names[item["key"]])}</dt><dd>{escape(item["value"])}</dd></div>'
        for item in approved["basic_info"]
    )
    attachments = "".join(
        f'<li><a href="{assets[item["slot_key"]]}">{escape(item["display_name"])}</a>'
        f'<p>{escape(item["description"])}</p></li>'
        for item in approved["attachments"]
    )
    brand = escape(identity["brand_name"])
    logo = f'<img src="{assets["logo"]}" alt="{brand}" width="110"> ' if has_logo else ""
    color = approved["brand_theme"]["primary_color"] or ""
    if not re.fullmatch(r"#[\da-fA-F]{6}", color):
        color = "#2563eb"
    sections = f"<section><h2>{information}</h2><dl>{fields}</dl></section>" if fields else ""
    if attachments:
        sections += f"<section><h2>{documents}</h2><ul>{attachments}</ul></section>"
    return f"""<!doctype html>
<html lang="{escape(locale)}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{heading} · {brand}</title>
<style>
body{{font:16px system-ui,sans-serif;margin:0;color:#19263b;background:#f2f5fa}}
header{{border-bottom:3px solid {color};background:white;padding:1.2rem max(1rem,calc((100vw - 72rem)/2));font-weight:600}}
main{{max-width:72rem;margin:2rem auto;padding:0 1rem}}
section{{padding:1.2rem 1.5rem;background:white;border:1px solid #d5deeb;border-radius:.6rem;margin-bottom:1rem;min-width:0}}
.summary{{background:#eaf0fc}}
dl{{margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.8rem}}
dt{{font-size:.85rem;color:#415574}}dd{{margin:.2rem 0 0;overflow-wrap:anywhere;white-space:pre-wrap}}
.details{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,24rem),1fr));gap:1rem}}
a{{color:#174db6;overflow-wrap:anywhere}}li p{{color:#415574;white-space:pre-wrap}}
img{{vertical-align:middle;max-height:3rem;object-fit:contain}}
</style></head>
<body><header>{logo}{brand}</header><main>
<section class="summary"><h1>{heading}</h1><dl>{summary}</dl></section>
<div class="details">{sections}</div></main></body></html>
""".encode()


def prepare_release(
    root: Path, route: ReleaseRoute, confirmation_id: UUID, approved: dict,
    objects: dict[str, Path], logo: bytes | None,
) -> tuple[Path, str]:
    folder = route.releases(root)
    folder.mkdir(parents=True, exist_ok=True)
    release = folder / confirmation_id.hex
    assets = {}
    for item in approved["attachments"]:
        slot = item["slot_key"]
        name = f"{UUID(slot).hex}-{objects[slot].name}.{MEDIA_EXTENSIONS[item['media_type']]}"
        assets[slot] = f"{route.path}/files/{name}"
    if logo:
        assets["logo"] = f"{route.path}/files/logo-{sha256(logo).hexdigest()}.png"
    page = render_page(approved, assets, bool(logo))
    pages = {"index.html": sha256(page).hexdigest()}
    locale = approved["locale"]
    if locale != "en":
        pages[f"{locale}.html"] = pages["index.html"]
    manifest = {
        "confirmation_id": str(confirmation_id), "host": route.host, "path": route.path,
        "pages": pages, "files": {Path(assets[slot]).name: blob.name for slot, blob in objects.items()},
        "logo_sha256": sha256(logo).hexdigest() if logo else None,
    }
    encoded = encoded_json(manifest)
    if not release.exists():
        scratch = Path(tempfile.mkdtemp(prefix=".build-", dir=folder))
        try:
            scratch.chmod(0o755)
            public_files = scratch / "files"
            public_files.mkdir()
            for slot, blob in objects.items():
                destination = public_files / Path(assets[slot]).name
                destination.symlink_to(os.path.relpath(blob, public_files))
            if logo:
                write_bytes(public_files / Path(assets["logo"]).name, logo)
            for filename in pages:
                write_bytes(scratch / filename, page)
            write_bytes(scratch / "manifest.json", encoded)
            sync_directory(public_files)
            sync_directory(scratch)
            scratch.rename(release)
            fsync_parents(folder, root)
        finally:
            if scratch.exists():
                shutil.rmtree(scratch)
    if (release / "manifest.json").read_bytes() != encoded:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    for name, checksum in pages.items():
        if not matches_file(release / name, len(page), checksum):
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    for slot, blob in objects.items():
        stored = release / "files" / Path(assets[slot]).name
        if not stored.is_symlink() or stored.resolve() != blob.resolve():
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if logo and not matches_file(release / "files" / Path(assets["logo"]).name, len(logo), manifest["logo_sha256"]):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    return release, sha256(encoded).hexdigest()


def current_release(root: Path, route: ReleaseRoute) -> Path | None:
    active = route.active(root)
    if not active.is_symlink():
        if active.exists():
            raise PublicationError("PUBLICATION_POINTER_INVALID")
        return None
    try:
        target = active.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise PublicationError("PUBLICATION_POINTER_INVALID") from error
    if target.parent != route.releases(root).resolve() or not re.fullmatch(r"[a-f0-9]{32}", target.name):
        raise PublicationError("PUBLICATION_POINTER_INVALID")
    return target


def activate_release(root: Path, route: ReleaseRoute, release: Path, receipt: dict) -> None:
    active = route.active(root)
    active.parent.mkdir(parents=True, exist_ok=True)
    fsync_parents(active.parent, root)
    atomic_bytes(release / "activation.json", encoded_json(receipt))
    pending = active.parent / f".{uuid4().hex}.next"
    try:
        pending.symlink_to(os.path.relpath(release, active.parent), target_is_directory=True)
        pending.replace(active)
        sync_directory(active.parent)
    finally:
        pending.unlink(missing_ok=True)
