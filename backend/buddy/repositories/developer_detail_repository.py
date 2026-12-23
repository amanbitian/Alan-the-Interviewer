"""Port of server/domain/repositories/DeveloperDetail/index.ts — ONLY the method
the Buddy fraud stack reads: `getProfileCountryByUserId` (Location v2's
profile country). The rest of the hosted repository belongs to the wider
Vetting Engine and is not ported.

Like the repositories under `buddy.repositories.buddy`, methods take the
SQLAlchemy `Session` as their first argument and never commit. Passing
`None` runs the read in its own `db_session()` unit of work (TypeORM's
auto-commit repository call).

Local schema note: the hosted query reads `developer_detail.country`,
`developer_detail.country_id` and the `tpm_countries` reference table
(`id`, `code`, `name`). The local `buddy.models.platform.DeveloperDetail`
is a minimal copy of the hosted table and may not carry those columns, and
`tpm_countries` may not be mapped at all. Whatever is absent reads as NULL —
the same shape the hosted LEFT JOIN returns for a developer with no
`country` / `country_id` — so Location v2 degrades to "no profile country"
(PROBLEM_1 cannot fire) instead of failing.
"""
from __future__ import annotations

from typing import Any, Optional, TypedDict

from sqlalchemy import literal, select
from sqlalchemy.orm import Session

from buddy.db import Base, db_session
from buddy.models.platform import DeveloperDetail
from buddy.repositories.buddy._base import BaseRepository


class DeveloperProfileCountry(TypedDict):
    """The two places the platform writes a developer's profile country."""

    #: `developer_detail.country` — the legacy free-text column (full names such as "India").
    country: Optional[str]
    #: `tpm_countries.code` behind `developer_detail.country_id` — ISO-3166 alpha-2, maintained by onboarding.
    countryCode: Optional[str]
    #: `tpm_countries.name` behind `developer_detail.country_id`.
    countryName: Optional[str]


def _column(table: Any, name: str) -> Any:
    """`table.c.<name>`, or None when the local schema does not carry it."""
    return table.c[name] if table is not None and name in table.c else None


def _profile_country_select(d: Any, c: Any, user_id: int) -> Any:
    """The hosted query —

        SELECT d.country AS country, c.code AS countryCode, c.name AS countryName
        FROM developer_detail d LEFT JOIN tpm_countries c ON d.country_id = c.id
        WHERE d.user_id = :userId

    — over whichever of those columns the given tables carry (`c` may be None).
    """
    d_country = _column(d, "country")
    d_country_id = _column(d, "country_id")
    c_id = _column(c, "id")
    # The join needs both of its ends; without them `c.*` is NULL for every row.
    joined = d_country_id is not None and c_id is not None
    c_code = _column(c, "code") if joined else None
    c_name = _column(c, "name") if joined else None

    null = literal(None)
    return (
        select(
            (d_country if d_country is not None else null).label("country"),
            (c_code if c_code is not None else null).label("countryCode"),
            (c_name if c_name is not None else null).label("countryName"),
        )
        .select_from(d.outerjoin(c, d_country_id == c_id) if joined else d)
        .where(d.c.user_id == user_id)
        .limit(1)
    )


class DeveloperDetailRepository(BaseRepository[DeveloperDetail]):
    model = DeveloperDetail

    def get_profile_country_by_user_id(
        self, db: Optional[Session], user_id: int
    ) -> Optional[DeveloperProfileCountry]:
        """The developer's profile country from both columns the platform writes:
        the legacy free-text `country`, and the `country_id` → `tpm_countries`
        reference the onboarding flow maintains (the same join as
        `getDeveloperRegion`). None when there is no `developer_detail` row.
        """
        if db is None:
            with db_session() as session:
                return self.get_profile_country_by_user_id(session, user_id)

        stmt = _profile_country_select(
            DeveloperDetail.__table__, Base.metadata.tables.get("tpm_countries"), user_id
        )
        row = db.execute(stmt).mappings().first()
        if row is None:
            return None
        return {
            "country": row["country"],
            "countryCode": row["countryCode"],
            "countryName": row["countryName"],
        }


def get_profile_country_by_user_id(db: Optional[Session], user_id: int) -> Optional[DeveloperProfileCountry]:
    """Module-level convenience for `DeveloperDetailRepository().get_profile_country_by_user_id`."""
    return DeveloperDetailRepository().get_profile_country_by_user_id(db, user_id)


__all__ = [
    "DeveloperProfileCountry",
    "DeveloperDetailRepository",
    "get_profile_country_by_user_id",
]
