import socket
import ssl
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import DomainVerificationTargets


DOMAIN_VERIFY_JOB = "brand.domain.verify"
IDENTITY_PATH = "/.well-known/pbdmps-brand"
VERIFY_TIMEOUT = 5


def resolve_domain(host: str) -> set[str]:
    return {
        str(ip_address(address[0]))
        for _, _, _, _, address in socket.getaddrinfo(
            f"{host}.", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
        )
    }


def probe_brand_endpoint(host: str, address: str, brand_code: str, tls: ssl.SSLContext, *, port: int = 443) -> dict:
    peer = ip_address(address)
    family = socket.AF_INET6 if peer.version == 6 else socket.AF_INET
    result = {"address": address, "tls": "failed", "identity": "not_checked"}
    try:
        with socket.socket(family, socket.SOCK_STREAM) as transport:
            transport.settimeout(VERIFY_TIMEOUT)
            transport.connect((address, port))
            with tls.wrap_socket(transport, server_hostname=host) as secured:
                certificate = secured.getpeercert()
                expires_at = datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), timezone.utc)
                result.update(tls="passed", expires_at=expires_at.isoformat())
                with closing(HTTPConnection(host, timeout=VERIFY_TIMEOUT)) as as_http:
                    as_http.sock = secured
                    as_http.request("HEAD", IDENTITY_PATH, headers={
                        "Host": host, "Cache-Control": "no-cache", "Connection": "close",
                    })
                    with as_http.getresponse() as response:
                        result["http_status"] = response.status
                        if response.status != 204:
                            result.update(identity="failed", error="IDENTITY_STATUS")
                        elif (response.getheader("X-PBDMPS-Brand") != brand_code
                              or response.getheader("X-PBDMPS-Host") != host):
                            result.update(identity="failed", error="BRAND_MISMATCH")
                        else:
                            result["identity"] = "passed"
    except ssl.SSLCertVerificationError as error:
        result["error"] = {
            9: "CERTIFICATE_NOT_YET_VALID",
            10: "CERTIFICATE_EXPIRED",
            62: "CERTIFICATE_HOST_MISMATCH",
        }.get(error.verify_code, "CERTIFICATE_UNTRUSTED")
    except ssl.SSLError:
        result["error"] = "TLS_HANDSHAKE_FAILED"
    except TimeoutError:
        result["error"] = "HTTPS_TIMEOUT"
    except (OSError, HTTPException):
        result["error"] = "HTTPS_UNREACHABLE"
    if result.get("error") and result["tls"] == "passed":
        result["identity"] = "failed"
    return result


def check_domain(host: str, brand_code: str, expected: tuple[str, ...] | None) -> dict:
    result = {"dns": "not_checked", "tls": "not_checked", "identity": "not_checked"}
    if not expected:
        return {**result, "error": "TARGET_NOT_CONFIGURED"}
    try:
        addresses = resolve_domain(host)
    except OSError:
        return {**result, "dns": "failed", "error": "DNS_RESOLUTION_FAILED"}
    if not addresses:
        return {**result, "dns": "failed", "error": "DNS_RESOLUTION_FAILED"}
    if not addresses.issubset(expected):
        return {**result, "dns": "failed", "error": "DNS_TARGET_MISMATCH"}
    result["dns"] = "passed"
    tls = ssl.create_default_context()
    probes = [probe_brand_endpoint(host, address, brand_code, tls) for address in sorted(addresses)]
    errors = [probe["error"] for probe in probes if probe.get("error")]
    completed_tls = all(probe["tls"] == "passed" for probe in probes)
    result.update(
        tls="passed" if completed_tls else "failed",
        identity="passed" if not errors else "failed" if completed_tls else "not_checked",
        endpoints=probes,
    )
    if completed_tls:
        result["expires_at"] = min(probe["expires_at"] for probe in probes)
    if errors:
        result["error"] = errors[0]
    return result


def authorized_actor(connection, payload: dict, *, locked: bool = False):
    lock = "FOR SHARE OF u, s" if locked else ""
    return connection.execute(f"""
        SELECT u.id, u.display_name
        FROM public.app_users u
        JOIN public.user_sessions s ON s.user_id = u.id AND s.id = %s
        WHERE u.id = %s AND u.role IN ('admin', 'super_admin') AND u.status = 'active' AND u.auth_version = %s
          AND (u.role = 'super_admin' OR u.page_permissions IS NULL OR 'page.sites' = ANY(u.page_permissions))
          AND s.auth_version = u.auth_version
          AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
        {lock}
    """, (UUID(payload["session_id"]), UUID(payload["actor_id"]), payload["auth_version"])).fetchone()


def run_brand_domain_verification(connection, job_id: UUID, payload: dict, *, targets: DomainVerificationTargets) -> dict:
    domain_id, brand_id = UUID(payload["domain_id"]), UUID(payload["brand_id"])
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT d.host, b.code, b.status
            FROM public.brand_domains d
            JOIN public.brand_workspaces b ON b.id = d.brand_id
            WHERE d.brand_id = %s AND d.id = %s AND d.lock_version = %s AND b.deleted_at IS NULL AND d.state <> 'retired'
        """, (brand_id, domain_id, payload["version"]))
        domain = cursor.fetchone()
    if domain is None or domain["status"] != "active":
        return {"error": "BINDING_CHANGED"}
    if not authorized_actor(connection, payload):
        return {"error": "AUTHORIZATION_CHANGED"}

    expected = targets.get(domain["code"], {}).get(domain["host"])
    result = check_domain(domain["host"], domain["code"], expected)
    checked_at = datetime.now(timezone.utc)
    actor = authorized_actor(connection, payload, locked=True)
    if not actor:
        return {"error": "AUTHORIZATION_CHANGED"}
    error = result.get("error")
    expires_at = datetime.fromisoformat(result["expires_at"]) if result.get("expires_at") else None
    changed = connection.execute("""
        UPDATE public.brand_domains d
        SET state = CASE WHEN %s::text IS NULL THEN 'verified' WHEN %s THEN 'failed' ELSE d.state END,
            active_for_new_routes = d.active_for_new_routes AND NOT %s,
            last_checked_at = %s, last_error = %s, lock_version = d.lock_version + 1,
            dns_verified_at = CASE WHEN %s THEN %s ELSE d.dns_verified_at END,
            tls_verified_at = CASE WHEN %s THEN %s ELSE d.tls_verified_at END,
            tls_expires_at = CASE WHEN %s THEN %s ELSE d.tls_expires_at END
        FROM public.brand_workspaces b
        WHERE d.brand_id = b.id AND b.status = 'active' AND b.deleted_at IS NULL
          AND d.brand_id = %s AND d.id = %s AND d.lock_version = %s
    """, (
        error, bool(expected), bool(expected and error),
        checked_at, error, error is None, checked_at, error is None, checked_at, error is None, expires_at,
        brand_id, domain_id, payload["version"],
    )).rowcount
    if not changed:
        return {"error": "BINDING_CHANGED"}
    connection.execute("""
        INSERT INTO public.audit_events (
            occurred_at, actor_id, actor_kind, actor_snapshot, brand_id, object_kind, object_id,
            action, outcome, changes, correlation_id
        ) VALUES (%s, %s, 'employee', %s, %s, 'brand_domain', %s, 'brand_domain_verify', %s, %s, %s)
    """, (checked_at, *actor, brand_id, str(domain_id), "failure" if error else "success",
          Jsonb({"host": domain["host"], "job_id": str(job_id), "checked_at": checked_at.isoformat(), **result}),
          UUID(payload["request_id"])))
    return {"checked_at": checked_at.isoformat(), **result}
