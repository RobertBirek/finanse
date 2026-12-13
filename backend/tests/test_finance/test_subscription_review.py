from datetime import date

from app.finance.imports.subscription_review import Charge, monthly_series


def series() -> list[Charge]:
    return [
        Charge(day=date(2026, month, 19), amount=amount, statement=month == 11)
        for month, amount in [(9, 9500), (10, 9600), (11, 9900)]
    ]


def test_separate_same_merchant_and_variable_converted_charges() -> None:
    history = series()
    extra = [
        Charge(day=date(2026, 10, 15), amount=4800, statement=False),
        Charge(day=date(2026, 11, 3), amount=4900, statement=True),
    ]
    assert monthly_series(extra + history, date(2026, 12, 22)) == [
        (history, date(2026, 12, 19), "expected")
    ]
    assert monthly_series(history, date(2026, 12, 23))[0][2] == "not_seen"


def test_reject_ambiguity_gaps_and_unverified_history() -> None:
    history = series()
    assert not monthly_series(history + [history[1]], date(2026, 12, 1))
    assert not monthly_series(history[1:], date(2026, 12, 1))
    history[-1].statement = False
    assert not monthly_series(history, date(2026, 12, 1))


def test_calendar_rollover_and_late_double_charge() -> None:
    history = [
        Charge(day=d, amount=100, statement=True)
        for d in [date(2025, 11, 30), date(2025, 12, 31), date(2026, 1, 31)]
    ]
    assert monthly_series(history, date(2026, 2, 1))[0][1] == date(2026, 2, 28)
    late = Charge(day=date(2026, 2, 28), amount=200, statement=True)
    assert monthly_series([*history, late, late], date(2026, 3, 7))[0][2] == "ambiguous"
