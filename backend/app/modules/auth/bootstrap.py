import argparse
import os
import sys
from getpass import GetPassWarning, getpass
from unicodedata import category
from uuid import UUID, uuid4
from warnings import catch_warnings, simplefilter

import psycopg

from app.config import get_settings
from app.modules.auth.repository import AUDIT_SQL
from app.modules.auth.security import hash_password, normalize_username


def bootstrap_administrator(dsn: str, username: str, display_name: str, password: str) -> UUID:
    username = normalize_username(username)
    display_name = display_name.strip()
    if (
        not 1 <= len(display_name) <= 100
        or any(category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for character in display_name)
    ):
        raise ValueError("显示名称须为 1 至 100 个可见字符。")
    password_hash = hash_password(password)

    with psycopg.connect(dsn, connect_timeout=5, application_name="pbdmps-bootstrap") as connection:
        result = connection.execute("""
            INSERT INTO public.app_users (username, display_name, role, status, password_hash)
            VALUES (%s, %s, 'admin', 'active', %s)
            ON CONFLICT (username) DO NOTHING
            RETURNING id
        """, (username, display_name, password_hash))
        row = result.fetchone()
        if row is None:
            raise ValueError("员工账号已存在，开户命令不会覆盖现有账号。")
        user_id = row[0]
        connection.execute(
            AUDIT_SQL,
            (None, "system", "部署开户命令", "app_user", str(user_id), "bootstrap_admin", "success", uuid4()),
        )
        return user_id


def read_initial_password() -> str:
    provided = os.environ.get("PBDMPS_BOOTSTRAP_PASSWORD")
    if provided is not None:
        return provided
    if not sys.stdin.isatty():
        raise ValueError("非交互环境需要注入 PBDMPS_BOOTSTRAP_PASSWORD。")
    try:
        with catch_warnings():
            simplefilter("error", GetPassWarning)
            password = getpass("请输入新管理员密码：")
            confirmed = getpass("请再次输入密码：")
    except (EOFError, GetPassWarning):
        raise ValueError("无法安全读取密码，请在交互终端运行或注入环境变量。") from None
    if password != confirmed:
        raise ValueError("两次输入的密码不一致。")
    return password


def main() -> int:
    parser = argparse.ArgumentParser(description="通过受控部署命令开户员工管理员。")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", required=True)
    arguments = parser.parse_args()
    try:
        user_id = bootstrap_administrator(
            get_settings().database_url, arguments.username, arguments.display_name, read_initial_password(),
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"开户失败，请检查数据库连接和迁移（{error.sqlstate or type(error).__name__}）。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    print(f"管理员已开户。员工编号 {user_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
