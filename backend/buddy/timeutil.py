"""UTC time without the deprecated `datetime.utcnow()` (local addition).

The database columns hold naive UTC datetimes, so this returns the same naive
UTC value `utcnow()` did: an aware "now" with the tzinfo dropped. Mixing aware
values into naive columns would break comparisons, so naive is kept on purpose.
"""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_time(at: datetime) -> datetime:
    """A stored UTC time on this computer's clock. Days ("missed on 25 December", "due today") are the person's days."""
    return at.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
