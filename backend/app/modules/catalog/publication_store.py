import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from uuid import UUID, uuid4

from app.config import CosSettings
from app.modules.catalog.identity import canonical_public_host
from app.modules.catalog.publication_page import localized_approved, render_page
from app.modules.files.storage import materialize_blob


ROUTE_PATTERN = re.compile(r"/battery-info/(?:[a-z0-9]{12}/[a-z0-9]{12}|m-[a-f0-9]{32}/b-[a-f0-9]{32})")
MEDIA_EXTENSIONS = {
    "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg",
    "image/webp": "webp", "image/gif": "gif",
}
RELEASE_LAYOUT = 10


class PublicationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ReleaseRoute:
    host: str
    path: str

    def parts(self) -> tuple[str, str]:
        if ROUTE_PATTERN.fullmatch(self.path) is None or canonical_public_host(self.host) != self.host:
            raise PublicationError("PUBLICATION_ROUTE_INVALID")
        _, color_segment, batch_segment = self.path.rsplit("/", 2)
        return color_segment, batch_segment

    def active(self, root: Path) -> Path:
        return root.joinpath("hosts", self.host, "battery-info", *self.parts())

    def releases(self, root: Path) -> Path:
        return root.joinpath("releases", self.host, *self.parts())

    def page_path(self, locale: str | None = None) -> str:
        return f"{self.path}?lang={locale}" if locale else self.path

    def file_path(self, name: str) -> str:
        return f"{self.path}/files/{name}"


@dataclass(frozen=True)
class ModelQrReleaseRoute(ReleaseRoute):
    token: str

    def storage_parts(self) -> tuple[str, ...]:
        match = re.fullmatch(r"/battery-info/utopia/(m-[a-f0-9]{32})", self.path)
        if match is None or re.fullmatch(r"[a-f0-9]{32}", self.token) is None or canonical_public_host(self.host) != self.host:
            raise PublicationError("PUBLICATION_ROUTE_INVALID")
        return "model-qr", match[1], self.token

    def active(self, root: Path) -> Path:
        return root.joinpath("hosts", self.host, *self.storage_parts())

    def releases(self, root: Path) -> Path:
        return root.joinpath("releases", self.host, *self.storage_parts())

    def page_path(self, locale: str | None = None) -> str:
        query = f"?qr={self.token}"
        return f"{self.path}{query}&lang={locale}" if locale else f"{self.path}{query}"

    def file_path(self, name: str) -> str:
        return f"{self.path}/qr-files/{name}?qr={self.token}"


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


def publication_objects(root: Path, file_root: Path, sources: dict, cos: CosSettings | None) -> dict:
    objects = {}
    for slot, info in sources.items():
        checksum = info["sha256"]
        if re.fullmatch(r"[a-f0-9]{64}", checksum) is None:
            raise PublicationError("PUBLICATION_FILE_MISMATCH")
        cached = root / "objects" / checksum[:2] / checksum
        if matches_file(cached, info["byte_size"], checksum):
            objects[slot] = cached
            continue
        try:
            with materialize_blob(
                file_root, info["storage_key"], info["byte_size"],
                backend=info.get("storage_backend", "local"), cos=cos,
            ) as source:
                objects[slot] = ensure_object(root, source, info)
        except (OSError, ValueError) as error:
            raise PublicationError("PUBLICATION_FILE_UNAVAILABLE") from error
    return objects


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
        if layout >= 9:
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
             for item in approved["attachments"] if not item.get("external_url")}
    if logo:
        names["logo"] = f"logo-{sha256(logo).hexdigest()}.png"
    assets = {slot: route.file_path(name) for slot, name in names.items()}
    assets.update({item["role"]: assets[item["slot_key"]] for item in approved["attachments"]
                   if item.get("role") in {"logo", "favicon"} and item["slot_key"] in assets})
    assets.update({item["slot_key"]: item["external_url"] for item in approved["attachments"]
                   if item.get("external_url")})
    locale = approved["locale"]
    dynamic_titles = layout >= 8 and approved.get("title_format") == 1
    automatic_languages = tuple(sorted(approved["required_languages"])) if approved.get("translations") else ()
    if automatic_languages and layout < 9:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    locales = automatic_languages or (locale,)
    rendered = {
        f"{language}.html": render_page(
            localized_approved(approved, language), assets, host=route.host, dynamic_titles=dynamic_titles,
            automatic_languages=automatic_languages if language == "en" else (),
            legacy_browser_title=layout < 10,
        )
        for language in locales
    }
    rendered["index.html"] = rendered["en.html" if automatic_languages else f"{locale}.html"]
    pages = {name: sha256(page).hexdigest() for name, page in rendered.items()}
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
            for filename, page in rendered.items():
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


