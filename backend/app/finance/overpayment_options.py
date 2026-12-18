"""Plan balances after future payments, never a statement of current debt."""

import uuid
from datetime import date

from app.config import settings
from app.finance.loan_schedule_models import LoanScheduleMembership
from app.finance.loan_schemas import LoanInstallmentResponse, OverpaymentOption
from app.finance.models import LoanAgreement


def schedule_options(
    loan: LoanAgreement,
    installments: list[LoanInstallmentResponse],
    sources: dict[uuid.UUID, LoanScheduleMembership],
    today: date,
    *,
    include_paid_month: bool = False,
) -> list[OverpaymentOption]:
    revision = loan.active_schedule_revision_id
    if (
        not loan.is_active
        or not revision
        or any(i.payment_status == "partial" for i in installments)
    ):
        return []
    # The detail query orders active installments by due date. Walk back from
    # zero to check every projected balance against all later principal rows.
    start = today.replace(day=1) if include_paid_month else today
    future = [i for i in installments if i.due_date >= start]
    options: list[OverpaymentOption] = []
    remaining = 0
    following: LoanScheduleMembership | None = None
    for months, item in enumerate(reversed(future)):
        source = sources.get(item.id)
        if (
            source is None
            or source.user_id != loan.user_id
            or source.loan_id != loan.id
            or source.revision_id != revision
            or source.source_row_id is None
            or source.bank_number is None
            or source.due_date != item.due_date
            or source.principal_pln != item.principal_pln
            or source.balance_after_pln != remaining
            or (item.payment_status == "paid" and item.due_date > today)
        ):
            return []
        if following is not None:
            current, later = source.due_date, following.due_date
            if (later.year - current.year) * 12 + later.month - current.month != 1:
                return []
            if following.bank_number != source.bank_number + 1:
                return []
            if remaining and months <= settings.LOAN_PREVIEW_MAX_MONTHS:
                options.append(
                    OverpaymentOption(
                        due_date=current,
                        bank_number=source.bank_number,
                        principal_pln=remaining,
                        months=months,
                    )
                )
        remaining += item.principal_pln
        following = source
    return options[::-1]
