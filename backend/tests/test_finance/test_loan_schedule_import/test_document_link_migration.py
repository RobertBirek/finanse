from uuid import uuid4

import pytest


@pytest.mark.migration
async def test_link_migration_roundtrip(owned_migration_database):
    db = owned_migration_database
    await db.migrate("upgrade", "72af304de698")
    await db.migrate("upgrade", "89d13a760bec")
    assert await db.connection.fetchval("SELECT count(*) FROM loan_document_links") == 0
    await db.migrate("downgrade", "72af304de698")
    assert await db.connection.fetchval("SELECT to_regclass('loan_document_links')") is None
    await db.migrate("upgrade", "89d13a760bec")
    owner, payer, debt, loan, doc, link = (uuid4() for _ in range(6))
    conn = db.connection
    await conn.execute(
        "INSERT INTO users(id,email,display_name,password_hash,is_active) "
        "VALUES ($1,'link-migration@example.invalid','Test','synthetic',true)",
        owner,
    )
    for account, kind in [(payer, "checking"), (debt, "credit")]:
        await conn.execute(
            "INSERT INTO accounts(id,user_id,name,type,currency,source,is_active,is_budget_account,opened_at) "
            "VALUES ($1,$2,$3,$4,'PLN','manual',true,true,'2020-01-01')",
            account,
            owner,
            kind,
            kind,
        )
    await conn.execute(
        "INSERT INTO loan_agreements(id,user_id,name,account_id,payment_account_id,is_active) "
        "VALUES($1,$2,'Synthetic loan',$3,$4,true)",
        loan,
        owner,
        debt,
        payer,
    )
    await conn.execute(
        "INSERT INTO documents(id,user_id,filename,original_name,mime_type,size_bytes,sha256_hash,"
        "storage_path,status,processing_method) "
        "VALUES ($1,$2,'x.pdf','x.pdf','application/pdf',10,$3,'synthetic.pdf','done','bank_import')",
        doc,
        owner,
        "a" * 64,
    )
    await conn.execute(
        "INSERT INTO loan_document_links(id,user_id,loan_id,document_id,source_sha256) VALUES ($1,$2,$3,$4,$5)",
        link,
        owner,
        loan,
        doc,
        "a" * 64,
    )
    with pytest.raises(RuntimeError, match="Zachowaj powiązania"):
        await db.migrate("downgrade", "72af304de698")
    assert await conn.fetchval("SELECT id FROM loan_document_links") == link
