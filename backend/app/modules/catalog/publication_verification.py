import json
import ssl
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from secrets import token_hex
from shutil import rmtree
from time import monotonic

from app.modules.catalog.publication_store import (
    PublicationError, ReleaseRoute, attachment_name, point_to_release, release_layout,
)


VERIFY_SECONDS = 120
VERIFY_IO_SECONDS = 10
CHUNK_BYTES = 256 * 1024


class OnlineVerificationError(PublicationError):
    def __init__(self, code: str, resource: dict, status: int | None = None):
        super().__init__(code)
        self.result = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "resource": resource,
            "http_status": status,
        }


def verify_response(
    route: ReleaseRoute, path: str, resource: dict, media_type: str, size: int, expected_hash: str,
    *, port: int, tls: ssl.SSLContext, deadline: float, probe_token: str | None = None, headers_only: bool = False,
) -> None:
    def timeout() -> float:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        return min(VERIFY_IO_SECONDS, remaining)

    connection = HTTPSConnection(route.host, port=port, context=tls)
    try:
        connection.timeout = timeout()
        connection.connect()
        transport = connection.sock
        transport.settimeout(timeout())
        request_headers = {
            "Host": route.host, "Accept-Encoding": "identity", "Cache-Control": "no-cache",
            "User-Agent": "pbdmps-publication-verifier", "Connection": "close",
        }
        if probe_token is not None:
            request_headers["X-Pbdmps-Release-Verify"] = probe_token
        connection.request("HEAD" if headers_only else "GET", path, headers=request_headers)
        transport.settimeout(timeout())
        with connection.getresponse() as response:
            if response.status != 200:
                raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", resource, response.status)
            actual_type = response.headers.get_content_type()
            encoding = response.headers.get("Content-Encoding", "identity").lower()
            length = response.headers.get("Content-Length")
            if actual_type != media_type or encoding != "identity" or ((headers_only or length is not None) and length != str(size)):
                raise OnlineVerificationError("PUBLICATION_ONLINE_CONTENT_MISMATCH", resource, response.status)
            cache_control = {
                directive.strip().lower()
                for value in response.headers.get_all("Cache-Control", [])
                for directive in value.split(",")
            }
            if "no-store" not in cache_control:
                raise OnlineVerificationError("PUBLICATION_ONLINE_CACHE_POLICY", resource, response.status)
            if headers_only:
                return
            digest = sha256()
            count = 0
            while count <= size and not response.isclosed():
                transport.settimeout(timeout())
                chunk = response.read1(min(CHUNK_BYTES, size - count + 1))
                if not chunk:
                    break
                count += len(chunk)
                digest.update(chunk)
            if count != size or digest.hexdigest() != expected_hash:
                raise OnlineVerificationError("PUBLICATION_ONLINE_CONTENT_MISMATCH", resource, response.status)
    except ssl.SSLError as error:
        raise OnlineVerificationError("PUBLICATION_ONLINE_TLS", resource) from error
    except TimeoutError as error:
        raise OnlineVerificationError("PUBLICATION_ONLINE_TIMEOUT", resource) from error
    except (OSError, HTTPException) as error:
        raise OnlineVerificationError("PUBLICATION_ONLINE_UNREACHABLE", resource) from error
    finally:
        connection.close()


def verify_release(
    route: ReleaseRoute, release: Path, approved: dict, manifest_hash: str,
    *, port: int = 443, ca_file: Path | None = None, probe_token: str | None = None,
) -> dict:
    try:
        tls = ssl.create_default_context(cafile=str(ca_file) if ca_file else None)
    except OSError as error:
        raise OnlineVerificationError("PUBLICATION_ONLINE_TLS", {"kind": "page"}) from error
    deadline = monotonic() + VERIFY_SECONDS
    manifest_bytes = (release / "manifest.json").read_bytes()
    if sha256(manifest_bytes).hexdigest() != manifest_hash:
        raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
    manifest = json.loads(manifest_bytes)
    layout = release_layout(release)
    probe = {"probe_token": probe_token} if probe_token is not None else {}

    def verify(path: str, resource: dict, media_type: str, size: int, digest: str) -> None:
        verify_response(route, path, resource, media_type, size, digest, port=port, tls=tls, deadline=deadline, **probe)

    pages = {route.page_path(): "index.html"}
    for locale in approved["required_languages"]:
        name = f"{locale}.html"
        if name not in manifest["pages"]:
            if layout == 1 and locale == "en":
                continue
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        pages[route.page_path(locale)] = name
    for path, name in pages.items():
        resource = {"kind": "language", "language": name.removesuffix(".html")} if name != "index.html" else {"kind": "page"}
        verify(path, resource, "text/html", (release / name).stat().st_size, manifest["pages"][name])

    stored = [item for item in approved["attachments"] if not item.get("external_url")]
    for item in stored:
        name = attachment_name(item, Path(item["sha256"]), layout)
        verify(route.file_path(name), {"kind": "attachment", "slot_key": item["slot_key"]},
               item["media_type"], item["byte_size"], item["sha256"])
    if logo_hash := manifest["logo_sha256"]:
        name = f"logo-{logo_hash}.png"
        verify(route.file_path(name), {"kind": "logo"}, "image/png",
               (release / "files" / name).stat().st_size, logo_hash)
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "languages": approved["required_languages"],
        "file_count": len(stored) + int(bool(logo_hash)),
    }


def verify_candidate_release(
    root: Path, route: ReleaseRoute, release: Path, approved: dict, manifest_hash: str,
    *, port: int = 443, ca_file: Path | None = None,
) -> dict:
    token = token_hex(32)
    stage = root / "verification" / token
    stage.mkdir(parents=True, mode=0o755)
    try:
        point_to_release(stage, route, release)
        return verify_release(route, release, approved, manifest_hash, port=port, ca_file=ca_file, probe_token=token)
    finally:
        rmtree(stage)
