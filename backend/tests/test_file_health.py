import json
from contextlib import nullcontext
from hashlib import sha256
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import psycopg

from app.config import FileMonitorSettings, read_file_monitor_settings
from app.modules.catalog.publication_store import encoded_json
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.modules.files import health
from app.worker import enqueue_job
from test_staff_authentication import database_dsn


def test_file_health_reports_public_attachment_failure_without_downloading_archive(monkeypatch, tmp_path):
    release_id = uuid4()
    release = tmp_path / release_id.hex
    attachments = release / "files"
    attachments.mkdir(parents=True)
    model_id, token = uuid4().hex, uuid4().hex
    target = {"host": "scan.example.test", "path": f"/battery-info/utopia/m-{model_id}", "kind": "model_qr",
              "token": token, "object_id": uuid4(), "release_id": release_id, "manifest_hash": None}
    page = b"published page"
    (release / "index.html").write_bytes(page)
    (attachments / "report.pdf").write_bytes(b"pdf")
    (release / "manifest.json").write_bytes(encoded_json({
        "host": target["host"], "path": target["path"], "confirmation_id": str(release_id),
        "pages": {"index.html": sha256(page).hexdigest()}, "files": {"report.pdf": sha256(b"pdf").hexdigest()},
    }))
    calls = []

    def verify(route, path, resource, _media_type, _size, _digest, **options):
        assert route.host == target["host"]
        calls.append((path, options.get("headers_only", False)))
        if resource["kind"] == "attachment":
            raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", resource, 404)

    monkeypatch.setattr(health, "current_release", lambda *_: release)
    monkeypatch.setattr(health, "verify_response", verify)
    result = health.check_sample(target, tmp_path, port=443, tls=None, deadline=monotonic() + 3)
    assert result["error"] == "PUBLICATION_ONLINE_HTTP_STATUS" and result["http_status"] == 404
    assert calls == [(target["path"] + f"?qr={token}", False),
                     (target["path"] + f"/qr-files/report.pdf?qr={token}", True)]


def test_file_health_records_capacity_transitions_and_queues_notifications(database_dsn, tmp_path):
    assert read_file_monitor_settings({}).interval_seconds == 0
    settings = FileMonitorSettings(60, 85, "https://company.example.test/events")
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert health.published_file_samples(connection) == []
        raw = sha256(b"report").digest()
        connection.execute("""
            INSERT INTO public.file_blobs (sha256, byte_size, media_type, storage_key)
            VALUES (%s, 90, 'application/pdf', %s)
        """, (raw, f"blobs/{raw.hex()[:2]}/{raw.hex()}"))
        for _ in range(2):
            health.check_file_health(connection, tmp_path, 100, settings, port=443, ca_file=None, enqueue=enqueue_job)
        connection.execute("DELETE FROM public.file_blobs")
        health.check_file_health(connection, tmp_path, 100, settings, port=443, ca_file=None, enqueue=enqueue_job)
        rows = connection.execute("""
            SELECT outcome, changes->>'used_bytes' FROM public.audit_events
            WHERE action = 'file_capacity_alert' ORDER BY occurred_at
        """).fetchall()
        assert rows == [("failure", "90"), ("success", "0")]
        queued = connection.execute("""
            SELECT state, payload->>'outcome' FROM public.background_jobs
            WHERE kind = %s ORDER BY created_at
        """, (health.NOTIFICATION_JOB,)).fetchall()
        assert queued == [("queued", "failure"), ("queued", "success")]


def test_file_health_posts_notification_to_configured_https_endpoint(monkeypatch):
    operations = []

    class MockConnection:
        def __init__(self, host, *, port, timeout):
            operations.append((host, port, timeout))

        def request(self, method, path, body, *, headers):
            operations.append((method, path, json.loads(body), headers["Idempotency-Key"]))

        def getresponse(self):
            return nullcontext(SimpleNamespace(status=204))

        def close(self):
            operations.append("closed")

    monkeypatch.setattr(health, "HTTPSConnection", MockConnection)
    event_id = str(uuid4())
    payload = {"event_id": event_id, "outcome": "failure"}
    assert health.deliver_file_health(None, uuid4(), payload, webhook="https://company.example.test:8443/receive") == {
        "status": "sent",
    }
    assert operations == [("company.example.test", 8443, 5), ("POST", "/receive", payload, event_id), "closed"]
