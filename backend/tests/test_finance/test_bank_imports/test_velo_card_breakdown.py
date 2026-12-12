from copy import deepcopy

import pytest
from sqlalchemy import select

from app.finance.imports.contracts import ParsedStatement
from app.finance.imports.models import ImportRevision, ImportSource
from app.finance.imports.parsers.velo_card import parse_velo_card
from app.finance.imports.velo_card_breakdown import velo_card_breakdown
from tests.test_finance.test_account_currency import client_for
from tests.test_finance.test_bank_imports.factories import ledger_snapshot, ready_statement
from tests.test_finance.test_bank_imports.test_velo_card import CARD, COLUMNS, HEADER, source

PLAN = (
    "Uruchomienie Planu Spłat Ratalnych 2026.03.09 "
    "12 000,00 PLN 11 257,81 PLN 17 10,99 %\n„Komfort”\n"
)
PRINCIPAL = (
    "Plan Spłat Ratalnych „Komfort”\nna kwotę -742,19 PLN - Część kapitałowa raty Planu Spłat\n"
    "Ratalnych „Komfort”\n-742,19\n"
)
INTEREST = (
    "Plan Spłat Ratalnych „Komfort”\nna kwotę -27,54 PLN - Część odsetkowa raty Planu Spłat Ratalnych\n"
    "„Komfort”\n-27,54\n"
)


def synthetic_statement_text() -> str:
    header = (
        HEADER.replace("2026.01.01 do 2026.01.31", "2026.02.18 do 2026.03.17")
        .replace("2026.02.15", "2026.04.14")
        .replace("920,00", "810,59")
        .replace("50,00 PLN", "794,39 PLN")
        .replace("1 000,00 PLN", "16,20 PLN")
    )
    plan_dates = "2026.03.17\n2026.03.17\n"
    activation = (
        "2026.03.09\n2026.03.09\nPrzelew na Raty\n-12 000,00\n"
        "2026.03.09\n2026.03.09\nPlan Spłat Ratalnych „Komfort”\n"
        "Uruchomienie planu ratalnego\n12 000,00\n"
    )
    return (
        header
        + CARD
        + COLUMNS
        + activation
        + plan_dates
        + PRINCIPAL
        + plan_dates
        + INTEREST
        + plan_dates
        + "ODSETKI OD TRANSAKCJI GOTOWKOWYCH\n-24,66\n"
        + "SZCZEGÓŁY DOTYCZĄCE PLANÓW RATALNYCH\nPozostały kapitał\n"
        + PLAN
        + "Dane planu na koniec okresu.\nData i godzina: 2026.03.17\n"
    )


def synthetic_statement() -> ParsedStatement:
    return parse_velo_card(source(synthetic_statement_text()))


@pytest.mark.parametrize(
    "plan_text",
    [
        PLAN,
        "Uruchomienie Planu Spłat Ratalnych\n„Komfort” 2026.03.09 12 000,00 PLN 11 257,81 PLN 17 10,99 %\n",
    ],
)
def test_breakdown_uses_legacy_saved_text_and_statement_rows(plan_text: str) -> None:
    result = parse_velo_card(
        source(synthetic_statement_text().replace(PLAN, plan_text))
    ).model_dump(mode="json")
    original = deepcopy(result)
    assert result["card_header"]["future_installment_principal_pln"] is None
    breakdown = velo_card_breakdown(result)
    assert breakdown is not None
    assert breakdown.due_date.isoformat() == "2026-04-14"
    assert (breakdown.cycle_debt_pln, breakdown.minimum_pln) == (81059, 79439)
    assert breakdown.installment_original_principal_pln == 1200000
    assert breakdown.future_installment_principal_pln == 1125781
    assert breakdown.komfort_installment.model_dump() == {
        "principal_pln": 74219,
        "interest_pln": 2754,
        "total_pln": 76973,
        "included_in_minimum": True,
    }
    assert not breakdown.unassigned_installment_charges
    assert [(charge.kind, charge.amount_pln) for charge in breakdown.cash_interest_charges] == [
        ("cash_interest", 2466)
    ]
    assert result == original


@pytest.mark.parametrize(
    "case", ["second_plan", "malformed_plan", "different_date", "missing_half"]
)
def test_ambiguous_charge_positions_remain_visible_without_installment_total(case: str) -> None:
    result = synthetic_statement().model_dump(mode="json")
    if case in {"second_plan", "malformed_plan"}:
        result["card_header"]["installment_details_text"].extend(
            (PLAN if case == "second_plan" else "Uruchomienie Planu Spłat Ratalnych").splitlines()
        )
    elif case == "different_date":
        result["rows"][3]["operation_date"] = "2026-03-16"
    else:
        result["rows"].pop(3)
    breakdown = velo_card_breakdown(result)
    assert breakdown is not None and breakdown.komfort_installment is None
    assert [charge.amount_pln for charge in breakdown.unassigned_installment_charges] == (
        [74219] if case == "missing_half" else [74219, 2754]
    )
    assert breakdown.cash_interest_charges[0].amount_pln == 2466
    if case in {"second_plan", "malformed_plan"}:
        assert breakdown.future_installment_principal_pln is None


