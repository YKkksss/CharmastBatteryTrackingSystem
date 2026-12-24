import json
from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.modules.catalog import published_snapshot
from app.modules.catalog.publication_store import ModelQrReleaseRoute, PublicationError, encoded_json
from test_publication_page import approved_page


@pytest.fixture
def snapshot(tmp_path_factory, monkeypatch):
    tmp_path = tmp_path_factory.mktemp("qr")
    route = ModelQrReleaseRoute("support.example.co", f"/battery-info/utopia/m-{uuid4().hex}", uuid4().hex)
    release_id = uuid4()
    release = route.releases(tmp_path) / release_id.hex
    (release / "files").mkdir(parents=True)
    manifest = {
        "layout_version": 10,
        "confirmation_id": str(release_id),
        "host": route.host,
        "path": route.path,
        "pages": {"index.html": sha256(b"old").hexdigest()},
        "files": {},
        "logo_sha256": None,
    }
    (release / "index.html").write_bytes(b"old")
    (release / "manifest.json").write_bytes(encoded_json(manifest))
    active = route.active(tmp_path)
    active.parent.mkdir(parents=True)
    try:
        active.symlink_to(release, target_is_directory=True)
    except OSError as error:
        if getattr(error, "winerror", None) != 1314:
            raise
        active = Mock()
        active.is_symlink.return_value = True
        active.resolve.return_value = release.resolve()
        monkeypatch.setattr(ModelQrReleaseRoute, "active", lambda self, root: active)
    (release / "activation.json").write_bytes(b"keep")
    approved = {**approved_page(), "qr_token": route.token, "required_languages": ["en"]}
    return tmp_path, route, release, approved


@pytest.mark.parametrize("legacy", [True, False])
def test_rerender_published_release_preserves_activation_and_release_id(snapshot, legacy):
    root, route, release, approved = snapshot
    menu = release / "language-menu"
    if legacy:
        menu.mkdir()
        for name in ("index.html", "en.html", "hr.html"):
            (menu / name).write_bytes(b"missing styles")
    published_snapshot.build_rerender_plan(*snapshot)
    assert menu.exists() == legacy
    published_snapshot.rerender_published_release(*snapshot)
    assert not menu.exists()
    manifest = json.loads((release / "manifest.json").read_bytes())
    assert set(manifest["pages"]) == {"index.html", "en.html"}
    for name, digest in manifest["pages"].items():
        page = (release / name).read_bytes()
        assert sha256(page).hexdigest() == digest
        assert b"<style>" in page and b'popovertarget="languages"' in page
        assert b'<li data-locale="hr" class="is-disabled" aria-disabled="true">' in page
        assert b'lang=hr"' not in page
    assert (release / "activation.json").read_bytes() == b"keep"
    assert route.active(root).resolve() == release.resolve()
    assert manifest["confirmation_id"].replace("-", "") == release.name


@pytest.mark.parametrize("missing", [b"<style>", b'<button type="button" class="language"'])
def test_incomplete_html_is_rejected_before_write(snapshot, monkeypatch, missing):
    _, _, release, _ = snapshot
    render = published_snapshot.render_page
    monkeypatch.setattr(published_snapshot, "render_page", lambda *a, **kw: render(*a, **kw).replace(missing, b""))
    with pytest.raises(PublicationError, match="PUBLICATION_RELEASE_MISMATCH"):
        published_snapshot.rerender_published_release(*snapshot)
    assert (release / "index.html").read_bytes() == b"old"


def test_failed_sync_restores_override_and_original(snapshot, monkeypatch):
    _, _, release, _ = snapshot
    menu = release / "language-menu"
    menu.mkdir()
    (menu / "index.html").write_bytes(b"previous")
    monkeypatch.setattr(published_snapshot, "fsync_parents", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        published_snapshot.rerender_published_release(*snapshot)
    assert (menu / "index.html").read_bytes() == b"previous"
    assert (release / "index.html").read_bytes() == b"old"
    assert not (release / "en.html").exists()
