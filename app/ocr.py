"""Text from an image, with the confidence that came with it.

The notices that matter reach students as a screenshot forwarded into a college
WhatsApp group, so an image is a first-class source, not a fallback. This module
turns image bytes into the same Blocks a PDF produces, and keeps the confidence
each line came with so the provenance of a block is not lost the moment it
becomes text.

The diff stays arithmetic: OCR only supplies blocks, exactly as PyMuPDF does for
a PDF. Nothing here decides what changed.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache

from .extract import Block, normalise

JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class OcrLine:
    index: int
    text: str
    confidence: float


@dataclass(frozen=True)
class OcrResult:
    blocks: list[Block]
    lines: list[OcrLine]
    mean_confidence: float
    engine: str


def is_image(data: bytes) -> bool:
    """True for the image formats a forwarded screenshot arrives in."""
    return data.startswith(JPEG_MAGIC) or data.startswith(PNG_MAGIC)


def engine_name() -> str:
    """The engine and its version, so a diff can be traced back to the reader."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return f"rapidocr-onnxruntime {version('rapidocr-onnxruntime')}"
    except PackageNotFoundError:  # a source checkout without the package metadata
        return "rapidocr-onnxruntime (version unknown)"


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def extract_blocks_from_image(data: bytes) -> OcrResult:
    """OCR an image into blocks in reading order, with per-line confidence.

    Lines the engine is unsure about are kept, not dropped: a low-confidence
    line is still evidence that something is printed there, and hiding it would
    make a diff quietly claim a change did not happen.
    """
    if not is_image(data):
        raise ValueError("not a JPEG or PNG")

    result, _timings = _engine()(io.BytesIO(data).read())
    lines: list[OcrLine] = []
    blocks: list[Block] = []
    for index, (_box, raw_text, score) in enumerate(result or []):
        text = normalise(raw_text or "")
        if not text:
            continue
        confidence = float(score)
        lines.append(OcrLine(index=len(lines), text=text, confidence=confidence))
        blocks.append(Block(page=1, index=len(blocks), text=text))

    mean = sum(line.confidence for line in lines) / len(lines) if lines else 0.0
    return OcrResult(
        blocks=blocks,
        lines=lines,
        mean_confidence=round(mean, 4),
        engine=engine_name(),
    )
