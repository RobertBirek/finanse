"""Recognize the destination field in outgoing Velo account transfers."""

import hashlib
import re
from typing import cast

from app.finance.imports.contracts import StatementRow

_ACCOUNT = re.compile(
    r"^Przelew wychodzący zewnętrzny Na rachunek: (?:PL ?)?"
    r"([0-9]{2}(?: [0-9]{4}){6}|[0-9]{26})(?= |$)"
)


def recipient_key(layout: str | None, row: StatementRow) -> str | None:
    if layout != "velo-account-pdf-v1" or row.state != "posted" or row.amount >= 0:
        return None
    lines = row.raw.get("description_lines")
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        return None
    description = " ".join(" ".join(cast(list[str], lines)).split())
    match = _ACCOUNT.match(description)
    if not match or description.count("Na rachunek:") != 1:
        return None
    nrb = match[1].replace(" ", "")
    if int(nrb[2:] + "2521" + nrb[:2]) % 97 != 1:
        return None
    return hashlib.sha256(("PL" + nrb).encode("ascii")).hexdigest()
