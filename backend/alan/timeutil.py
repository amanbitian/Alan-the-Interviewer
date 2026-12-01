"""UTC time without the deprecated `datetime.utcnow()` (local addition).

The database columns hold naive UTC datetimes, so this returns the same naive
UTC value `utcnow()` did: an aware "now" with the tzinfo dropped. Mixing aware
values into naive columns would break comparisons, so naive is kept on purpose.
"""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
