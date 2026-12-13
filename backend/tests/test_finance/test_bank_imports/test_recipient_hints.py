import uuid

import pytest

from app.finance.entities import create_category
from app.finance.imports.decisions import save_decisions
from app.finance.imports.queries import list_rows
from app.finance.imports.recipient_hints import (
    delete_recipient_hint,
    list_recipient_hints,
    recipient_key,
)
from app.finance.imports.schemas import DecisionUpdate
from app.finance.schemas import CategoryCreate
from tests.test_finance.test_bank_imports.review_fixtures import additional_source, review_case
from tests.test_finance.test_bank_imports.test_contracts import parsed_statement, statement_row


def transfer(digit: int):
    body = f"{digit:024}"
    account = f"{98 - int(body + '252100') % 97:02}{body}"
    lines = ["Przelew wychodzący zewnętrzny Na rachunek:", account, "Przelew środków"]
    return statement_row(
        key=f"transfer-{digit}", description="\n".join(lines), raw={"description_lines": lines}
    )


@pytest.mark.parametrize(
    "lines",
    [
        ["Przelew środków"],
        ["Przelew wychodzący BLIK", "Na rachunek:", "0" * 26],
        ["Przelew wychodzący zewnętrzny Na rachunek:", "0" * 26],
        [*transfer(1).raw["description_lines"], "Na rachunek:"],
    ],
)
def test_ambiguous_or_invalid_recipient_has_no_key(lines):
    assert (
        recipient_key("velo-account-pdf-v1", statement_row(raw={"description_lines": lines}))
        is None
    )


@pytest.mark.integration
async def test_two_recipients_same_title_future_hints_require_separate_opt_in(
    db_session, owner, tmp_path
):
    payload = parsed_statement(layout="velo-account-pdf-v1", rows=[transfer(1), transfer(2)])
    case = await review_case(db_session, owner.id, tmp_path, payload)
    other = await create_category(
        db_session, owner.id, CategoryCreate(name="Other synthetic", type="expense")
    )
    source, _ = await additional_source(db_session, owner.id, case.batch_id, tmp_path, payload)

    async def suggestions():
        page = await list_rows(
            db_session, owner.id, case.batch_id, source_id=source.id, offset=0, limit=10
        )
        assert all(row.can_remember_recipient for row in page.items)
        return [row.recipient_category_id for row in page.items]

    assert await suggestions() == [None, None]
    second = case.decision.model_copy(
        update={"group_id": uuid.uuid4(), "row_ids": [case.rows[1].id], "category_id": other.id}
    )
    await save_decisions(
        db_session,
        owner.id,
        case.batch_id,
        DecisionUpdate(
            expected_version=1,
            decisions=[case.decision.model_copy(update={"remember_recipient": True}), second],
        ),
    )
    assert await suggestions() == [case.category.id, None]
    await save_decisions(
        db_session,
        owner.id,
        case.batch_id,
        DecisionUpdate(
            expected_version=2, decisions=[second.model_copy(update={"remember_recipient": True})]
        ),
    )
    assert await suggestions() == [case.category.id, other.id]

    saved = await list_recipient_hints(db_session, owner.id)
    assert {hint.account_suffix for hint in saved} == {"0001", "0002"}
    assert await list_recipient_hints(db_session, uuid.uuid4()) == []
    hint = next(hint for hint in saved if hint.account_suffix == "0001")
    await delete_recipient_hint(db_session, uuid.uuid4(), hint.id)
    assert await suggestions() == [case.category.id, other.id]
    await delete_recipient_hint(db_session, owner.id, hint.id)
    await delete_recipient_hint(db_session, owner.id, hint.id)
    assert await suggestions() == [None, other.id]
    assert [item.account_suffix for item in await list_recipient_hints(db_session, owner.id)] == [
        "0002"
    ]
