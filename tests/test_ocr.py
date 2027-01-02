"""Image ingest tests.

The screenshots are rendered here rather than committed, so the test proves the
OCR path end to end without depending on a particular forwarded image. The
assertions are about structure and provenance, not about a model's exact words:
what must hold is that blocks come out, confidence comes with them, and the diff
treats them like any other blocks.
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from app.diff import diff_blocks
from app.ocr import extract_blocks_from_image, is_image


def write_png(tmp_path: Path, lines: list[str], name: str = "capture.png") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    rect = fitz.Rect(60, 60, 540, 300)
    for line in lines:
        page.insert_textbox(rect, line, fontsize=16, fontname="helv")
        rect = fitz.Rect(60, rect.y1 + 26, 540, rect.y1 + 120)
    pixmap = page.get_pixmap(dpi=200)
    path = tmp_path / name
    pixmap.save(str(path))
    doc.close()
    return path.read_bytes()


def test_is_image_recognises_screenshots(tmp_path: Path) -> None:
    png = write_png(tmp_path, ["Notice 2027/14"])
    assert is_image(png) is True
    assert is_image(b"%PDF-1.7\n") is False


def test_ocr_reads_a_rendered_notice(tmp_path: Path) -> None:
    png = write_png(
        tmp_path,
        [
            "ITER SIKSHYA O ANUSANDHAN",
            "Notice regarding suspension of classes",
            "Classes are suspended on 08 October 2026.",
        ],
    )
    result = extract_blocks_from_image(png)
    text = " ".join(block.text for block in result.blocks)

    assert result.blocks, "no blocks came out of a rendered notice"
    assert "08" in text and "2026" in text
    assert 0.0 < result.mean_confidence <= 1.0
    assert result.engine.startswith("rapidocr")
    assert [block.index for block in result.blocks] == list(range(len(result.blocks)))
    assert all(block.page == 1 for block in result.blocks)


def test_ocr_blocks_diff_like_any_other_blocks(tmp_path: Path) -> None:
    before = extract_blocks_from_image(
        write_png(tmp_path, ["Classes are suspended on 08 October 2026."], "a.png")
    )
    after = extract_blocks_from_image(
        write_png(tmp_path, ["Classes are suspended on 09 October 2026."], "b.png")
    )
    result = diff_blocks(before.blocks, after.blocks)
    assert not result.identical


def test_non_image_is_rejected() -> None:
    with pytest.raises(ValueError):
        extract_blocks_from_image(b"%PDF-1.7 not an image")
