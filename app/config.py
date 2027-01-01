"""Runtime settings, read from the environment once at startup."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATABASE_URL = "postgresql+psycopg://redline:redline@localhost:5432/redline"
DEFAULT_STORAGE_DIR = Path("./storage")
DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    database_url: str
    storage_dir: Path
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("REDLINE_DATABASE_URL", DEFAULT_DATABASE_URL),
            storage_dir=Path(os.environ.get("REDLINE_STORAGE_DIR", DEFAULT_STORAGE_DIR)),
            max_upload_bytes=int(
                os.environ.get("REDLINE_MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES)
            ),
        )
