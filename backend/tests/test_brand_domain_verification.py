import ssl
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from uuid import uuid4

import psycopg
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.config import ConfigurationError, read_domain_verification_targets
from app.modules.catalog import brand_domain_verification as verifier
from app.worker import run_one
from test_brand_configuration import brand_client
from test_staff_authentication import database_dsn, run


def test_domain_verification_targets_reject_private_or_nonproduction_hosts():
    for value in (
        '{"charmast":{"service.charmast.test":["8.8.8.8"]}}',
        '{"charmast":{"service.charmast.com":["127.0.0.1"]}}',
    ):
        with pytest.raises(ConfigurationError):
            read_domain_verification_targets(value)


def test_domain_check_requires_configured_dns_target(monkeypatch):
    monkeypatch.setattr(verifier, "resolve_domain", lambda _host: {"203.0.113.10"})
    assert verifier.check_domain("service.example.com", "charmast", None) == {
        "dns": "not_checked", "tls": "not_checked", "identity": "not_checked",
        "error": "TARGET_NOT_CONFIGURED",
    }


def test_domain_check_rejects_dns_outside_allowlist(monkeypatch):
    monkeypatch.setattr(verifier, "resolve_domain", lambda _host: {"203.0.113.10"})
    result = verifier.check_domain("service.example.com", "charmast", ("198.51.100.20",))
    assert result["dns"] == "failed"
    assert result["error"] == "DNS_TARGET_MISMATCH"


class LocalBrandEndpoint(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(204 if self.path == verifier.IDENTITY_PATH else 404)
        self.send_header("X-PBDMPS-Brand", "charmast")
        self.send_header("X-PBDMPS-Host", self.headers["Host"])
        self.end_headers()

    def log_request(self, code="-", size="-"):
        pass


def local_certificate(tmp_path, domain, expires, *, expired=False):
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    today = datetime.now(timezone.utc)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Local brand CA")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domain)])
    ca = (
        x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(today - timedelta(days=30)).not_valid_after(today + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder().subject_name(leaf_name).issuer_name(ca_name)
        .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(today - timedelta(days=10))
        .not_valid_after(today + timedelta(days=-1 if expired else expires))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    cert_path = tmp_path / "chain.pem"
    key_path = tmp_path / "leaf.pem"
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert_path, key_path)
    client_context = ssl.create_default_context(cadata=ca.public_bytes(serialization.Encoding.PEM).decode("ascii"))
    return server_context, client_context


@pytest.mark.parametrize(("expired", "brand", "expected"), (
    (False, "charmast", None), (False, "veger", "BRAND_MISMATCH"), (True, "charmast", "CERTIFICATE_EXPIRED"),
))
def test_https_brand_identity_and_certificate(tmp_path, expired, brand, expected):
    host = "service.charmast.test"
    server_context, client_context = local_certificate(tmp_path, host, 7, expired=expired)
    with HTTPServer(("127.0.0.1", 0), LocalBrandEndpoint) as server:
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            result = verifier.probe_brand_endpoint(host, "127.0.0.1", brand, client_context, port=server.server_port)
        finally:
            server.shutdown()
            worker.join()
    assert result.get("error") == expected
    assert result["tls"] == ("failed" if expired else "passed")
    if not expired:
        assert result["identity"] == ("failed" if expected else "passed")


def test_domain_routes_and_worker_recheck(database_dsn, monkeypatch):
    source = "domain.integration-acceptance.com"
    target = "203.0.113.10"
    state = {"ip": "203.0.113.20"}
    monkeypatch.setattr(verifier, "resolve_domain", lambda _host: {state["ip"]})
    monkeypatch.setattr(verifier, "probe_brand_endpoint", lambda *_args: {
        "address": target, "tls": "passed", "identity": "passed", "http_status": 204,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
    })
    handlers = {verifier.DOMAIN_VERIFY_JOB: partial(
        verifier.run_brand_domain_verification, targets={"charmast": {source: (target,)}},
    )}

    async def check():
        async with brand_client(database_dsn) as (admin, _):
            page = (await admin.get("/api/v1/brand-domains")).json()["data"]
            assert {item["brand_code"] for item in page["items"]} == {
                "charmast", "veger", "orfeika", "vrurc", "viyisi", "coowisty",
            }
            brand = next(item for item in page["items"] if item["brand_code"] == "charmast")
            wrong_brand = next(item for item in page["items"] if item["brand_code"] == "veger")
            url = f"/api/v1/brands/{brand['brand_id']}/domains"
            body = {"host": source, "platform": "shopify", "official_site_url": "https://example.com"}
            creation = await admin.post(url, json=body, headers={"Idempotency-Key": uuid4().hex})
            assert creation.status_code == 201, creation.json()
            created = creation.json()["data"]
            domain_path = f"{url}/{created['id']}"
            bad_path = f"/api/v1/brands/{wrong_brand['brand_id']}/domains/{created['id']}"
            assert (await admin.get(bad_path)).status_code == 404
            assert (await admin.patch(domain_path, json={"host": "another.example.com"},
                                     headers={"If-Match": creation.headers["etag"]})).status_code == 422
            duplicate = await admin.post(
                f"/api/v1/brands/{wrong_brand['brand_id']}/domains", json=body,
                headers={"Idempotency-Key": uuid4().hex},
            )
            assert duplicate.status_code == 409
            queued = await admin.post(f"{domain_path}/verify", headers={
                "If-Match": creation.headers["etag"], "Idempotency-Key": uuid4().hex,
            })
            assert queued.status_code == 202, queued.json()
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, handlers)
            first = await admin.get(domain_path)
            assert first.json()["data"]["verification_result"]["error"] == "DNS_TARGET_MISMATCH"
            assert first.json()["data"]["state"] == "failed"
            state["ip"] = target
            queued = await admin.post(f"{domain_path}/verify", headers={
                "If-Match": first.headers["etag"], "Idempotency-Key": uuid4().hex,
            })
            assert queued.status_code == 202, queued.json()
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, handlers)
            fixed = await admin.get(domain_path)
            assert fixed.json()["data"]["state"] == "verified"
            assert fixed.json()["data"]["verification_result"]["identity"] == "passed"
            assert len(fixed.json()["data"]["history"]) == 2
            activated = await admin.patch(domain_path, headers={"If-Match": fixed.headers["etag"]},
                                          json={"active_for_new_routes": True})
            assert activated.status_code == 200, activated.json()
            assert activated.json()["data"]["active_for_new_routes"] is True

    run(check())
