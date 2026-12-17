import os
from dataclasses import dataclass
from datetime import timedelta
from ipaddress import ip_address
from logging import getLogger
from pathlib import Path
from typing import Literal

from app.modules.catalog.visit_collection import browser_and_device, country_for, read_country_prefixes


LOGIN_RETENTION = timedelta(days=90)
LoginMethod = Literal["password", "email_code"]
LoginOutcome = Literal["success", "failure"]


def load_login_countries() -> dict:
    path = os.environ.get("PBDMPS_VISIT_COUNTRY_CSV")
    if path:
        try:
            return read_country_prefixes(Path(path))
        except OSError:
            getLogger(__name__).warning("登录地区表暂时不可用，地区将记录为未知")
    return {}


@dataclass(frozen=True, slots=True)
class LoginAttempt:
    account: str
    method: LoginMethod

    async def record(self, connection, request, outcome: LoginOutcome) -> None:
        try:
            address = ip_address(request.client.host) if request.client else None
        except ValueError:
            address = None
        address = getattr(address, "ipv4_mapped", None) or address
        region = country_for(address, request.app.state.login_countries) if address else "unknown"
        browser, device = browser_and_device(request.headers.get("user-agent", "")[:512])
        await connection.execute("""
            INSERT INTO public.staff_login_events (account, method, outcome, ip, region, browser, device)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (self.account, self.method, outcome, address, region, browser, device))


def expire_login_events(connection) -> None:
    connection.execute("DELETE FROM public.staff_login_events WHERE occurred_at < now() - %s", (LOGIN_RETENTION,))
