from datetime import date
from uuid import UUID, uuid4

import pytest

from app.finance.loan_schedule_models import LoanScheduleMembership
from app.finance.loan_schemas import LoanInstallmentResponse, OverpaymentOption
from app.finance.models import LoanAgreement
from app.finance.overpayment_options import schedule_options

TODAY = date(2026, 12, 31)


def imported_plan() -> tuple[
    LoanAgreement, list[LoanInstallmentResponse], dict[UUID, LoanScheduleMembership]
]:
    loan = LoanAgreement(
        id=uuid4(), user_id=uuid4(), is_active=True, active_schedule_revision_id=uuid4()
    )
    items, sources = [], {}
    for number, (due, principal, balance) in enumerate(
        [(TODAY, 10000, 20203), (date(2027, 1, 31), 10100, 10103), (date(2027, 2, 28), 10103, 0)],
        start=10,
    ):
        item = LoanInstallmentResponse(
            id=uuid4(),
            number=number,
            due_date=due,
            principal_pln=principal,
            interest_pln=120,
            fees_pln=10,
            total_pln=principal + 130,
            paid_pln=0,
            remaining_pln=principal + 130,
            payment_status="unpaid",
            payments=[],
        )
        items.append(item)
        sources[item.id] = LoanScheduleMembership(
            loan_id=loan.id,
            user_id=loan.user_id,
            installment_id=item.id,
            revision_id=loan.active_schedule_revision_id,
            source_row_id=uuid4(),
            bank_number=number,
            due_date=due,
            principal_pln=principal,
            balance_after_pln=balance,
        )
    return loan, items, sources


def test_suggests_only_projected_principal_after_selected_payment() -> None:
    loan, items, sources = imported_plan()
    options = schedule_options(loan, items, sources, TODAY)
    assert options == [
        OverpaymentOption(due_date=TODAY, bank_number=10, principal_pln=20203, months=2),
        OverpaymentOption(
            due_date=date(2027, 1, 31), bank_number=11, principal_pln=10103, months=1
        ),
    ]
    items[0].payment_status = "paid"
    assert schedule_options(loan, items, sources, TODAY) == options
    assert schedule_options(loan, items, sources, date(2027, 1, 1)) == options[1:]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("loan_id", uuid4()),
        ("user_id", uuid4()),
        ("revision_id", uuid4()),
        ("bank_number", None),
        ("bank_number", 13),
        ("source_row_id", None),
        ("balance_after_pln", None),
        ("balance_after_pln", 100),
        ("principal_pln", 200),
        ("due_date", date(2027, 1, 1)),
    ],
)
def test_untrusted_or_incomplete_rows(field: str, value: object) -> None:
    loan, items, sources = imported_plan()
    setattr(sources[items[1].id], field, value)
    assert not schedule_options(loan, items, sources, TODAY)


def test_partial_payment_archive_and_calendar_gap() -> None:
    loan, items, sources = imported_plan()
    items[0].payment_status = "partial"
    assert not schedule_options(loan, items, sources, TODAY)
    items[0].payment_status = "unpaid"
    loan.is_active = False
    assert not schedule_options(loan, items, sources, TODAY)
    loan.is_active = True
    items[-1].due_date = sources[items[-1].id].due_date = date(2027, 3, 1)
    assert not schedule_options(loan, items, sources, TODAY)
