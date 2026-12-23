"""Private document revisions and durable outputs for the local resume workspace."""
from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col, uuid_pk


class ResumeDocument(Base):
    __tablename__ = "resume_documents"
    __table_args__ = (UniqueConstraint("owner_id", "original_hash"),)

    id: Mapped[str] = uuid_pk()
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    filename: Mapped[str] = mapped_column(String(180))
    original_hash: Mapped[str | None] = mapped_column(String(64))
    original_format: Mapped[str | None] = mapped_column(String(8))
    extraction: Mapped[dict | None] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at = created_at_col()
    updated_at = updated_at_col()


class ResumeVersion(Base):
    __tablename__ = "resume_versions"
    __table_args__ = (UniqueConstraint("document_id", "number"),)

    id: Mapped[str] = uuid_pk()
    document_id: Mapped[str] = mapped_column(ForeignKey("resume_documents.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    provenance: Mapped[dict] = mapped_column(JSON)
    created_at = created_at_col()


class ResumeRun(Base):
    __tablename__ = "resume_runs"
    __table_args__ = (Index("ix_resume_run_document_key", "document_id", "cache_key"),)

    id: Mapped[str] = uuid_pk()
    document_id: Mapped[str] = mapped_column(ForeignKey("resume_documents.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    cache_key: Mapped[str] = mapped_column(String(64))
    settings: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    cancelled: Mapped[bool] = mapped_column(default=False)
    created_at = created_at_col()


class ResumeMarketSnapshot(Base):
    __tablename__ = "resume_market_snapshots"

    id: Mapped[str] = uuid_pk()
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(100))
    data: Mapped[dict] = mapped_column(JSON)
    created_at = created_at_col()


class ResumeSemanticCache(Base):
    __tablename__ = "resume_semantic_cache"

    document_id: Mapped[str] = mapped_column(ForeignKey("resume_documents.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    created_at = created_at_col()
