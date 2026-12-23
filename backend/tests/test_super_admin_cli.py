from uuid import uuid4

import psycopg
import pytest

from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth.super_admin import assign_super_admin
from test_staff_authentication import database_dsn


@pytest.mark.parametrize("username", ["", "a", "admin@example.test", "a" * 65])
def test_super_admin_rejects_invalid_usernames_before_connecting(username):
    with pytest.raises(ValueError, match="用户名"):
        assign_super_admin("invalid", username)


def test_super_admin_requires_an_active_admin(database_dsn):
    with psycopg.connect(database_dsn) as connection:
        connection.execute("""
            INSERT INTO public.app_users (username, display_name, role, status, password_hash, disabled_at)
            VALUES ('editor', '维护专员', 'editor', 'active', 'test', NULL),
                   ('inactive', '已禁用', 'admin', 'disabled', 'test', now())
        """)
    for username in ("unknown", "editor", "inactive"):
        with pytest.raises(ValueError, match="已启用的普通管理员"):
            assign_super_admin(database_dsn, username)
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("SELECT id FROM public.app_users WHERE role = 'super_admin'").fetchone() is None


def test_super_admin_assignment_is_unique_and_revokes_old_credentials(database_dsn):
    user_id = bootstrap_administrator(database_dsn, "owner", "负责人", uuid4().hex[:24])
    second = bootstrap_administrator(database_dsn, "second", "同事", uuid4().hex[:24])
    with psycopg.connect(database_dsn) as connection:
        session_id = connection.execute("""
            INSERT INTO public.user_sessions (user_id, token_digest, auth_version, expires_at)
            VALUES (%s, %s, 1, now() + interval '1 day') RETURNING id
        """, (user_id, bytes(32))).fetchone()[0]
        connection.execute("""
            INSERT INTO public.email_login_challenges
                (user_id, auth_version, email_digest, browser_digest, challenge_digest, code_digest, expires_at)
            VALUES (%s, 1, 'e', 'b', 'c', 'd', now() + interval '1 minute')
        """, (user_id,))
        connection.execute("""
            INSERT INTO public.email_binding_challenges
                (user_id, session_id, target_email, challenge_digest, code_digest, expires_at)
            VALUES (%s, %s, 'test@example.test', 'c', 'd', now() + interval '1 minute')
        """, (user_id, session_id))
        connection.execute("""
            INSERT INTO public.password_reset_challenges
                (user_id, auth_version, email_digest, browser_digest, challenge_digest, code_digest, expires_at)
            VALUES (%s, 1, 'e', 'b', 'c', 'd', now() + interval '1 minute')
        """, (user_id,))

    assert assign_super_admin(database_dsn, " OWNER ") == user_id
    for username in ("second", "owner"):
        with pytest.raises(ValueError, match="已有总管理员"):
            assign_super_admin(database_dsn, username)
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        assert connection.execute("""
            SELECT role, status, auth_version, permissions_version FROM public.app_users WHERE id = %s
        """, (user_id,)).fetchone() == ("super_admin", "active", 2, 2)
        assert connection.execute("""
            SELECT id FROM public.user_sessions WHERE id = %s AND revoked_at IS NOT NULL
        """, (session_id,)).fetchone() == (session_id,)
        assert connection.execute("""
            SELECT user_id FROM public.email_login_challenges
            UNION ALL SELECT user_id FROM public.email_binding_challenges
            UNION ALL SELECT user_id FROM public.password_reset_challenges
        """).fetchall() == []
        assert connection.execute("""
            SELECT actor_kind, changes->'before'->>'role', changes->'after'->>'role'
            FROM public.audit_events WHERE action = 'member_access_update' AND object_id = %s
        """, (str(user_id),)).fetchall() == [("system", "admin", "super_admin")]
        with pytest.raises(psycopg.errors.UniqueViolation):
            connection.execute("UPDATE public.app_users SET role = 'super_admin' WHERE id = %s", (second,))
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("""
                UPDATE public.app_users SET status = 'disabled', disabled_at = now() WHERE id = %s
            """, (user_id,))
