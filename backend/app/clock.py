"""Business dates use the configured calendar, independently of the host clock."""
import os
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def business_timezone() -> ZoneInfo:
    return ZoneInfo(os.getenv("TZ") or "Europe/Warsaw")


def business_now() -> datetime:
    return datetime.now(UTC).astimezone(business_timezone())


def business_today() -> date:
    return business_now().date()
