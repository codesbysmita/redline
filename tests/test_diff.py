from __future__ import annotations

from fastapi.testclient import TestClient

from app.extract import extract_blocks

from tests.conftest import upload


def _ingest_two_versions(client: TestClient, notice_id: int, v1: bytes, v2: bytes) -> None:
    assert upload(client, notice_id, v1).status_code == 201
    assert upload(client, notice_id, v2).status_code == 201


def test_diff_reports_the_changed_and_added_blocks(
    client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes
) -> None:
    _ingest_two_versions(client, notice_id, notice_v1, notice_v2)
    response = client.get(f"/notices/{notice_id}/diff", params={"from_version": 1, "to_version": 2})
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["identical"] is False
    assert body["unchanged_blocks"] == 4  # two headings, reporting time, hall tickets
    assert body["added"] == 1
    assert body["changed"] == 2
    assert body["removed"] == 0

    changed_pages = sorted(c["page"] for c in body["changes"] if c["kind"] == "changed")
    assert changed_pages == [1, 2]

    exam_date_change = next(c for c in body["changes"] if c["kind"] == "changed" and c["page"] == 1)
    assert "12 January 2027" in exam_date_change["old_text"]
    assert "14 January 2027" in exam_date_change["new_text"]

    fee_change = next(c for c in body["changes"] if c["kind"] == "changed" and c["page"] == 2)
    assert "INR 500" in fee_change["old_text"]
    assert "INR 750" in fee_change["new_text"]

    added = next(c for c in body["changes"] if c["kind"] == "added")
    assert added["page"] == 2
    assert "supersedes notice 2027/11" in added["new_text"]


def test_diff_carries_the_sha256_of_both_versions(
    client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes
) -> None:
    _ingest_two_versions(client, notice_id, notice_v1, notice_v2)
    body = client.get(f"/notices/{notice_id}/diff", params={"from_version": 1, "to_version": 2}).json()
    versions = client.get(f"/notices/{notice_id}/versions").json()
    assert body["from_sha256"] == versions[0]["sha256"]
    assert body["to_sha256"] == versions[1]["sha256"]


def test_the_same_two_versions_always_diff_the_same_way(
    client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes
) -> None:
    _ingest_two_versions(client, notice_id, notice_v1, notice_v2)
    first = client.get(f"/notices/{notice_id}/diff", params={"from_version": 1, "to_version": 2}).json()
    second = client.get(f"/notices/{notice_id}/diff", params={"from_version": 1, "to_version": 2}).json()
    assert first == second


def test_stored_blocks_match_a_fresh_extraction(
    client: TestClient, notice_id: int, notice_v1: bytes
) -> None:
    upload(client, notice_id, notice_v1)
    stored = client.get(f"/notices/{notice_id}/versions/1/blocks").json()
    fresh = extract_blocks(notice_v1)
    assert [(b["page"], b["index"], b["text"]) for b in stored] == [
        (b.page, b.index, b.text) for b in fresh
    ]


def test_diff_refuses_to_run_backwards(client: TestClient, notice_id: int, notice_v1: bytes, notice_v2: bytes) -> None:
    _ingest_two_versions(client, notice_id, notice_v1, notice_v2)
    backwards = client.get(f"/notices/{notice_id}/diff", params={"from_version": 2, "to_version": 1})
    assert backwards.status_code == 400
    same = client.get(f"/notices/{notice_id}/diff", params={"from_version": 2, "to_version": 2})
    assert same.status_code == 400


def test_diff_of_a_missing_version_is_404(client: TestClient, notice_id: int, notice_v1: bytes) -> None:
    upload(client, notice_id, notice_v1)
    response = client.get(f"/notices/{notice_id}/diff", params={"from_version": 1, "to_version": 7})
    assert response.status_code == 404