def prepare_restored_release(
    root: Path, route: ReleaseRoute, confirmation_id: UUID, source_id: UUID, source_hash: str,
    approved: dict, objects: dict[str, Path],
) -> tuple[Path, str]:
    folder = route.releases(root)
    source = folder / source_id.hex
    release = folder / confirmation_id.hex
    try:
        stored = (source / "manifest.json").read_bytes()
        manifest = json.loads(stored)
        if (sha256(stored).hexdigest() != source_hash or manifest["confirmation_id"] != str(source_id)
                or (manifest["host"], manifest["path"]) != (route.host, route.path)
                or "index.html" not in manifest["pages"]
                or any(re.fullmatch(r"(?:index|[a-z]{2}(?:-[A-Z]{2})?)\.html", name) is None
                       for name in manifest["pages"])):
            raise ValueError
        layout = release_layout(source)
        files = {
            attachment_name(item, objects[item["slot_key"]], layout): objects[item["slot_key"]]
            for item in approved["attachments"] if not item.get("external_url")
        }
        if manifest["files"] != {name: blob.name for name, blob in files.items()}:
            raise ValueError
        pages = {name: (source / name).read_bytes() for name in manifest["pages"]}
        if any(sha256(page).hexdigest() != manifest["pages"][name] for name, page in pages.items()):
            raise ValueError
        logo_hash = manifest["logo_sha256"]
        logo_name = f"logo-{logo_hash}.png"
        if logo_hash is not None and re.fullmatch(r"[a-f0-9]{64}", logo_hash) is None:
            raise ValueError
        logo_bytes = (source / "files" / logo_name).read_bytes() if logo_hash else None
        if logo_bytes is not None and sha256(logo_bytes).hexdigest() != logo_hash:
            raise ValueError
    except (OSError, AttributeError, ValueError, TypeError, KeyError) as error:
        raise PublicationError("PUBLICATION_ROLLBACK_SOURCE_INVALID") from error

    if isinstance(route, ModelQrReleaseRoute):
        languages = set(approved.get("required_languages") or [approved["locale"]])
        expected_menu = languages if len(languages) > 1 else set()
        if any(set(re.findall(r'<li data-locale="([^"]+)">', page.decode())) != expected_menu for page in pages.values()):
            return prepare_release(root, route, confirmation_id, approved, objects, logo_bytes)
    projections = (approved, *(approved.get("translations") or {}).values())
    for projection in projections:
        rows = (row for section in (projection.get("page_content") or {}).get("sections", []) for row in section["rows"])
        if (any(row.get("key") in {"factory_model", "manufacture_location"} for row in rows)
                or any(item.get("key") in {"factory_model", "manufacture_location"} for item in projection.get("basic_info", []))
                or any("factory_model" in ((projection.get("layout") or {}).get(key) or "") for key in ("title", "h1"))):
            return prepare_release(root, route, confirmation_id, approved, objects, logo_bytes)
    restored_manifest = {**manifest, "confirmation_id": str(confirmation_id)}
    if not release.exists():
        scratch = Path(tempfile.mkdtemp(prefix=".restore-", dir=folder))
        try:
            scratch.chmod(0o755)
            public_files = scratch / "files"
            public_files.mkdir()
            for name, blob in files.items():
                (public_files / name).symlink_to(os.path.relpath(blob, public_files))
            if logo_bytes is not None:
                write_bytes(public_files / logo_name, logo_bytes)
            for name, page in pages.items():
                write_bytes(scratch / name, page)
            write_bytes(scratch / "manifest.json", encoded_json(restored_manifest))
            sync_directory(public_files)
            sync_directory(scratch)
            scratch.rename(release)
            fsync_parents(folder, root)
        finally:
            if scratch.exists():
                shutil.rmtree(scratch)
    manifest_hash = check_manifest(release, restored_manifest, approved["locale"])
    if any(not (file := release / "files" / name).is_symlink() or file.resolve() != blob.resolve()
           for name, blob in files.items()):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if logo_bytes is not None and not matches_file(release / "files" / logo_name, len(logo_bytes), logo_hash):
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
