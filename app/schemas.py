"""Request and response shapes for the HTTP API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NoticeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    source: str | None = Field(default=None, max_length=200)
    external_ref: str | None = Field(default=None, max_length=200)


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version_number: int
    sha256: str
    filename: str | None
    content_type: str | None
    byte_size: int
    page_count: int
    block_count: int
    text_source: str = "pdf"
    ocr_mean_confidence: float | None = None
    capture: str = "full"
    created_at: datetime


class NoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    source: str | None
    external_ref: str | None
    created_at: datetime
    versions: list[VersionOut] = []


class BlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page: int
    index: int
    text: str


class ChangeOut(BaseModel):
    kind: str
    page: int | None
    old_page: int | None
    old_text: str | None
    new_text: str | None


class DiffOut(BaseModel):
    notice_id: int
    from_version: int
    to_version: int
    from_sha256: str
    to_sha256: str
    identical: bool
    unchanged_blocks: int
    added: int
    removed: int
    changed: int
    partial_capture: bool = False
    note: str | None = None
    changes: list[ChangeOut]
