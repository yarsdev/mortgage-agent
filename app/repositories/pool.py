import asyncio

from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)


class Database:
    def __init__(self, settings: Settings) -> None:
        self._pool = AsyncConnectionPool(
            conninfo=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            timeout=settings.db_pool_timeout_s,
            open=False,
            kwargs={"autocommit": True},
        )

    @property
    def pool(self) -> AsyncConnectionPool:
        return self._pool

    async def open(self) -> None:
        # Не блокируем старт приложения на подключении к БД: её состояние покажет readiness.
        await self._pool.open(wait=False)

    async def close(self) -> None:
        await self._pool.close()

    async def ping(self, timeout: float) -> bool:
        try:
            async with asyncio.timeout(timeout):
                async with self._pool.connection(timeout=timeout) as connection:
                    await connection.execute("SELECT 1")
        except Exception as exc:
            log.warning("database_readiness_failed", error=repr(exc))
            return False
        return True
