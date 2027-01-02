"""HTTP API for redline.

The shape of the thing in one paragraph: a notice is created, versions of it are
uploaded as PDFs, and any two versions can be diffed. Ingest stores the exact
bytes and their sha256. Diff compares the text blocks that were extracted from
those bytes, deterministically, with page numbers attached to every change. No
model is involved anywhere in this file.
"""

from __future__ import annotations

import hashlib

import fitz
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import Settings
from .db import make_engine, make_session_factory
from .diff import diff_blocks
from .extract import Block, extract_blocks, page_count
from .ocr import extract_blocks_from_image, is_image
from .models import Base, DocumentVersion, Notice, VersionBlock
from .schemas import BlockOut, DiffOut, NoticeCreate, NoticeOut, VersionOut
from .storage import ContentAddressedStore


def _version_out(version: DocumentVersion) -> VersionOut:
    return VersionOut(
        id=version.id,
        version_number=version.version_number,
        sha256=version.sha256,
        filename=version.filename,
        content_type=version.content_type,
        byte_size=version.byte_size,
        page_count=version.page_count,
        block_count=len(version.blocks),
        text_source=version.text_source,
        ocr_mean_confidence=version.ocr_mean_confidence,
        capture=version.capture,
        created_at=version.created_at,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)
    store = ContentAddressedStore(settings.storage_dir)

    app = FastAPI(
        title="redline",
        version="0.1.0",
        summary="Version-aware notices, with a deterministic diff and provenance for every change.",
    )

    def get_session():
        with session_factory() as session:
            yield session

    def load_notice(session: Session, notice_id: int) -> Notice:
        notice = session.get(Notice, notice_id)
        if notice is None:
            raise HTTPException(status_code=404, detail=f"no notice with id {notice_id}")
        return notice

    def load_version(session: Session, notice_id: int, version_number: int) -> DocumentVersion:
        version = session.scalar(
            select(DocumentVersion)
            .options(selectinload(DocumentVersion.blocks))
            .where(
                DocumentVersion.notice_id == notice_id,
                DocumentVersion.version_number == version_number,
            )
        )
        if version is None:
            raise HTTPException(
                status_code=404,
                detail=f"notice {notice_id} has no version {version_number}",
            )
        return version

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/notices", response_model=NoticeOut, status_code=201)
    def create_notice(payload: NoticeCreate, session: Session = Depends(get_session)) -> NoticeOut:
        notice = Notice(
            title=payload.title,
            source=payload.source,
            external_ref=payload.external_ref,
        )
        session.add(notice)
        session.commit()
        session.refresh(notice)
        return NoticeOut(
            id=notice.id,
            title=notice.title,
            source=notice.source,
            external_ref=notice.external_ref,
            created_at=notice.created_at,
            versions=[],
        )

    @app.get("/notices", response_model=list[NoticeOut])
    def list_notices(session: Session = Depends(get_session)) -> list[NoticeOut]:
        notices = session.scalars(
            select(Notice).options(selectinload(Notice.versions)).order_by(Notice.id)
        ).all()
        return [
            NoticeOut(
                id=n.id,
                title=n.title,
                source=n.source,
                external_ref=n.external_ref,
                created_at=n.created_at,
                versions=[_version_out(v) for v in n.versions],
            )
            for n in notices
        ]

    @app.get("/notices/{notice_id}", response_model=NoticeOut)
    def get_notice(notice_id: int, session: Session = Depends(get_session)) -> NoticeOut:
        notice = session.scalar(
            select(Notice).options(selectinload(Notice.versions)).where(Notice.id == notice_id)
        )
        if notice is None:
            raise HTTPException(status_code=404, detail=f"no notice with id {notice_id}")
        return NoticeOut(
            id=notice.id,
            title=notice.title,
            source=notice.source,
            external_ref=notice.external_ref,
            created_at=notice.created_at,
            versions=[_version_out(v) for v in notice.versions],
        )

    @app.post("/notices/{notice_id}/versions", response_model=VersionOut, status_code=201)
    async def add_version(
        notice_id: int,
        file: UploadFile = File(...),
        capture: str = Query("full", pattern="^(full|partial)$"),
        session: Session = Depends(get_session),
    ) -> VersionOut:
        notice = load_notice(session, notice_id)
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="the uploaded file is empty")
        if len(data) > settings.max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"file is larger than the {settings.max_upload_bytes} byte limit",
            )

        digest = hashlib.sha256(data).hexdigest()
        latest = session.scalar(
            select(DocumentVersion)
            .where(DocumentVersion.notice_id == notice_id)
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        # Bytes this notice already has are not a new version, whichever version
        # they were first stored as. Re-uploading version 1 after version 2 is a
        # duplicate, not a return to the old text.
        duplicate = session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.notice_id == notice_id,
                DocumentVersion.sha256 == digest,
            )
        )
        if duplicate is not None:
            return JSONResponse(
                status_code=409,
                content={
                    "detail": "these bytes are already stored for this notice",
                    "code": "identical_bytes",
                    "version_number": duplicate.version_number,
                    "sha256": digest,
                },
            )

        # A screenshot and a PDF are both a version of the notice; they differ
        # only in where the text came from, which the version records.
        text_source = "pdf"
        confidence: float | None = None
        try:
            if is_image(data):
                ocr = extract_blocks_from_image(data)
                blocks = ocr.blocks
                pages = 1
                text_source = "ocr"
                confidence = ocr.mean_confidence
            else:
                blocks = extract_blocks(data)
                pages = page_count(data)
        except (fitz.FileDataError, RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail=f"not a readable pdf or image: {exc}"
            ) from exc

        relative = store.put(data)[1]
        version = DocumentVersion(
            notice_id=notice.id,
            version_number=(latest.version_number + 1) if latest else 1,
            sha256=digest,
            filename=file.filename,
            content_type=file.content_type,
            byte_size=len(data),
            page_count=pages,
            storage_path=relative,
            text_source=text_source,
            ocr_mean_confidence=confidence,
            capture=capture,
        )
        version.blocks = [
            VersionBlock(page=b.page, index=b.index, text=b.text) for b in blocks
        ]
        session.add(version)
        session.commit()
        session.refresh(version)
        return _version_out(version)

    @app.get("/notices/{notice_id}/versions", response_model=list[VersionOut])
    def list_versions(
        notice_id: int, session: Session = Depends(get_session)
    ) -> list[VersionOut]:
        load_notice(session, notice_id)
        versions = session.scalars(
            select(DocumentVersion)
            .options(selectinload(DocumentVersion.blocks))
            .where(DocumentVersion.notice_id == notice_id)
            .order_by(DocumentVersion.version_number)
        ).all()
        return [_version_out(v) for v in versions]

    @app.get("/notices/{notice_id}/versions/{version_number}", response_model=VersionOut)
    def get_version(
        notice_id: int, version_number: int, session: Session = Depends(get_session)
    ) -> VersionOut:
        load_notice(session, notice_id)
        return _version_out(load_version(session, notice_id, version_number))

    @app.get("/notices/{notice_id}/versions/{version_number}/blocks", response_model=list[BlockOut])
    def get_blocks(
        notice_id: int, version_number: int, session: Session = Depends(get_session)
    ) -> list[BlockOut]:
        load_notice(session, notice_id)
        version = load_version(session, notice_id, version_number)
        return [BlockOut(page=b.page, index=b.index, text=b.text) for b in version.blocks]

    @app.get("/notices/{notice_id}/diff", response_model=DiffOut)
    def diff(
        notice_id: int,
        from_version: int = Query(..., ge=1),
        to_version: int = Query(..., ge=1),
        session: Session = Depends(get_session),
    ) -> DiffOut:
        load_notice(session, notice_id)
        if from_version == to_version:
            raise HTTPException(status_code=400, detail="from_version and to_version are the same")
        if from_version > to_version:
            raise HTTPException(
                status_code=400,
                detail="diff runs forward: from_version must be lower than to_version",
            )
        old = load_version(session, notice_id, from_version)
        new = load_version(session, notice_id, to_version)
        old_blocks = [Block(page=b.page, index=b.index, text=b.text) for b in old.blocks]
        new_blocks = [Block(page=b.page, index=b.index, text=b.text) for b in new.blocks]
        result = diff_blocks(old_blocks, new_blocks)
        partial = "partial" in (old.capture, new.capture)
        return DiffOut(
            notice_id=notice_id,
            from_version=from_version,
            to_version=to_version,
            from_sha256=old.sha256,
            to_sha256=new.sha256,
            identical=result.identical,
            unchanged_blocks=result.unchanged_blocks,
            added=result.added,
            removed=result.removed,
            changed=result.changed,
            partial_capture=partial,
            note=(
                "one side is a partial capture: a removal at the edge of the image may be "
                "cropping rather than a change in the notice"
                if partial
                else None
            ),
            changes=[c.__dict__ for c in result.changes],
        )

    return app


