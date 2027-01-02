"""The screenshot corpus: notices as students actually receive them.

A notice reaches a student as a screenshot forwarded into a college WhatsApp
group, often cropped to the paragraph that mattered. So the corpus keeps the
image, its sha256, what the OCR read out of it and how sure the OCR was, and
whether the capture is the whole notice or a fragment of one.

Ref and date are read with rules, not guessed: two patterns, or nothing. A
missing ref is recorded as missing rather than filled in.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .ocr import extract_blocks_from_image

_REF_WITH_YEAR = re.compile(
    r"Ref[.:]*\s*(SOA\s*/\s*ITER|ITER)\s*/\s*(\d{4})\s*/\s*(\d{1,4})", re.IGNORECASE
)
_REF_ESTT = re.compile(
    r"Notice\s*No\.?\s*\(Estt\.?\)\s*/\s*Regr\.?\s*/\s*(\d{2,6})\s*/\s*S[O0]A", re.IGNORECASE
)
_DATE = re.compile(r"Date\s*[.:]*\s*(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[/.]\s*(\d{4})", re.IGNORECASE)

CAPTURE_VALUES = ("full", "partial", "unknown")


@dataclass(frozen=True)
class Capture:
    image: str
    sha256: str
    byte_size: int
    capture: str
    ref: str | None
    date: str | None
    ocr_engine: str
    ocr_mean_confidence: float
    line_count: int
    text: str


def read_ref(text: str) -> str | None:
    """The notice's own reference number, if it prints one we recognise."""
    match = _REF_WITH_YEAR.search(text)
    if match:
        prefix, year, number = match.groups()
        prefix = re.sub(r"\s+", "", prefix).upper()
        return f"{prefix}/{year}/{number}"
    match = _REF_ESTT.search(text)
    if match:
        return f"Estt./Regr./{match.group(1)}/SOA"
    return None


def read_date(text: str) -> str | None:
    """The date printed on the notice, as ISO, or nothing."""
    match = _DATE.search(text)
    if match is None:
        return None
    day, month, year = (int(part) for part in match.groups())
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def capture_of(name: str, partial: Iterable[str]) -> str:
    return "partial" if name in set(partial) else "full"


def build_capture(path: Path, capture: str) -> Capture:
    data = path.read_bytes()
    result = extract_blocks_from_image(data)
    text = "\n".join(block.text for block in result.blocks)
    return Capture(
        image=path.name,
        sha256=hashlib.sha256(data).hexdigest(),
        byte_size=len(data),
        capture=capture,
        ref=read_ref(text),
        date=read_date(text),
        ocr_engine=result.engine,
        ocr_mean_confidence=result.mean_confidence,
        line_count=len(result.lines),
        text=text,
    )


def build_manifest(
    source: Path, partial: Iterable[str] = (), copy_to: Path | None = None
) -> dict:
    partial = list(partial)
    paths = sorted(
        p for p in source.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    captures = []
    for path in paths:
        capture = build_capture(path, capture_of(path.name, partial))
        captures.append(capture)
        if copy_to is not None:
            copy_to.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy_to / path.name)

    counts: dict[str, int] = {}
    for capture in captures:
        counts[capture.capture] = counts.get(capture.capture, 0) + 1

    return {
        "source": "screenshots of ITER notices forwarded to students",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "capture_count": len(captures),
        "capture_kinds": counts,
        "captures": [asdict(capture) for capture in captures],
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the screenshot corpus manifest.")
    parser.add_argument("--source", required=True, help="directory holding the images")
    parser.add_argument("--out", default="corpus/captures.json")
    parser.add_argument("--copy-to", default="corpus/images")
    parser.add_argument(
        "--partial",
        action="append",
        default=[],
        help="file name of a cropped capture (repeat for each)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    manifest = build_manifest(Path(args.source), args.partial, Path(args.copy_to))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    print(f"{manifest['capture_count']} captures -> {args.out}")
    for kind in sorted(manifest["capture_kinds"]):
        print(f"  {kind}: {manifest['capture_kinds'][kind]}")
    for capture in manifest["captures"]:
        print(f"  {capture['image']}: ref={capture['ref']} date={capture['date']} "
              f"conf={capture['ocr_mean_confidence']} {capture['capture']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
