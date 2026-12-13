import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import clock
from app.finance.dates import _month_bounds
from app.identity.router import get_current_user
from app.inbox.models import InboxItem
from app.main import app
from app.work.models import Task
from app.work.schemas import TaskCreate, TaskUpdate


def test_default_period_follows_warsaw_midnight(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 31, 23, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setattr(clock, "datetime", FixedClock)
    assert clock.business_today() == date(2027, 1, 1)
    assert _month_bounds(None, None)[:2] == (1, 2027)


def test_negative_minutes_rejected():
    with pytest.raises(ValidationError):
        TaskCreate(title="Test", estimated_minutes=-1)
    with pytest.raises(ValidationError):
        TaskUpdate(actual_minutes=-1)


@pytest.mark.integration
async def test_page_totals_and_http_updates(db_session, async_client, monkeypatch):
    uid = uuid.uuid4()
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uid))
    db_session.add_all(Task(user_id=uid, title=str(i)) for i in range(600))
    db_session.add_all(InboxItem(user_id=uid, content=str(i)) for i in range(130))
    db_session.add(Task(user_id=uuid.uuid4(), title="Other"))
    await db_session.flush()
    for path, total in [("inbox/items", 130), ("work/tasks", 600)]:
        ids = set()
        for offset in range(0, total, 100):
            page = await async_client.get(f"/api/{path}?offset={offset}")
            assert page.status_code == 200
            assert int(page.headers["x-total-count"]) == total
            ids.update(row["id"] for row in page.json())
        assert len(ids) == total
    for route, payload, field in [
        ("tasks", {"title": "Original"}, "title"),
        ("projects", {"name": "Original"}, "name"),
        ("time-blocks", {"title": "Original", "start_time": "2026-03-01T10:00:00Z",
                         "end_time": "2026-03-01T11:00:00Z"}, "title"),
    ]:
        created = await async_client.post(f"/api/work/{route}", json=payload)
        result = await async_client.patch(
            f"/api/work/{route}/{created.json()['id']}", json={field: "Edited"}
        )
        assert result.status_code == 200
        assert result.json()[field] == "Edited" and result.json()["updated_at"]
    blocks = await async_client.get("/api/work/time-blocks?start_time=2026-03-01T11:00:00Z")
    assert blocks.json() == []


@pytest.mark.integration
async def test_concurrent_conversion_creates_one_task(test_database, monkeypatch):
    import asyncio

    from httpx import ASGITransport, AsyncClient

    uid = uuid.uuid4()
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uid))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        item = await client.post("/api/inbox/items", json={"content": "Concurrent"})
        url = f"/api/inbox/items/{item.json()['id']}"
        responses = await asyncio.gather(
            *(client.post(url + "/process", json={"target_type": "task"}) for _ in range(2))
        )
        assert sorted(response.status_code for response in responses) == [200, 400]
        assert (await client.post(url + "/classify")).status_code == 409
        assert (await client.patch(url, json={"is_processed": False})).status_code == 422
        assert len((await client.get("/api/work/tasks")).json()) == 1
