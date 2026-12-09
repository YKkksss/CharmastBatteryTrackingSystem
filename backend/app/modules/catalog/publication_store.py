import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from uuid import UUID, uuid4

from app.modules.catalog.identity import BATCH_PUBLIC_PATH, canonical_public_host
from app.modules.catalog.publication_page import render_page


RELEASE_COMPONENT_SIZE = 240
MEDIA_EXTENSIONS = {
    "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg",
    "image/webp": "webp", "image/gif": "gif",
}
RELEASE_LAYOUT = 6


class PublicationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ReleaseRoute:
    host: str
    path: str

    def parts(self) -> tuple[str, str]:
        match = BATCH_PUBLIC_PATH.fullmatch(self.path)
        if match is None or canonical_public_host(self.host) != self.host or any(
            segment in {".", ".."} for segment in match.groups()
        ):
            raise PublicationError("PUBLICATION_ROUTE_INVALID")
        return match[1], match[2]

    def storage_parts(self) -> tuple[str, ...]:
        model, batch = self.parts()
        if max(len(model), len(batch)) <= RELEASE_COMPONENT_SIZE:
            return "battery-info", model, batch
        return "extended-battery-info", *release_chunks(model), "_", *release_chunks(batch), "_release"

    def active(self, root: Path) -> Path:
        return root.joinpath("hosts", self.host, *self.storage_parts())

    def releases(self, root: Path) -> Path:
        storage = self.storage_parts()
        return root.joinpath("releases", self.host, *(storage[1:] if storage[0] == "battery-info" else storage))

    def page_path(self, locale: str | None = None) -> str:
        return f"{self.path}?lang={locale}" if locale else self.path

    def file_path(self, name: str) -> str:
        return f"{self.path}/files/{name}"


@dataclass(frozen=True)
class ModelQrReleaseRoute(ReleaseRoute):
    token: str

    def storage_parts(self) -> tuple[str, ...]:
        match = re.fullmatch(r"/battery-info/(m-[a-f0-9]{32})", self.path)
        if match is None or re.fullmatch(r"[a-f0-9]{32}", self.token) is None or canonical_public_host(self.host) != self.host:
            raise PublicationError("PUBLICATION_ROUTE_INVALID")
        return "model-qr", match[1], self.token

    def page_path(self, locale: str | None = None) -> str:
        query = f"?qr={self.token}"
        return f"{self.path}{query}&lang={locale}" if locale else f"{self.path}{query}"

    def file_path(self, name: str) -> str:
        return f"{self.path}/qr-files/{name}?qr={self.token}"


def release_chunks(segment: str) -> tuple[str, ...]:
    parts = tuple(
        "p-" + segment[start:start + RELEASE_COMPONENT_SIZE]
        for start in range(0, len(segment), RELEASE_COMPONENT_SIZE)
    )
    return (*parts[:-1], *("p-" for _ in range(6 - len(parts))), parts[-1])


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


def release_layout(release: Path) -> int:
    if not release.exists():
        return RELEASE_LAYOUT
    try:
        layout = json.loads((release / "manifest.json").read_bytes()).get("layout_version", 1)
        if type(layout) is not int or layout not in range(1, RELEASE_LAYOUT + 1):
            raise ValueError
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH") from error
    return layout


def attachment_name(item: dict, blob: Path, layout: int) -> str:
    slot = UUID(item["slot_key"])
    reference = slot.hex
    if layout >= 3:
        version = UUID(item["file_version_id"])
        grant = UUID(item["grant_id"])
        reference = sha256(slot.bytes + version.bytes + grant.bytes).hexdigest()[:32]
    return f"{reference}-{blob.name}.{MEDIA_EXTENSIONS[item['media_type']]}"


def check_manifest(release: Path, manifest: dict, locale: str) -> str:
    stored = (release / "manifest.json").read_bytes()
    expected = encoded_json(manifest)
    if stored != expected:
        layout = manifest["layout_version"]
        if layout == RELEASE_LAYOUT:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        try:
            previous = json.loads(stored)
            pages = previous.pop("pages")
            old_names = {"index.html"} if layout == 1 and locale == "en" else {"index.html", f"{locale}.html"}
            stored_layout = previous.pop("layout_version", 1)
            if stored_layout != layout or previous != {
                key: value for key, value in manifest.items() if key not in {"pages", "layout_version"}
            }:
                raise ValueError
            if (set(pages) != old_names or len(set(pages.values())) != 1
                    or any(not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) for digest in pages.values())):
                raise ValueError
        except (TypeError, ValueError, KeyError, AttributeError) as error:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH") from error
    else:
        pages = manifest["pages"]
    for name, checksum in pages.items():
        try:
            with (release / name).open("rb") as page:
                actual = file_digest(page, "sha256").hexdigest()
        except OSError as error:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH") from error
        if actual != checksum:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    return sha256(stored).hexdigest()


def prepare_release(
    root: Path, route: ReleaseRoute, confirmation_id: UUID, approved: dict,
    objects: dict[str, Path], logo: bytes | None,
) -> tuple[Path, str]:
    folder = route.releases(root)
    folder.mkdir(parents=True, exist_ok=True)
    release = folder / confirmation_id.hex
    layout = release_layout(release)
    names = {item["slot_key"]: attachment_name(item, objects[item["slot_key"]], layout)
             for item in approved["attachments"]}
    if logo:
        names["logo"] = f"logo-{sha256(logo).hexdigest()}.png"
    assets = {slot: route.file_path(name) for slot, name in names.items()}
    locale = approved["locale"]
    page = render_page(approved, assets, host=route.host)
    page_hash = sha256(page).hexdigest()
    pages = {"index.html": page_hash, f"{locale}.html": page_hash}
    manifest = {
        "layout_version": layout, "confirmation_id": str(confirmation_id), "host": route.host, "path": route.path,
        "pages": pages, "files": {names[slot]: blob.name for slot, blob in objects.items()},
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
                destination = public_files / names[slot]
                destination.symlink_to(os.path.relpath(blob, public_files))
            if logo:
                write_bytes(public_files / names["logo"], logo)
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
    manifest_hash = check_manifest(release, manifest, locale)
    for slot, blob in objects.items():
        stored = release / "files" / names[slot]
        if not stored.is_symlink() or stored.resolve() != blob.resolve():
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if logo and not matches_file(release / "files" / names["logo"], len(logo), manifest["logo_sha256"]):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    return release, manifest_hash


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


def point_to_release(root: Path, route: ReleaseRoute, release: Path | None) -> None:
    active = route.active(root)
    if release is None:
        if active.parent.exists():
            active.unlink(missing_ok=True)
            sync_directory(active.parent)
        return
    active.parent.mkdir(parents=True, exist_ok=True)
    fsync_parents(active.parent, root)
    pending = active.parent / f".{uuid4().hex}.next"
    try:
        pending.symlink_to(os.path.relpath(release, active.parent), target_is_directory=True)
        pending.replace(active)
        sync_directory(active.parent)
    finally:
        pending.unlink(missing_ok=True)


def activate_release(root: Path, route: ReleaseRoute, release: Path, receipt: dict) -> None:
    atomic_bytes(release / "activation.json", encoded_json(receipt))
    point_to_release(root, route, release)
