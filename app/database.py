import os

from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

load_dotenv()


def _database_url():
    # No default: a missing secret must stop the container, not silently try localhost.
    raw = os.getenv("DATABASE_URL")
    if not raw:
        raise RuntimeError("DATABASE_URL environment variable is not set")

    # .strip(): a secret saved with a trailing newline would otherwise break the URL
    url = make_url(raw.strip())

    # Accept postgresql:// / postgres:// and switch to the async driver
    if url.drivername in ("postgresql", "postgres", "postgresql+psycopg2"):
        url = url.set(drivername="postgresql+asyncpg")

    # asyncpg uses ?ssl=..., not libpq's ?sslmode=... (which would fail at connect time)
    if "sslmode" in url.query:
        mode = url.query["sslmode"]
        url = url.difference_update_query(["sslmode"]).update_query_dict({"ssl": mode})

    return url


DATABASE_URL = _database_url()

engine = create_async_engine(
    DATABASE_URL,
    # Shared Cloud SQL instance: keep each instance small (5 + 5 burst), like the other services
    pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "5")),
    pool_pre_ping=True,       # test a connection before use; drops dead ones
    pool_recycle=300,         # recycle before Cloud Run's ~10 min VPC idle cut
    pool_timeout=10,          # wait max 10 s for a free connection, then error (not hang)
    connect_args={
        "timeout": 10,            # asyncpg: TCP/TLS connect limit
        "command_timeout": 10,    # asyncpg: per-query limit
    },
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
Base = declarative_base()


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session