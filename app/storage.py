"""Content-addressed storage for the received bytes.

The file on disk is named after the sha256 of its contents, so the same notice
uploaded twice lands on the same path and a version row can prove which bytes it
is describing. Nothing here interprets the document.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


class ContentAddressedStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @staticmethod
    def sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def relative_path(self, digest: str) -> str:
        return f"{digest[:2]}/{digest[2:4]}/{digest}.pdf"

    def put(self, data: bytes) -> tuple[str, str]:
        digest = self.sha256(data)
        relative = self.relative_path(digest)
        target = self.root / relative
        if target.exists():
            return digest, relative
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".pdf.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return digest, relative

    def get(self, relative: str) -> bytes:
        return (self.root / relative).read_bytes()
