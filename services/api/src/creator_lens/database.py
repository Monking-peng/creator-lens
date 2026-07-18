from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from creator_lens.models import Base
from creator_lens.settings import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    if settings.database_url.startswith("sqlite"):
        Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    return create_async_engine(settings.database_url, pool_pre_ping=True)


async def initialize_database(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if engine.dialect.name == "sqlite":
            claim_additions = {
                "original_text": "TEXT",
                "original_excerpt": "TEXT",
                "content_type": "VARCHAR(32)",
                "temporal_status": "VARCHAR(24)",
                "knowledge_value": "FLOAT",
                "review_status": "VARCHAR(24)",
                "review_reason": "TEXT",
                "corrections": "JSON",
                "reviewed_by": "VARCHAR(80)",
                "embedding": "JSON",
                "embedding_model": "VARCHAR(80)",
            }
            await _add_sqlite_columns(connection, "claims", claim_additions)
            await _add_sqlite_columns(
                connection,
                "videos",
                {"retrieval_chunks": "JSON"},
            )
            await _add_sqlite_columns(
                connection,
                "projects",
                {"profile_generated_by": "VARCHAR(24)"},
            )


async def _add_sqlite_columns(connection, table: str, additions: dict[str, str]) -> None:
    rows = await connection.execute(text(f"PRAGMA table_info({table})"))
    existing = {row[1] for row in rows.fetchall()}
    for column, definition in additions.items():
        if column not in existing:
            await connection.execute(
                text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)
