import logging
import ssl
from collections.abc import AsyncGenerator
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

logger = logging.getLogger(__name__)

_db_url = settings.database_url
if _db_url.startswith("postgresql://") or _db_url.startswith("postgres://"):
    _db_url = _db_url.replace("postgresql://", "postgresql+asyncpg://", 1).replace(
        "postgres://", "postgresql+asyncpg://", 1
    )

# asyncpg does not recognise libpq-style query parameters like sslmode and
# channel_binding — strip them so they aren't forwarded to the driver.
_LIBPQ_ONLY_PARAMS = {"sslmode", "channel_binding"}
_parts = urlsplit(_db_url)
_qs = parse_qs(_parts.query)
_filtered = {k: v for k, v in _qs.items() if k not in _LIBPQ_ONLY_PARAMS}
_db_url = urlunsplit(_parts._replace(query=urlencode(_filtered, doseq=True)))

connect_args = {}
_needs_ssl = "neon.tech" in _db_url or "ssl=require" in settings.database_url.lower()
if _needs_ssl:
    ssl_ctx = ssl.create_default_context()
    connect_args["ssl"] = ssl_ctx

engine = create_async_engine(
    _db_url,
    echo=False,
    connect_args=connect_args,
    pool_pre_ping=True,
    pool_recycle=280,
    pool_size=5,
    max_overflow=10,
)

logger.info("DB engine created: pool_pre_ping=True, pool_recycle=280, pool_size=5")

AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            logger.warning("DB session error, rolling back", exc_info=True)
            await session.rollback()
            raise
