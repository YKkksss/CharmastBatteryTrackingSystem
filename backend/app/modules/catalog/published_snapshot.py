import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from app.config import PUBLICATION_LOCALES
from app.modules.catalog.publication_page import localized_approved, render_page
from app.modules.catalog.publication_store import (
    ModelQrReleaseRoute, PublicationError, atomic_bytes, attachment_name, check_manifest, encoded_json,
    fsync_parents, release_layout,
)


@dataclass(frozen=True)
class SnapshotRerenderPlan:
    rendered: dict[str, bytes]
    manifest: dict
    stale_pages: tuple[str, ...]


ORIGINAL_MANIFEST = ".published-manifest.json"


def _asset_names(route: ModelQrReleaseRoute, approved: dict, manifest: dict, layout: int) -> tuple[dict[str, str], dict[str, str]]:
    names: dict[str, str] = {}
    assets: dict[str, str] = {}
    stored_files = manifest.get("files")
    if not isinstance(stored_files, dict):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    for item in approved.get("attachments") or ():
        if item.get("external_url"):
            assets[item["slot_key"]] = item["external_url"]
            continue
        checksum = item.get("sha256")
        if not isinstance(checksum, str) or re.fullmatch(r"[a-f0-9]{64}", checksum) is None:
            raise PublicationError("PUBLICATION_FILE_MISMATCH")
        name = attachment_name(item, Path(checksum), layout)
        names[item["slot_key"]] = name
    if set(names.values()) != set(stored_files):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    for slot, name in names.items():
        assets[slot] = route.file_path(name)
    for item in approved.get("attachments") or ():
        if item.get("role") in {"logo", "favicon"} and item["slot_key"] in assets:
            assets[item["role"]] = assets[item["slot_key"]]
    return names, assets


def _validate_release(root: Path, route: ModelQrReleaseRoute, release: Path, manifest: dict) -> None:
    try:
        confirmation_id = UUID(str(manifest.get("confirmation_id"))).hex
    except (ValueError, TypeError, AttributeError):
        confirmation_id = ""
    if not release.is_dir() or confirmation_id != release.name:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if (manifest.get("host"), manifest.get("path")) != (route.host, route.path):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if route.releases(root).resolve() != release.parent.resolve():
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    active = route.active(root)
    if not active.is_symlink() or active.resolve() != release.resolve():
        raise PublicationError("PUBLICATION_POINTER_MISMATCH")


def build_rerender_plan(root: Path, route: ModelQrReleaseRoute, release: Path, approved: dict) -> SnapshotRerenderPlan:
    try:
        manifest = json.loads((release / "manifest.json").read_bytes())
    except (OSError, ValueError, TypeError) as error:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH") from error
    _validate_release(root, route, release, manifest)
    layout = release_layout(release)
    names, assets = _asset_names(route, approved, manifest, layout)
    logo_hash = manifest.get("logo_sha256")
    if logo_hash is not None:
        if not isinstance(logo_hash, str) or re.fullmatch(r"[a-f0-9]{64}", logo_hash) is None:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        logo_name = f"logo-{logo_hash}.png"
        logo_path = release / "files" / logo_name
        if not logo_path.is_file():
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        assets["logo"] = f"{route.file_path(logo_name)}"
    locale = approved.get("locale")
    required = tuple(dict.fromkeys((locale, *(approved.get("required_languages") or ()))))
    if any(language not in PUBLICATION_LOCALES for language in required):
        raise PublicationError("PUBLICATION_LANGUAGE_UNAVAILABLE")
    if not required or not isinstance(locale, str):
        raise PublicationError("PUBLICATION_LANGUAGE_UNAVAILABLE")
    check_manifest(release, manifest, locale)
    automatic_languages = tuple(sorted(required)) if approved.get("translations") else ()
    dynamic_titles = layout >= 8 and approved.get("title_format") == 1
    rendered = {
        f"{language}.html": render_page(
            localized_approved(approved, language), assets, host=route.host, dynamic_titles=dynamic_titles,
            automatic_languages=automatic_languages if language == "en" else (),
            legacy_browser_title=layout < 10,
        )
        for language in required
    }
    rendered["index.html"] = rendered["en.html" if automatic_languages else f"{locale}.html"]
    for page in rendered.values():
        if (b"<style>" not in page or b"</style>" not in page
                or b'<button type="button" class="language" popovertarget="languages"' not in page):
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    menu = release / "language-menu"
    if menu.is_symlink() or (menu.exists() and not menu.is_dir()):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    pages = {name: sha256(page).hexdigest() for name, page in rendered.items()}
    new_manifest = {**manifest, "pages": pages}
    existing_pages = set(manifest.get("pages") or {})
    stale = tuple(sorted(existing_pages - set(rendered)))
    return SnapshotRerenderPlan(rendered, new_manifest, stale)


def rerender_published_release(root: Path, route: ModelQrReleaseRoute, release: Path, approved: dict) -> str:
    plan = build_rerender_plan(root, route, release, approved)
    original = release / ORIGINAL_MANIFEST
    if original.is_symlink() or (original.exists() and not original.is_file()):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if not original.exists():
        atomic_bytes(original, (release / "manifest.json").read_bytes())
    parent = release.parent
    scratch = Path(tempfile.mkdtemp(prefix=".rerender-", dir=parent))
    managed = set(plan.rendered) | {"manifest.json"}
    menu = release / "language-menu"
    retired = release / f".retired-menu-{uuid4().hex}"
    old_pages = {name: (release / name).read_bytes() for name in set(plan.stale_pages) | managed if (release / name).is_file()}
    try:
        scratch.chmod(0o755)
        for name, page in plan.rendered.items():
            path = scratch / name
            path.write_bytes(page)
            with path.open("rb") as stream:
                if sha256(stream.read()).hexdigest() != plan.manifest["pages"][name]:
                    raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        manifest_path = scratch / "manifest.json"
        manifest_path.write_bytes(encoded_json(plan.manifest))
        _validate_release(root, route, release, plan.manifest)
        for name in plan.rendered:
            os.replace(scratch / name, release / name)
        for name in plan.stale_pages:
            (release / name).unlink(missing_ok=True)
        os.replace(manifest_path, release / "manifest.json")
        if menu.is_dir():
            menu.rename(retired)
        fsync_parents(release, root)
    except Exception:
        if retired.exists():
            retired.rename(menu)
        for name in set(plan.stale_pages) | managed:
            path = release / name
            if name in old_pages:
                atomic_bytes(path, old_pages[name])
            elif path.exists():
                path.unlink()
        raise
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return sha256((release / "manifest.json").read_bytes()).hexdigest()
