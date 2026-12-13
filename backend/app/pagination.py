"""List responses retain their array body. Count the same filtered rows as the page."""
from typing import TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


async def fetch_page[T](
    db: AsyncSession, stmt: Select[tuple[T]], limit: int, offset: int, *, totals: dict[str, int] | None
) -> list[T]:
    if totals is None:
        return list(await db.scalars(stmt.limit(limit).offset(offset)))
    result = await db.execute(stmt.add_columns(func.count().over()).limit(limit).offset(offset))
    rows = result.all()
    if rows:
        total = rows[0][1]
    elif offset:
        total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    else:
        total = 0
    totals["total"] = total or 0
    return [row[0] for row in rows]
