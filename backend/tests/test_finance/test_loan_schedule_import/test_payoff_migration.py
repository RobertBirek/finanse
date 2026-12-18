from uuid import uuid4

import pytest


@pytest.mark.migration
async def test_payoff_roundtrip_and_guard(owned_migration_database):
    db = owned_migration_database
    await db.migrate("upgrade", "89d13a760bec")
    await db.migrate("upgrade", "2a683c1d9e47")
    assert await db.connection.fetchval("SELECT count(*) FROM payoff_targets") == 0
    await db.migrate("downgrade", "89d13a760bec")
    assert await db.connection.fetchval("SELECT to_regclass('payoff_plans')") is None
    await db.migrate("upgrade", "2a683c1d9e47")
    plan = uuid4()
    await db.connection.execute(
        "INSERT INTO payoff_plans(id,user_id,request_id,fingerprint,strategy,start_month,version) "
        "VALUES ($1,$2,$3,$4,'avalanche','2026-12-01',1)",
        plan,
        uuid4(),
        uuid4(),
        "a" * 64,
    )
    with pytest.raises(RuntimeError, match="Zachowaj plany"):
        await db.migrate("downgrade", "89d13a760bec")
    assert await db.connection.fetchval("SELECT id FROM payoff_plans") == plan
