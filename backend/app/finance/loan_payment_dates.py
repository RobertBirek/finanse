"""Calendar for suggestions only. Never change a contractual due date."""

from datetime import date, timedelta
from functools import cache


@cache
def _easter(year: int) -> date:
    """Gregorian Easter, Meeus/Jones/Butcher algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_value = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_value) // 451
    month, day = divmod(h + l_value - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _closed(day: date) -> bool:
    # Polish recurring holidays, Dz.U. 2025 poz. 296. Sundays include Pentecost.
    md = day.month, day.day
    return (
        day.weekday() >= 5
        or md in {(1, 1), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 25), (12, 26)}
        or (md == (1, 6) and day.year >= 2011)
        or (md == (12, 24) and day.year >= 2025)
        or (day - _easter(day.year)).days in (1, 60)
    )


def payment_dates(due: date) -> set[date]:
    days = {due}
    for step in (timedelta(days=-1), timedelta(days=1)):
        day = due
        while _closed(day) and date.min < day < date.max:
            day += step
            days.add(day)
    return days
