"""Column helpers shared by the ported TypeORM entities.

Everything here is portable (SQLite / MySQL / Postgres). MySQL-specific
widths are applied through `with_variant` so the hosted schema shape
(DATETIME(3), MEDIUMTEXT, LONGTEXT) is preserved when pointed at MySQL.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CHAR, DateTime, Text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import mapped_column

# DATETIME(3) on MySQL, plain DateTime elsewhere.
DateTime3 = DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")
# MEDIUMTEXT / LONGTEXT on MySQL, Text elsewhere.
MediumText = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")
LongText = Text().with_variant(mysql.LONGTEXT(), "mysql")


def new_uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return utc_now()


def uuid_pk() -> Any:
    """CHAR(36) primary key, generated in Python (TypeORM @BeforeInsert uuidv4)."""
    return mapped_column("id", CHAR(36), primary_key=True, default=new_uuid)


def created_at_col() -> Any:
    """TypeORM @CreateDateColumn(datetime(3))."""
    return mapped_column("created_at", DateTime3, nullable=False, default=utcnow)


def updated_at_col() -> Any:
    """TypeORM @UpdateDateColumn(datetime(3))."""
    return mapped_column(
        "updated_at", DateTime3, nullable=False, default=utcnow, onupdate=utcnow
    )
