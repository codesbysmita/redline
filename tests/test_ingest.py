from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from app.extract import extract_blocks
from tests.conftest import upload


def test_healthz(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_ingest_stores_bytes_and_sha256(client: TestClient, notice_id: int, notice_v1: bytes) -> None:
    response = upload(client, notice_id, notice_v1)
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["version_number"] == 1
    assert body["sha256"] == hashlib.sha256(notice_v1).hexdigest()
    assert body["byte_size"] == len(notice_v1)
    assert body["page_count"] == 2
    assert body["block_count"] == 6  # four paragraphs on page one, two on page two
    assert body["filename"] == "notice.pdf"


def test_ingest_keeps_versions_in_order(client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes) -> None:
    first = upload(client, notice_id, notice_v1)
    second = upload(client, notice_id, notice_v2)
    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["version_number"] == 2

    versions = client.get(f"/notices/{notice_id}/versions").json()
    assert [v["version_number"] for v in versions] == [1, 2]
    assert versions[0]["sha256"] != versions[1]["sha256"]


def test_identical_bytes_are_not_a_new_version(client: TestClient, notice_id: int, notice_v1: bytes) -> None:
    assert upload(client, notice_id, notice_v1).status_code == 201
    repeat = upload(client, notice_id, notice_v1)
    assert repeat.status_code == 409
    assert repeat.json()["code"] == "identical_bytes"
    assert repeat.json()["version_number"] == 1
    assert len(client.get(f"/notices/{notice_id}/versions").json()) == 1


def test_non_pdf_is_rejected(client: TestClient, notice_id: int) -> None:
    response = client.post(
        f"/notices/{notice_id}/versions",
        files={"file": ("not.pdf", b"this is not a pdf", "application/pdf")},
    )
    assert response.status_code == 422
    assert client.get(f"/notices/{notice_id}/versions").json() == []


def test_blocks_carry_page_numbers(client: TestClient, notice_id: int, notice_v1: bytes) -> None:
    upload(client, notice_id, notice_v1)
    blocks = client.get(f"/notices/{notice_id}/versions/1/blocks").json()
    assert [b["page"] for b in blocks] == [1, 1, 1, 1, 2, 2]
    assert blocks[0]["text"].startswith("INDIAN INSTITUTE OF TECHNOLOGY")


def test_unknown_notice_is_404(client: TestClient, notice_v1: bytes) -> None:
    assert upload(client, 999, notice_v1).status_code == 404


def test_reuploading_an_older_version_is_a_duplicate_not_a_new_version(
    client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes
) -> None:
    assert upload(client, notice_id, notice_v1).status_code == 201
    assert upload(client, notice_id, notice_v2).status_code == 201
    stale = upload(client, notice_id, notice_v1)
    assert stale.status_code == 409
    assert stale.json()["version_number"] == 1
    assert len(client.get(f"/notices/{notice_id}/versions").json()) == 2


def test_screenshot_upload_records_ocr_provenance(
    client: TestClient, notice_id: int, tmp_path
) -> None:
    from tests.test_ocr import write_png

    png = write_png(
        tmp_path,
        [
            "ITER SIKSHYA O ANUSANDHAN",
            "Notice regarding suspension of classes",
            "Classes are suspended on 08 October 2026.",
        ],
    )
    response = upload(client, notice_id, png, filename="capture.png")
    assert response.status_code == 201, response.text
    body = response.json()

    assert body["text_source"] == "ocr"
    assert body["capture"] == "full"
    assert body["page_count"] == 1
    assert body["block_count"] > 0
    assert 0.0 < body["ocr_mean_confidence"] <= 1.0
    assert body["sha256"] == hashlib.sha256(png).hexdigest()


def test_partial_capture_is_flagged_in_the_diff(
    client: TestClient, notice_id: int, tmp_path
) -> None:
    from tests.test_ocr import write_png

    whole = write_png(tmp_path, ["Classes are suspended on 08 October 2026."], "whole.png")
    crop = write_png(tmp_path, ["suspended on 08 October 2026."], "crop.png")

    first = upload(client, notice_id, whole, filename="whole.png")
    second = client.post(
        f"/notices/{notice_id}/versions?capture=partial",
        files={"file": ("crop.png", crop, "image/png")},
    )
    assert first.status_code == 201 and second.status_code == 201, second.text

    diff = client.get(f"/notices/{notice_id}/diff?from_version=1&to_version=2").json()
    assert diff["partial_capture"] is True
    assert "partial capture" in diff["note"]
