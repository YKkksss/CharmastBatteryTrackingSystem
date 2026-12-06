import asyncio

from psycopg import Error
from psycopg_pool import AsyncConnectionPool


class Database:
    def __init__(self, database_url: str) -> None:
        self.pool = AsyncConnectionPool(
            database_url,
            name="api",
            min_size=0,
            max_size=4,
            max_idle=30,
            timeout=2,
            open=False,
            kwargs={"application_name": "pbdmps-api", "connect_timeout": 2, "autocommit": True},
        )

    async def open(self) -> None:
        await self.pool.open()

    async def close(self) -> None:
        await self.pool.close()

    async def is_ready(self) -> bool:
        try:
            async with asyncio.timeout(3), self.pool.connection() as connection:
                await connection.execute(
                    "SELECT EXISTS (SELECT deleted_at FROM public.brand_workspaces WHERE updated_at IS NOT NULL), "
                    "EXISTS (SELECT username FROM public.app_users), "
                    "EXISTS (SELECT 1 FROM public.user_sessions), "
                    "EXISTS (SELECT 1 FROM public.brand_domains), "
                    "EXISTS (SELECT logo_file_id FROM public.content_revisions)"
                )
            return True
        except (Error, TimeoutError):
            return False
