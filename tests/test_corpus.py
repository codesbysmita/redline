"""Corpus discovery tests.

The parsers run against fixtures trimmed from live ITER pages, so the shapes
being parsed are the shapes the college actually serves. Nothing here touches
the network: the fetch layer is a function, and the tests pass their own.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import fitz
import pytest

from app import corpus
from app.corpus import (
    BOX_DIRECT_LINK_REFUSAL,
    FetchResult,
    build_manifest,
    classify_document,
    document_url,
    next_page_url,
    notice_urls,
    page_title,
    probe_document,
    published_date,
)

FIXTURES = Path(__file__).parent / "fixtures"
LISTING_HTML = (FIXTURES / "listing.html").read_text(encoding="utf-8")
NOTICE_HTML = (FIXTURES / "notice.html").read_text(encoding="utf-8")

BOX_SHARE = "https://soadu.box.com/s/0jawct3miu7fuuld4jcj3vewe735tvoa"
BOX_PAGE_HTML = (
    '<html><body><script>window.__DATA__ = {"item_id":"f_1336041229267",'
    '"shared_name":"0jawct3miu7fuuld4jcj3vewe735tvoa"};</script></body></html>'
)
BOX_REFUSAL_HTML = (
    "<html><body><p>This user is not allowed to use direct links. "
    "Please email support@box.com for support</p></body></html>"
)


def make_pdf(tmp_path: Path, lines: list[str], name: str = "notice.pdf") -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    rect = fitz.Rect(72, 72, 523, 300)
    for line in lines:
        page.insert_textbox(rect, line, fontsize=11, fontname="helv")
        rect = fitz.Rect(72, rect.y1 + 24, 523, rect.y1 + 120)
    path = tmp_path / name
    doc.save(path)
    doc.close()
    return path.read_bytes()


def test_listing_urls_are_absolute_ordered_and_deduped():
    urls = notice_urls(LISTING_HTML)
    assert urls == [
        "https://www.soa.ac.in/iter-student-notice/2024/1/13/"
        "notice-regarding-class-suspension-for-7th-semester-btech-students",
        "https://www.soa.ac.in/iter-student-notice/2024/1/1/notice-for-resumption-of-regular-classes",
        "https://www.soa.ac.in/iter-student-notice/2023/12/19/notice-for-suspension-of-classes",
    ]


def test_listing_pagination_uses_the_pages_own_offset():
    assert next_page_url(LISTING_HTML) == "https://www.soa.ac.in/iter-student-notice?offset=1686406548700"
    assert next_page_url("<html><body>no pagination here</body></html>") is None


def test_published_date_comes_from_the_url_path():
    assert (
        published_date("https://www.soa.ac.in/iter-student-notice/2024/1/3/some-notice")
        == "2024-01-03"
    )
    assert published_date("https://www.soa.ac.in/iter-student-notice") is None


def test_page_title_drops_the_site_suffix():
    assert (
        page_title(NOTICE_HTML)
        == "Notice regarding class suspension for 7th Semester B.Tech. Students"
    )


def test_notice_page_names_a_box_document():
    doc = document_url(NOTICE_HTML, "https://www.soa.ac.in/iter-student-notice/2024/1/13/x")
    assert doc == BOX_SHARE
    assert classify_document(doc) == "box"


def test_document_kinds():
    assert classify_document("https://soadu.box.com/s/abc") == "box"
    assert classify_document("https://www.soa.ac.in/files/notice-2027-14.pdf") == "pdf"
    assert classify_document("https://example.com/page") == "other"
    assert document_url("<html><body><a href='/contact'>contact</a></body></html>", "https://x/") is None


def test_probe_hashes_a_pdf_it_can_read(tmp_path):
    pdf = make_pdf(tmp_path, ["Notice 2027/14", "Examination fee: INR 500"])
    fetch = lambda url: FetchResult(status=200, content_type="application/pdf", body=pdf)
    result = probe_document("https://www.soa.ac.in/files/n.pdf", fetch)
    assert result.status == "retrieved"
    assert result.sha256 == hashlib.sha256(pdf).hexdigest()
    assert result.byte_size == len(pdf)
    assert result.page_count == 1
    assert result.text_blocks and result.text_blocks > 0
    assert result.note is None


def test_probe_records_the_box_refusal_instead_of_pretending(tmp_path):
    calls: list[str] = []

    def fetch(url: str) -> FetchResult:
        calls.append(url)
        if url == BOX_SHARE:
            return FetchResult(status=200, content_type="text/html", body=BOX_PAGE_HTML.encode())
        return FetchResult(status=403, content_type="text/html", body=BOX_REFUSAL_HTML.encode())

    result = probe_document(BOX_SHARE, fetch)
    assert result.status == "blocked_direct_links"
    assert result.http_status == 403
    assert result.sha256 is None
    assert "direct download" in (result.note or "")
    # the download endpoint is the one the share page itself named
    assert calls[1] == (
        "https://soadu.box.com/index.php?rm=box_download_shared_file"
        "&shared_name=0jawct3miu7fuuld4jcj3vewe735tvoa&file_id=f_1336041229267"
    )


def test_probe_without_a_document_says_so():
    assert probe_document(None).status == "no_document"


def test_manifest_carries_provenance_for_every_notice(tmp_path):
    pdf = make_pdf(tmp_path, ["Notice 2027/14", "Reporting time is 09:30 hours"])
    listing_url = corpus.LISTING_URL
    notice_one = "https://www.soa.ac.in/iter-student-notice/2024/1/13/notice-one"
    notice_two = "https://www.soa.ac.in/iter-student-notice/2024/1/14/notice-two"
    listing_html = (
        LISTING_HTML.replace("2024/1/13/notice-regarding-class-suspension-for-7th-semester-btech-students", "2024/1/13/notice-one")
        .replace("2024/1/1/notice-for-resumption-of-regular-classes", "2024/1/14/notice-two")
    )
    pdf_url = "https://www.soa.ac.in/files/notice-two.pdf"

    def fetch(url: str) -> FetchResult:
        if url == listing_url:
            return FetchResult(status=200, content_type="text/html", body=listing_html.encode())
        if url == notice_one:
            return FetchResult(status=200, content_type="text/html", body=NOTICE_HTML.encode())
        if url == notice_two:
            body = '<html><head><title>Notice two</title></head><body><a href="%s">pdf</a></body></html>' % pdf_url
            return FetchResult(status=200, content_type="text/html", body=body.encode())
        if url == BOX_SHARE:
            return FetchResult(status=200, content_type="text/html", body=BOX_PAGE_HTML.encode())
        if url.startswith("https://soadu.box.com/index.php"):
            return FetchResult(status=403, content_type="text/html", body=BOX_REFUSAL_HTML.encode())
        if url == pdf_url:
            return FetchResult(status=200, content_type="application/pdf", body=pdf)
        return FetchResult(status=404, content_type="text/html", body=b"")

    manifest = build_manifest(pages=1, fetch=fetch)
    # the third notice in the fixture is left unreachable on purpose: a notice
    # page that will not load is recorded as no document, not as a document.
    assert manifest["notice_count"] == 3
    assert manifest["status_counts"] == {
        "blocked_direct_links": 1,
        "no_document": 1,
        "retrieved": 1,
    }
    first, second, third = manifest["notices"]
    assert first["notice_url"] == notice_one
    assert first["published"] == "2024-01-13"
    assert first["document_kind"] == "box"
    assert first["retrieval"]["status"] == "blocked_direct_links"
    assert second["document_url"] == pdf_url
    assert second["retrieval"]["sha256"] == hashlib.sha256(pdf).hexdigest()
    assert second["retrieval"]["page_count"] == 1
    assert third["retrieval"]["status"] == "no_document"


def test_captures_read_refs_and_dates_with_rules_only():
    from app.captures import read_date, read_ref

    assert read_ref("Ref.:SOA/ITER/2026/3188 Date:31/08/2026") == "SOA/ITER/2026/3188"
    assert read_ref("Ref:ITER/2026/3875") == "ITER/2026/3875"
    assert read_ref("Notice No.(Estt.)/Regr./14959/S0A") == "Estt./Regr./14959/SOA"
    assert read_ref("no reference printed here") is None
    assert read_date("Date: 31/08/2026") == "2026-08-31"
    assert read_date("Dated the 7th October, 2026") is None
