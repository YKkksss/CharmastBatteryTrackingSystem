import json
import re
import ssl
from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from app.modules.catalog.identity import IdentityInputError, production_host
from app.modules.catalog.publication_page import AUTO_LANGUAGE_SCRIPT, LANGUAGE_SCRIPT
from app.modules.catalog.publication_store import ModelQrReleaseRoute, PublicationError, current_release, encoded_json
from app.modules.catalog.published_snapshot import ORIGINAL_MANIFEST, build_rerender_plan
from app.modules.catalog.publication_verification import OnlineVerificationError, verify_response


def has_publication(row: dict) -> bool:
    return row["published_at"] is not None or row["publication_id"] is not None


def model_qr_sample_ids(rows: list[dict]) -> set[UUID]:
    published = [row for row in rows if has_publication(row)]
    if len(published) <= 10:
        return {row["id"] for row in published}
    groups: dict[UUID, list[dict]] = {}
    for row in published:
        groups.setdefault(row["brand_id"], []).append(row)
    samples = set()
    for group in groups.values():
        first = group[0]
        samples.add(first["id"])
        if len(group) > 1:
            second = next((row for row in group[1:] if row["model_id"] != first["model_id"]), group[1])
            samples.add(second["id"])
    return samples


def publication_identity(row: dict) -> dict | None:
    identity = row["published_identity"]
    if (
        row["publication_id"] is None
        or row["published_at"] is None
        or row["published_version"] is None
        or row["release_version"] != str(row["published_version"])
        or row["release_url"] != row["url"]
        or row["release_token"] != row["token"]
        or row["release_brand_code"] != row["brand_code"]
        or not isinstance(identity, dict)
        or any(not isinstance(identity.get(key), str) or not identity[key] for key in ("brand_name", "model"))
    ):
        return None
    return {key: identity[key] for key in ("brand_name", "model")}


def _menu_content(html: bytes) -> bytes:
    head, boundary, body = html.partition(b"</head>")
    if not boundary or b'<main id="content">' not in body or b"</main>" not in body:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    head = re.sub(rb'<style(?: (?:id|class|data-[\w-]+)="[\w-]+")*>[^<]*</style>', b'', head).rstrip()
    body = re.sub(rb'(<div class="wrap footer-inner">)<span>[^<]*</span>', rb'\1', body, count=1)
    body = re.sub(
        rb'<button type="button" class="language" popovertarget="languages"(?: aria-haspopup="dialog")? aria-label="[^"]*">'
        rb'(?:[^<]*|<span>[^<]*</span><span class="language-chevron" aria-hidden="true"></span>)</button>\n?',
        b'', body, count=1,
    )
    return head + boundary + body


def _expected_menu(original: bytes, pages: dict) -> bytes:
    languages = {name[:-5].encode() for name in pages if name != "index.html" and name.endswith(".html")}
    def normalize_language_item(match: re.Match[bytes]) -> bytes:
        code, item = match.group(1), match.group(0)
        if code in languages:
            return item
        item = re.sub(rb'<a\b[^>]*>(.*?)</a>', rb'\1', item, count=1, flags=re.S)
        return re.sub(
            rb'<li data-locale="' + re.escape(code) + rb'"(?: class="[^"]*")?(?: aria-disabled="[^"]*")?>',
            b'<li data-locale="' + code + b'" class="is-disabled" aria-disabled="true">',
            item, count=1,
        )

    original = re.sub(
        rb'<li data-locale="([^"]+)"[^>]*>.*?</li>', normalize_language_item, original, flags=re.S,
    )
    scripts = re.findall(rb'<script>(.*?)</script>', original, re.S)
    for script, updated in zip(scripts, (LANGUAGE_SCRIPT, AUTO_LANGUAGE_SCRIPT), strict=False):
        replacement = updated.encode()
        original = original.replace(b'<script>' + script + b'</script>', b'<script>' + replacement + b'</script>')
        original = original.replace(b64encode(sha256(script).digest()), b64encode(sha256(replacement).digest()))
    return _menu_content(original)


