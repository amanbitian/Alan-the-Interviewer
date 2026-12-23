"""Minimal stand-in for the TypeORM `Repository<T>` base methods the Buddy
services lean on (findOne / find / save / update / count / delete, and the
`createQueryBuilder().insert().values().orUpdate().execute()` upsert).

Every method takes the SQLAlchemy `Session` as its first argument. Methods do
NOT commit — the caller's unit of work (`buddy.db.db_session()`) does. `save`
flushes so generated defaults (uuid PK, created_at) are populated on return,
matching TypeORM's `save()` contract.
"""
from __future__ import annotations

from typing import Any, ClassVar, Generic, Iterable, Optional, Sequence, TypeVar

from sqlalchemy import UniqueConstraint, and_, delete, func, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

T = TypeVar("T")


class BaseRepository(Generic[T]):
    model: ClassVar[type]

    # ── reads ──────────────────────────────────────────────────────────────
    def get(self, db: Session, pk: Any) -> Optional[T]:
        return db.get(self.model, pk)

    def find_one_by(self, db: Session, *, order_by: Sequence[Any] = (), **filters: Any) -> Optional[T]:
        stmt = select(self.model).filter_by(**filters).order_by(*order_by).limit(1)
        return db.scalars(stmt).first()

    def find_by(self, db: Session, *, order_by: Sequence[Any] = (), **filters: Any) -> list[T]:
        stmt = select(self.model).filter_by(**filters).order_by(*order_by)
        return list(db.scalars(stmt).all())

    def count_by(self, db: Session, **filters: Any) -> int:
        stmt = select(func.count()).select_from(self.model).filter_by(**filters)
        return int(db.scalar(stmt) or 0)

    # ── writes ─────────────────────────────────────────────────────────────
    def save(self, db: Session, entity: T) -> T:
        db.add(entity)
        db.flush()
        return entity

    def save_all(self, db: Session, entities: Iterable[T]) -> list[T]:
        items = list(entities)
        db.add_all(items)
        db.flush()
        return items

    def update_by(self, db: Session, filters: dict[str, Any], values: dict[str, Any]) -> int:
        """TypeORM `repo.update(criteria, partial)` — bulk UPDATE, no entity load."""
        stmt = (
            update(self.model)
            .filter_by(**filters)
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        return db.execute(stmt).rowcount or 0

    def delete_by(self, db: Session, **filters: Any) -> int:
        stmt = delete(self.model).filter_by(**filters).execution_options(synchronize_session="fetch")
        return db.execute(stmt).rowcount or 0

    # ── upsert ─────────────────────────────────────────────────────────────
    def _unique_key_columns(self) -> list[str]:
        """Column names of the table's (single) declared UniqueConstraint — the
        key MySQL's `ON DUPLICATE KEY UPDATE` reacts to besides the PK."""
        uniques = [c for c in self.model.__table__.constraints if isinstance(c, UniqueConstraint)]
        if len(uniques) != 1:
            raise ValueError(
                f"{self.model.__name__}: expected exactly one UniqueConstraint to upsert on, "
                f"found {len(uniques)} — pass conflict_columns explicitly"
            )
        return [c.name for c in uniques[0].columns]

    def _column_values(self, row: Any) -> dict[str, Any]:
        """Column-name → value for the attributes that were explicitly set on
        an entity (TypeORM inserts `DEFAULT` for `undefined` properties; here
        an unset column is left out so its column default applies)."""
        if isinstance(row, dict):
            return dict(row)
        state = sa_inspect(row)
        values: dict[str, Any] = {}
        for attr in state.mapper.column_attrs:
            if attr.key in state.dict:
                values[attr.columns[0].name] = state.dict[attr.key]
        return values

    def insert_or_update(
        self,
        db: Session,
        rows: Iterable[Any],
        update_columns: Sequence[str],
        conflict_columns: Optional[Sequence[str]] = None,
    ) -> None:
        """TypeORM `repo.createQueryBuilder().insert().values(rows)
        .orUpdate(update_columns).execute()` — insert every row; where a row
        collides with an existing one on the table's unique key, update ONLY
        `update_columns` (DB column names) from the incoming row. The existing
        row keeps its primary key and every column not listed.

        `rows` are entities (or column-name dicts). They are written with a
        Core statement and are NOT attached to the session.

        Dialect-specific, chosen by `db.bind.dialect.name`:
          mysql / mariadb  → `INSERT … ON DUPLICATE KEY UPDATE c = VALUES(c)`
                             (exactly what TypeORM emits upstream)
          sqlite           → `INSERT … ON CONFLICT (<unique key>) DO UPDATE SET c = excluded.c`
          postgresql       → same as sqlite
          anything else    → portable select-then-insert/update per row
        """
        payload = [self._column_values(row) for row in rows]
        if not payload:
            return
        table = self.model.__table__
        update_columns = list(update_columns)
        conflict = list(conflict_columns) if conflict_columns is not None else self._unique_key_columns()
        bind = db.bind if getattr(db, "bind", None) is not None else db.get_bind()
        dialect = bind.dialect.name

        # executemany needs one key set per statement; rows built by the same
        # constructor always share it, but stay correct if they do not.
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for values in payload:
            groups.setdefault(tuple(sorted(values)), []).append(values)

        for group in groups.values():
            if dialect in ("mysql", "mariadb"):
                from sqlalchemy.dialects.mysql import insert as mysql_insert

                stmt = mysql_insert(table)
                stmt = stmt.on_duplicate_key_update({c: stmt.inserted[c] for c in update_columns})
                db.execute(stmt, group)
            elif dialect in ("sqlite", "postgresql"):
                if dialect == "sqlite":
                    from sqlalchemy.dialects.sqlite import insert as dialect_insert
                else:
                    from sqlalchemy.dialects.postgresql import insert as dialect_insert

                stmt = dialect_insert(table)
                stmt = stmt.on_conflict_do_update(
                    index_elements=conflict,
                    set_={c: stmt.excluded[c] for c in update_columns},
                )
                db.execute(stmt, group)
            else:
                for values in group:
                    match = and_(*[table.c[c] == values.get(c) for c in conflict])
                    exists = db.execute(select(func.count()).select_from(table).where(match)).scalar_one()
                    if exists:
                        changes = {c: values[c] for c in update_columns if c in values}
                        if changes:
                            db.execute(update(table).where(match).values(**changes))
                    else:
                        db.execute(table.insert(), [values])