def test_missing_header_fields_stay_unknown_and_smaller_minimum_is_not_confirmed() -> None:
    result = synthetic_statement().model_dump(mode="json")
    result["card_header"]["minimum_pln"] = 5000
    breakdown = velo_card_breakdown(result)
    assert breakdown is not None and breakdown.komfort_installment is not None
    assert breakdown.komfort_installment.included_in_minimum is False

    result["card_header"] = {"due_date": "bad date", "minimum_pln": True}
    breakdown = velo_card_breakdown(result)
    assert breakdown is not None
    assert breakdown.due_date is breakdown.minimum_pln is breakdown.cycle_debt_pln is None
    assert breakdown.future_installment_principal_pln is None
    assert breakdown.komfort_installment is None
    assert velo_card_breakdown({**result, "layout": "velo_account_v1"}) is None


@pytest.mark.integration
async def test_batch_reads_only_the_owners_active_revision_without_writes(
    db_session, owner, other_owner
) -> None:
    statement = synthetic_statement()
    batch_id = await ready_statement(db_session, owner.id, statement)
    current_source = await db_session.scalar(
        select(ImportSource).where(ImportSource.batch_id == batch_id)
    )
    assert current_source is not None and current_source.current_revision_id is not None
    current = await db_session.get(ImportRevision, current_source.current_revision_id)
    assert current is not None
    candidate_result = deepcopy(current.result)
    candidate_result["card_header"]["minimum_pln"] = 123456
    candidate = ImportRevision(
        user_id=owner.id,
        source_id=current_source.id,
        batch_id=batch_id,
        number=2,
        source_sha256=current.source_sha256,
        result=candidate_result,
        checks=current.checks,
        warnings=["reparse_requires_comparison"],
    )
    db_session.add(candidate)
    await db_session.flush()
    before = await ledger_snapshot(db_session)

    async with client_for(db_session, owner.id) as client:
        response = await client.get(f"/api/finance/imports/{batch_id}")
    assert response.status_code == 200
    response_source = response.json()["sources"][0]
    assert response_source["candidate_revision_id"] == str(candidate.id)
    assert response_source["current_revision_id"] == str(current.id)
    assert response_source["velo_card_breakdown"]["minimum_pln"] == 79439
    assert "installment_details_text" not in response_source["velo_card_breakdown"]
    async with client_for(db_session, other_owner.id) as client:
        response = await client.get(f"/api/finance/imports/{batch_id}")
    assert response.status_code == 404
    await db_session.refresh(current_source)
    assert current_source.current_revision_id == current.id
    assert await ledger_snapshot(db_session) == before


@pytest.mark.integration
async def test_card_plan_observation_is_owner_scoped_read_only_and_uses_current_revision(
    db_session, owner, other_owner
) -> None:
    statement = synthetic_statement()
    batch_id = await ready_statement(db_session, owner.id, statement)
    source_entry = await db_session.scalar(
        select(ImportSource).where(ImportSource.batch_id == batch_id)
    )
    assert source_entry is not None
    current = await db_session.get(ImportRevision, source_entry.current_revision_id)
    assert current is not None and current.result is not None
    candidate_result = deepcopy(current.result)
    candidate_result["card_header"]["installment_details_text"] = []
    db_session.add(
        ImportRevision(
            user_id=owner.id,
            source_id=source_entry.id,
            batch_id=batch_id,
            number=2,
            source_sha256=current.source_sha256,
            result=candidate_result,
            checks=current.checks,
            warnings=["reparse_requires_comparison"],
        )
    )
    await db_session.flush()
    before = await ledger_snapshot(db_session)
    async with client_for(db_session, owner.id) as client:
        response = await client.get("/api/finance/loans/card-statement-plans")
    assert response.status_code == 200
    observed = response.json()
    assert len(observed) == 1 and observed[0]["batch_id"] == str(batch_id)
    assert observed[0]["breakdown"]["installment_original_principal_pln"] == 1200000
    assert observed[0]["breakdown"]["komfort_installment"]["total_pln"] == 76973
    assert "account_reference" not in str(observed)
    async with client_for(db_session, other_owner.id) as client:
        response = await client.get("/api/finance/loans/card-statement-plans")
    assert response.json() == []
    assert await ledger_snapshot(db_session) == before


def test_plan_review_only_selects_activation_and_principal() -> None:
    from app.finance.imports.card_plan_review import observation_dates

    statement = synthetic_statement()
    keys = observation_dates(statement)
    assert [r.amount for r in statement.rows if r.key in keys] == [1200000, -74219]
    activation = next(r for r in statement.rows if r.key in keys and r.amount > 0)
    duplicate = activation.model_copy(update={"key": "other-activation"})
    assert not observation_dates(
        statement.model_copy(update={"rows": [*statement.rows, duplicate]})
    )


