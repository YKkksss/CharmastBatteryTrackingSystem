import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from app.modules.catalog import published_snapshot
from app.modules.catalog.publication_store import ModelQrReleaseRoute


pytestmark = pytest.mark.skipif(os.name == "nt", reason="生产环境使用 Linux 符号链接")


def test_rerender_published_release_preserves_activation_and_release_id(tmp_path, monkeypatch):
    host = "service.charmast.test"
    model = "m-" + "a" * 32
    token = "b" * 32
    route = ModelQrReleaseRoute(host, f"/battery-info/{model}", token)
    release_id = uuid4()
    release = route.releases(tmp_path) / release_id.hex
    (release / "files").mkdir(parents=True)
    manifest = {
        "layout_version": 10,
        "confirmation_id": release_id.hex,
        "host": host,
        "path": route.path,
        "pages": {"index.html": "0" * 64},
        "files": {},
        "logo_sha256": None,
    }
    (release / "index.html").write_bytes(b"old")
    (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    active = route.active(tmp_path)
    active.parent.mkdir(parents=True)
    active.symlink_to(release, target_is_directory=True)
    (release / "activation.json").write_bytes(b"keep")
    monkeypatch.setattr(published_snapshot, "render_page", lambda approved, assets, **kwargs: approved["locale"].encode())
    approved = {
        "locale": "en",
        "required_languages": ["en"],
        "attachments": [],
        "translations": {},
        "identity": {"brand_name": "charmast", "model": "T1"},
        "brand_theme": {},
        "basic_info": [],
        "page_content": {"sections": []},
    }
    published_snapshot.rerender_published_release(tmp_path, route, release, approved)
    assert (release / "index.html").read_bytes() == b"en"
    assert (release / "activation.json").read_bytes() == b"keep"
    assert active.resolve() == release.resolve()
    assert json.loads((release / "manifest.json").read_text(encoding="utf-8"))["confirmation_id"] == release_id.hex
