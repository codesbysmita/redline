"""Deterministic text extraction from a PDF.

Every block redline compares comes out of this module, from the stored bytes of
a version. There is no model and no heuristic that can drift between runs: the
same bytes always produce the same blocks in the same order, which is what makes
a diff reproducible months later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import fitz  # PyMuPDF

_WHITESPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Collapse all whitespace so layout noise never shows up as a change."""
    return _WHITESPACE.sub(" ", text).strip()


@dataclass(frozen=True)
class Block:
    page: int  # 1-based page number
    index: int  # 0-based order of the block within its page
    text: str

    @property
    def key(self) -> str:
        return self.text


def extract_blocks(pdf_bytes: bytes) -> list[Block]:
    """Return the text blocks of a PDF, in reading order, with page numbers."""
    blocks: list[Block] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_number, page in enumerate(doc, start=1):
            index = 0
            for entry in page.get_text("blocks"):
                # (x0, y0, x1, y1, text, block_no, block_type)
                block_type = entry[6] if len(entry) > 6 else 0
                if block_type != 0:  # 1 is an image block
                    continue
                text = normalise(entry[4] or "")
                if not text:
                    continue
                blocks.append(Block(page=page_number, index=index, text=text))
                index += 1
    return blocks


def page_count(pdf_bytes: bytes) -> int:
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        return doc.page_count