def _served_index(release: Path, pages: dict) -> tuple[int, str]:
    index = release / "index.html"
    digest = pages["index.html"]
    size = index.stat().st_size
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) or size <= 0:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    menu = release / "language-menu" / "index.html"
    if menu.parent.is_symlink() or menu.is_symlink() or index.is_symlink():
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    if not menu.exists():
        return size, digest
    original = index.read_bytes()
    if sha256(original).hexdigest() != digest or not menu.is_file():
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    served = menu.read_bytes()
    if _menu_content(served) != _expected_menu(original, pages):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    return len(served), sha256(served).hexdigest()


def _verify_rerender(row: dict, root: Path, route: ModelQrReleaseRoute, release: Path, raw: bytes) -> None:
    original = release / ORIGINAL_MANIFEST
    approved = row.get("approved_snapshot")
    if original.is_symlink() or not original.is_file() or not isinstance(approved, dict):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    evidence = original.read_bytes()
    if sha256(evidence).hexdigest() != row["manifest_sha256"]:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    before, after = json.loads(evidence), json.loads(raw)
    if (not isinstance(before, dict) or not isinstance(after, dict)
            or not isinstance(before.get("pages"), dict) or not isinstance(after.get("pages"), dict)
            or before["pages"].keys() != after["pages"].keys()
            or {**before, "pages": after["pages"]} != after):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    plan = build_rerender_plan(root, route, release, {**approved, "qr_token": route.token})
    if raw != encoded_json(plan.manifest):
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")


def verify_model_qr_page(
    row: dict, *, publication_root: Path | None, port: int, tls: ssl.SSLContext, deadline: float,
) -> dict:
    if (
        not row["route_allowed"]
        or not production_host(row["host"])
        or row["path"] != f'/battery-info/utopia/m-{row["model_id"].hex}'
        or row["url"] != f'https://{row["host"]}{row["path"]}?qr={row["token"]}'
    ):
        raise PublicationError("QR_PUBLICATION_DOMAIN_UNVERIFIED")
    if publication_root is None or publication_identity(row) is None:
        raise PublicationError("QR_PUBLICATION_MISSING")
    manifest_hash = row["manifest_sha256"]
    if not isinstance(manifest_hash, str) or re.fullmatch(r"[a-f0-9]{64}", manifest_hash) is None:
        raise PublicationError("QR_PUBLICATION_MISSING")
    route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
    try:
        release = current_release(publication_root, route)
        if release is None:
            raise PublicationError("QR_PUBLICATION_MISSING")
        if release.name != row["publication_id"].hex:
            raise PublicationError("QR_SELECTION_CHANGED")
        manifest_bytes = (release / "manifest.json").read_bytes()
        if sha256(manifest_bytes).hexdigest() != manifest_hash:
            _verify_rerender(row, publication_root, route, release, manifest_bytes)
        manifest = json.loads(manifest_bytes)
        if (
            manifest["confirmation_id"] != str(row["publication_id"])
            or manifest["host"] != row["host"]
            or manifest["path"] != row["path"]
        ):
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        size, digest = _served_index(release, manifest["pages"])
    except IdentityInputError as error:
        raise PublicationError("QR_PUBLICATION_DOMAIN_UNVERIFIED") from error
    except OSError as error:
        raise PublicationError("QR_PUBLICATION_MISSING") from error
    except (KeyError, TypeError, ValueError) as error:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH") from error
    resource = {
        "kind": "qr_page", "qr_id": str(row["id"]), "brand_id": str(row["brand_id"]),
        "model_id": str(row["model_id"]), "publication_id": str(row["publication_id"]),
    }
    verify_response(route, route.page_path(), resource, "text/html", size, digest, port=port, tls=tls, deadline=deadline)
    return {"sample_http_status": 200, "page_sha256": digest}


def model_qr_sample_result(
    row: dict, *, publication_root: Path | None, port: int, tls: ssl.SSLContext | None, deadline: float,
) -> dict:
    checked_at = datetime.now(timezone.utc).isoformat()
    try:
        if tls is None:
            raise PublicationError("PUBLICATION_ONLINE_TLS")
        evidence = verify_model_qr_page(row, publication_root=publication_root, port=port, tls=tls, deadline=deadline)
    except PublicationError as error:
        details = error.result if isinstance(error, OnlineVerificationError) else {}
        return {
            "sample_status": "failed", "sample_note": error.code, "online_error": error.code,
            "sample_verified_at": checked_at, "sample_http_status": details.get("http_status"),
        }
    return {"sample_status": "passed", "sample_note": None, "sample_verified_at": checked_at, **evidence}
