import asyncio
import json
import socket
import sys
from contextlib import closing
from threading import Event, Thread
from urllib.parse import unquote, urlsplit
from uuid import UUID

import httpx
import pytest
import uvicorn

from app.config import ConfigurationError, read_settings
from app.database import Database
from app.main import create_app


ORIGIN = "http://localhost:5173"
ENV = {"DATABASE_URL": "postgresql://app:dummy@127.0.0.1/dev", "CORS_ORIGINS": ORIGIN}


def test_settings_preserve_listener_and_connection_contract():
    config = read_settings(ENV)
    assert (config.host, config.port, config.direct_url) == ("127.0.0.1", 3000, ENV["DATABASE_URL"])
    assert config.publication_review_required
    assert not read_settings({**ENV, "PBDMPS_PUBLICATION_REVIEW_REQUIRED": "0"}).publication_review_required
    assert "dummy" not in repr(config)
    for port in ("1", "65535"):
        assert read_settings({**ENV, "PORT": port}).port == int(port)
    assert read_settings({**ENV, "CORS_ORIGINS": "HTTPS://EXAMPLE.ORG:443/,https://example.org"}).cors_origins == ("https://example.org",)
    assert read_settings({**ENV, "CORS_ORIGINS": "http://[::1]:5173"}).cors_origins == ("http://[::1]:5173",)
    password = "test /%+:@'中"
    config = read_settings({"PBDMPS_DATABASE_PASSWORD": password, "DIRECT_URL": ENV["DATABASE_URL"]})
    assert unquote(urlsplit(config.database_url).password) == password
    assert config.direct_url == ENV["DATABASE_URL"]
    assert read_settings({**ENV, "PBDMPS_DATABASE_PASSWORD": password}).database_url == ENV["DATABASE_URL"]
    old_url = ENV["DATABASE_URL"] + "?schema=public&sslmode=require"
    assert read_settings({"DATABASE_URL": old_url}).database_url == ENV["DATABASE_URL"] + "?sslmode=require"


@pytest.mark.parametrize("entry", [
    {"DATABASE_URL": "mysql://app:private-sentinel@localhost/db"},
    {"DATABASE_URL": "postgresql://app:private-sentinel@localhost/db?invalid_option=private-sentinel"},
    {"DIRECT_URL": "postgresql://app:private-sentinel@localhost/"},
    {"PORT": "0"}, {"PORT": "65536"}, {"PORT": "3000.5"},
    {"PBDMPS_PUBLICATION_REVIEW_REQUIRED": "unknown"},
    {"HOST": "a/b"}, {"CORS_ORIGINS": "*"},
    {"CORS_ORIGINS": "https://name:private-sentinel@example.org"},
    {"CORS_ORIGINS": "https://example.org?token=private-sentinel"},
])
def test_invalid_settings_redact_values(entry):
    with pytest.raises(ConfigurationError) as exception:
        read_settings({**ENV, **entry})
    assert "private-sentinel" not in str(exception.value)


def test_http_contract_over_real_socket(capsys):
    started = Event()
    closed = Event()

    class Probe:
        available = True

        async def open(self):
            started.set()

        async def close(self):
            closed.set()

        async def is_ready(self):
            return self.available

    database = Probe()
    app = create_app(read_settings(ENV), database)
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_config=None))
    with closing(socket.socket()) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        thread = Thread(target=asyncio.run, args=(server.serve(sockets=[listener]),), daemon=True)
        thread.start()
        try:
            assert started.wait(5)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
                live = client.get("/health/live", headers={"Origin": ORIGIN, "X-Request-Id": "untrusted"})
                assert live.status_code == 200
                assert live.json() == {"status": "ok"}
                assert UUID(live.headers["x-request-id"]).version == 4
                assert live.headers["cache-control"] == "no-store"
                assert live.headers["x-content-type-options"] == "nosniff"
                assert live.headers["access-control-allow-origin"] == ORIGIN
                assert live.headers["access-control-allow-credentials"] == "true"
                assert "x-request-id" in live.headers["access-control-expose-headers"].lower()
                ready = client.get("/health/ready")
                assert ready.status_code == 200
                assert ready.json() == {"status": "ready"}
                assert client.head("/health/ready/").status_code == 200
                database.available = False
                failed = client.get("/health/ready")
                assert failed.status_code == 503
                assert failed.json() == {"status": "unavailable"}
                assert failed.headers["cache-control"] == "no-store"
                assert client.get("/health/live").status_code == 200
                database.available = True
                assert client.get("/health/ready").status_code == 200
                assert "access-control-allow-origin" not in client.get("/health/live", headers={"Origin": "https://unlisted.example"}).headers
                preflight = client.options("/health/live", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"})
                assert preflight.status_code == 204
                assert preflight.headers["access-control-allow-origin"] == ORIGIN
                missing = client.get("/missing?token=private-sentinel")
                assert missing.status_code == 404
        finally:
            server.should_exit = True
            thread.join(5)
        assert closed.is_set()
    output = capsys.readouterr().out
    assert "private-sentinel" not in output
    records = [json.loads(line) for line in output.splitlines()]
    assert [(record["status"], record["requestId"]) for record in records] == [
        (503, failed.headers["x-request-id"]), (404, missing.headers["x-request-id"]),
    ]


def test_interrupted_postgres_connection_reports_unready_and_closes():
    async def check():
        connected = asyncio.Event()

        async def drop(reader, writer):
            connected.set()
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(drop, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            database = Database(f"postgresql://test:local@127.0.0.1:{port}/test")
            await database.open()
            try:
                assert not await database.is_ready()
                assert connected.is_set()
            finally:
                await database.close()

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        runner.run(check())