@pytest.mark.integration
async def test_card_plan_review_is_idempotent_and_preserves_ledger(
    db_session, owner, other_owner, tmp_path, monkeypatch
) -> None:
    import uuid

    from app.finance import service
    from app.finance.credit_card_schemas import CardConfig, PlanCreate
    from app.finance.credit_cards import create_plan, save_config
    from app.finance.imports.card_plan_review import PlanSelection, confirm_plan_observation
    from app.finance.imports.commit import commit_import
    from app.finance.imports.decisions import save_decisions
    from app.finance.imports.errors import ImportError
    from app.finance.imports.preview import prepare_preview
    from app.finance.imports.schemas import (
        CommitRequest,
        DecisionUpdate,
        ImportDecisionInput,
        PreviewRequest,
    )
    from app.finance.imports.settlement import settlement_preview
    from app.finance.schemas import AccountCreate, PostingCreate, TransactionCreate
    from tests.test_finance.test_credit_cards import config

    db = db_session
    a = await service.create_account(db, owner.id, AccountCreate(name="Card", type="checking"))
    other = await service.create_account(
        db, owner.id, AccountCreate(name="Current", type="checking")
    )
    await save_config(db, owner.id, a.id, CardConfig(**config()))
    s = synthetic_statement()
    from app.documents import service as documents
    from tests.test_finance.test_bank_imports.review_fixtures import review_case

    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    from app.finance.imports.settlement import confirm_settlement
    from app.finance.imports.settlement_schemas import SettlementConfirm, SettlementSelection

    case = await review_case(db, owner.id, tmp_path, s)
    b = case.batch_id
    t = await service.create_transaction(
        db,
        owner.id,
        TransactionCreate(
            description="Payout",
            type="transfer",
            transaction_date="2026-03-09",
            postings=[
                PostingCreate(
                    account_id=a.id,
                    source_amount=1200000,
                    base_amount_pln=1200000,
                    direction="debit",
                ),
                PostingCreate(
                    account_id=other.id,
                    source_amount=1200000,
                    base_amount_pln=1200000,
                    direction="credit",
                ),
            ],
        ),
    )
    plan = await create_plan(
        db,
        owner.id,
        a.id,
        PlanCreate(
            request_id=uuid.uuid4(),
            name="Plan A",
            source_transaction_id=t.id,
            principal_pln=1200000,
            apr="10.99",
            count=18,
            first_due="2026-04-14",
        ),
    )
    view = await settlement_preview(db, owner.id, b, a.id)
    assert not any(row.plan for row in view.rows)
    debit = next(r for r in view.rows if r.amount == -1200000)
    g = uuid.uuid4()
    updated = await save_decisions(
        db,
        owner.id,
        b,
        DecisionUpdate(
            expected_version=view.version,
            decisions=[
                ImportDecisionInput(
                    group_id=g,
                    row_ids=[debit.id],
                    action="link",
                    kind="transfer",
                    account_id=a.id,
                    existing_transaction_id=t.id,
                )
            ],
        ),
    )
    pv = await prepare_preview(
        db,
        owner.id,
        b,
        PreviewRequest(
            expected_version=updated.version,
            group_ids=[g],
            acknowledgements=["opening_gap:" + str(updated.sources[0].id)],
        ),
    )
    await commit_import(
        db,
        owner.id,
        b,
        CommitRequest(preview_id=pv.id, request_hash=pv.request_hash),
        "test-card-payout",
    )
    view = await settlement_preview(db, owner.id, b, a.id)
    charges = [row for row in view.rows if row.status == "create"]
    assert {row.amount for row in charges} == {-2754, -2466}
    await confirm_settlement(
        db,
        owner.id,
        b,
        SettlementConfirm(
            account_id=a.id,
            fingerprint=view.fingerprint,
            confirmed=True,
            selection=[
                SettlementSelection(row_id=r.id, category_id=case.category.id) for r in charges
            ],
            acknowledgements=list({r.acknowledgement for r in charges if r.acknowledgement}),
        ),
        "test-card-costs",
    )
    before = await ledger_snapshot(db)
    for amount in (1200000, -74219):
        view = await settlement_preview(db, owner.id, b, a.id)
        row = next(r for r in view.rows if r.amount == amount)
        assert row.plan and str(row.plan.id) == str(plan["id"])
        data = PlanSelection(
            row_id=row.id, account_id=a.id, plan_id=row.plan.id, expected_version=view.version
        )
        with pytest.raises(ImportError):
            await confirm_plan_observation(db, other_owner.id, b, data)
        result = await confirm_plan_observation(db, owner.id, b, data)
        assert (await confirm_plan_observation(db, owner.id, b, data)).version == result.version
    assert result.unresolved_count == 0 and result.commit_state == "committed"
    view = await settlement_preview(db, owner.id, b, a.id)
    assert sum(r.reason == "card_plan_confirmed" and r.status == "settled" for r in view.rows) == 2
    assert await ledger_snapshot(db) == before
