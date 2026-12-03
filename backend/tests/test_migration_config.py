from urllib.parse import unquote, urlsplit

from app import config, migrate


def test_migration_cli_accepts_only_direct_url_without_http_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "__file__", str(tmp_path / "app" / "config.py"))
    monkeypatch.setenv("DIRECT_URL", "postgresql://migration@localhost/dedicated?schema=public")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PBDMPS_DATABASE_PASSWORD", raising=False)
    monkeypatch.setenv("PORT", "invalid")
    monkeypatch.setenv("HOST", "invalid/host")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    connections = []

    def record_migration(url):
        connections.append(url)
        return []

    monkeypatch.setattr(migrate, "migrate", record_migration)
    assert migrate.main() == 0
    assert connections == ["postgresql://migration@localhost/dedicated"]


def test_migration_url_precedence_and_compose_password(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "__file__", str(tmp_path / "app" / "config.py"))
    for key in ("DIRECT_URL", "DATABASE_URL", "PBDMPS_DATABASE_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / ".env"
    file_url = "postgresql://app@localhost/from_file"
    direct_url = "postgresql://migration@localhost/direct"
    env_file.write_text(f"DATABASE_URL={file_url}\nDIRECT_URL={direct_url}\n", encoding="utf-8")
    assert config.get_migration_url() == direct_url
    override_url = "postgresql://migration@localhost/overridden"
    monkeypatch.setenv("DIRECT_URL", override_url)
    monkeypatch.setenv("DATABASE_URL", "invalid")
    assert config.get_migration_url() == override_url
    monkeypatch.delenv("DIRECT_URL")
    monkeypatch.delenv("DATABASE_URL")
    env_file.write_text(f"DATABASE_URL={file_url}\n", encoding="utf-8")
    assert config.get_migration_url() == file_url
    monkeypatch.setenv("PBDMPS_DATABASE_PASSWORD", "test /+@x")
    container_url = urlsplit(config.get_migration_url())
    assert (container_url.hostname, unquote(container_url.password)) == ("db", "test /+@x")
