import http.client
import json
import re
import runpy
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import psycopg
import pytest

from app import config
from app.modules.files import health


@pytest.mark.parametrize("status", [404, 200, 302, 500, None])
def test_sweep_checks_candidate_per_host_and_route(monkeypatch, capsys, status):
    item = {"host": "brand.example", "kind": "model_qr", "path": "/battery-info/utopia/m-" + "a" * 32, "token": "b" * 32}
    targets = [
        dict(item, object_id="failed"),
        dict(item, object_id="first"),
        dict(item, object_id="second"),
        dict(item, object_id="other", host="other.example"),
        dict(item, object_id="batch", kind="batch", path="/battery-info/aaaaaaaaaaaa/bbbbbbbbbbbb"),
    ]
    client = MagicMock()
    if status is None:
        client.getresponse.side_effect = TimeoutError()
    else:
        client.getresponse.return_value.__enter__.return_value.status = status
    monkeypatch.setattr(http.client, "HTTPSConnection", lambda *args, **kwargs: client)
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(database_url="", publication_root=None))
    monkeypatch.setattr(psycopg, "connect", MagicMock())
    monkeypatch.setattr(health, "published_file_samples", lambda *args, **kwargs: targets)
    monkeypatch.setattr(health, "check_sample", MagicMock(side_effect=[{"error": "offline"}] + [{"checked_files": 1}] * 4))
    monkeypatch.setattr(time, "sleep", lambda n: None)
    monkeypatch.setattr(sys, "argv", ["probe.py", "full"])
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "docker/monitor/probe.py"))
    requests = client.request.call_args_list
    assert client.close.call_count == len(requests) == 3
    assert requests[0].args == ("GET", item["path"] + "?qr=" + item["token"])
    assert requests[-1].args == ("GET", targets[-1]["path"])
    tokens = {call.kwargs["headers"]["X-Pbdmps-Release-Verify"] for call in requests}
    assert len(tokens) == 3 and all(re.fullmatch("[a-f0-9]{64}", token) for token in tokens)
    errors = ["failed"]
    if status != 404:
        errors.extend(["candidate:first", "candidate:other", "candidate:batch"])
    assert json.loads(capsys.readouterr().out) == {"pages": 5, "files": 4, "errors": errors}
