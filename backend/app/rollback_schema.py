"""Fail closed unless the compatibility image sees its reviewed target schema."""

from sqlalchemy import text

from app import database

EXPECTED_REVISION = "f2a3b4c5d6e7"


async def require_rollback_schema() -> None:
    async with database.async_session_factory() as session:
        revisions = (await session.scalars(text("SELECT version_num FROM alembic_version"))).all()
    if list(revisions) != [EXPECTED_REVISION]:
        raise RuntimeError("Compatibility rollback requires the exact reviewed schema")
