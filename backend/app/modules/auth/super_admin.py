import argparse
import sys
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.modules.auth.security import normalize_username


def assign_super_admin(dsn: str, username: str) -> UUID:
    username = normalize_username(username)
    with psycopg.connect(dsn, connect_timeout=5, application_name="pbdmps-super-admin") as connection:
        connection.execute("SELECT pg_advisory_xact_lock(27314427)")
        if connection.execute("SELECT 1 FROM public.app_users WHERE role = 'super_admin'").fetchone():
            raise ValueError("平台已有总管理员，不能重复指定或替换。")
        user = connection.execute("""
            UPDATE public.app_users
            SET role = 'super_admin', auth_version = auth_version + 1,
                permissions_version = permissions_version + 1, updated_at = CURRENT_TIMESTAMP
            WHERE username = %s AND role = 'admin' AND status = 'active'
            RETURNING id
        """, (username,)).fetchone()
        if user is None:
            raise ValueError("请指定已启用的普通管理员用户名。")
        user_id = user[0]
        connection.execute("""
            UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND revoked_at IS NULL
        """, (user_id,))
        connection.execute("DELETE FROM public.email_login_challenges WHERE user_id = %s", (user_id,))
        connection.execute("DELETE FROM public.email_binding_challenges WHERE user_id = %s", (user_id,))
        connection.execute("DELETE FROM public.password_reset_challenges WHERE user_id = %s", (user_id,))
        connection.execute("""
            INSERT INTO public.audit_events
                (actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES ('system', '总管理员指定命令', 'app_user', %s, 'member_access_update', 'success', %s, %s)
        """, (str(user_id), Jsonb({
            "before": {"username": username, "role": "admin", "status": "active"},
            "after": {"username": username, "role": "super_admin", "status": "active"},
        }), uuid4()))
        return user_id


def main() -> int:
    parser = argparse.ArgumentParser(description="一次性将已启用的普通管理员指定为平台总管理员。")
    parser.add_argument("--username", required=True, help="已核实的普通管理员用户名")
    arguments = parser.parse_args()
    try:
        user_id = assign_super_admin(get_settings().database_url, arguments.username)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"指定失败，请检查数据库连接和迁移（{error.sqlstate or type(error).__name__}）。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    print(f"已指定总管理员。员工编号 {user_id}，请重新登录。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
