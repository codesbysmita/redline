"""Test fixtures.

Fixture PDFs are generated here rather than committed as binaries: the test that
matters is that two real PDFs with a real change between them diff the way a
reader would expect.
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.api import create_app

PAGE_ONE_V1 = [
    "INDIAN INSTITUTE OF TECHNOLOGY, BHUBANESWAR",
    "Notice 2027/14 - Mid semester examination",
    "The mid semester examination for the third semester will be held from 12 January 2027 to 18 January 2027.",
    "Reporting time is 09:30 hours. Students arriving after 10:00 hours will not be admitted.",
]
PAGE_TWO_V1 = [
    "Examination fee: INR 500 per student, payable at the accounts counter by 8 January 2027.",
    "Hall tickets will be issued only after the fee is paid.",
]

PAGE_ONE_V2 = [
    "INDIAN INSTITUTE OF TECHNOLOGY, BHUBANESWAR",
    "Notice 2027/14 - Mid semester examination",
    "The mid semester examination for the third semester will be held from 14 January 2027 to 20 January 2027.",
    "Reporting time is 09:30 hours. Students arriving after 10:00 hours will not be admitted.",
]
PAGE_TWO_V2 = [
    "Examination fee: INR 750 per student, payable at the accounts counter by 8 January 2027.",
    "Hall tickets will be issued only after the fee is paid.",
    "This notice supersedes notice 2027/11 dated 4 December 2026.",
]


def write_pdf(path: Path, pages: list[list[str]]) -> bytes:
    doc = fitz.open()
    for paragraphs in pages:
        page = doc.new_page()
        rect = fitz.Rect(72, 72, 523, 200)
        for paragraph in paragraphs:
            page.insert_textbox(rect, paragraph, fontsize=11, fontname="helv")
            rect = fitz.Rect(72, rect.y1 + 24, 523, rect.y1 + 140)
    doc.save(path)
    data = path.read_bytes()
    doc.close()
    return data


@pytest.fixture
def notice_v1(tmp_path: Path) -> bytes:
    return write_pdf(tmp_path / "notice_v1.pdf", [PAGE_ONE_V1, PAGE_TWO_V1])


@pytest.fixture
def notice_v2(tmp_path: Path) -> bytes:
    return write_pdf(tmp_path / "notice_v2.pdf", [PAGE_ONE_V2, PAGE_TWO_V2])


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_dir=tmp_path / "storage",
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def notice_id(client: TestClient) -> int:
    response = client.post(
        "/notices",
        json={"title": "Notice 2027/14 - Mid semester examination", "source": "ITER notices"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload(client: TestClient, notice_id: int, data: bytes, filename: str = "notice.pdf"):
    return client.post(
        f"/notices/{notice_id}/versions",
        files={"file": (filename, data, "application/pdf")},
    )
