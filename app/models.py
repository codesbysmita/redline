"""Data model.

A notice is a document that can be superseded. Each upload of that document is
a DocumentVersion, ordered and immutable: version 2 never overwrites version 1,
and every version keeps the sha256 of the exact bytes it came from. The text
blocks extracted from those bytes are stored alongside, so a diff can always be
recomputed from what was actually received rather than from a summary of it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Notice(Base):
    __tablename__ = "notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str | None] = mapped_column(String(200))
    external_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="notice",
        order_by="DocumentVersion.version_number",
        cascade="all, delete-orphan",
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("notice_id", "version_number", name="uq_version_number"),
        UniqueConstraint("notice_id", "sha256", name="uq_version_sha"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_id: Mapped[int] = mapped_column(
        ForeignKey("notices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(500))
    content_type: Mapped[str | None] = mapped_column(String(200))
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Where the text came from: a PDF's own text layer, or OCR over an image.
    # A screenshot has no text layer, so its confidence is recorded with it.
    text_source: Mapped[str] = mapped_column(String(16), nullable=False, default="pdf")
    ocr_mean_confidence: Mapped[float | None] = mapped_column(Float)
    # "full" for a whole notice, "partial" for a cropped capture. A partial
    # capture must never be diffed as if it were the whole document.
    capture: Mapped[str] = mapped_column(String(16), nullable=False, default="full")
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    notice: Mapped[Notice] = relationship(back_populates="versions")
    blocks: Mapped[list["VersionBlock"]] = relationship(
        back_populates="version",
        order_by="(VersionBlock.page, VersionBlock.index)",
        cascade="all, delete-orphan",
    )


class VersionBlock(Base):
    __tablename__ = "version_blocks"
    __table_args__ = (
        UniqueConstraint("version_id", "page", "index", name="uq_block_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version_id: Mapped[int] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    version: Mapped[DocumentVersion] = relationship(back_populates="blocks")
