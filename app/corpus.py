"""Corpus discovery for real ITER notices.

Three steps, each one deterministic and testable on its own: the notice index
lists notice pages, a notice page names the document it carries, and the
document is fetched and hashed so it can be ingested as a version with
provenance.

The college publishes its notices as Box share links, and the college's Box
account refuses direct downloads. That is a fact about the source rather than an
error to paper over: the manifest records what was retrieved and what was
refused, so nothing downstream can mistake a link for a document.
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterable
from urllib.parse import urljoin, urlparse

from .extract import extract_blocks, page_count

LISTING_URL = "https://www.soa.ac.in/iter-student-notice"
USER_AGENT = "redline-corpus/0.1 (+https://github.com/codesbysmita/redline)"

# The exact refusal the college's Box account returns on a direct download.
BOX_DIRECT_LINK_REFUSAL = "This user is not allowed to use direct links"

_NOTICE_HREF = re.compile(
    r'href="(/iter-(?:student-notice|news-and-events)/\d{4}/\d{1,2}/\d{1,2}/[^"#?]+)"'
)
_NEXT_OFFSET = re.compile(r'href="[^"]*[?&]offset=(\d+)"')
_HREF = re.compile(r'href="([^"]+)"')
_TITLE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
_DATE_IN_PATH = re.compile(r"/(\d{4})/(\d{1,2})/(\d{1,2})/")
_SITE_SUFFIX = re.compile(r"\s*&mdash;.*$|\s*—.*$|\s*\|\s*SOA.*$", re.S)
_BOX_FILE_ID = re.compile(r"\bf_\d{6,}\b")


@dataclass(frozen=True)
class Notice:
    """One notice page and the document it points at."""

    notice_url: str
    title: str | None
    published: str | None
    document_url: str | None
    document_kind: str | None  # "box" | "pdf" | "other" | None


@dataclass(frozen=True)
class Retrieval:
    """What happened when the document was fetched."""

    status: str  # retrieved | blocked_direct_links | http_error | not_a_pdf | no_document
    http_status: int | None = None
    sha256: str | None = None
    byte_size: int | None = None
    page_count: int | None = None
    text_blocks: int | None = None
    note: str | None = None


@dataclass(frozen=True)
class FetchResult:
    status: int
    content_type: str
    body: bytes


Fetcher = Callable[[str], FetchResult]


# ---------------------------------------------------------------- parsing


def notice_urls(html: str, base_url: str = LISTING_URL) -> list[str]:
    """Notice pages linked from an index page, absolute and de-duplicated.

    A live index page links each notice twice (title and thumbnail), so the
    de-duplication is load-bearing rather than defensive.
    """
    seen: dict[str, None] = {}
    for href in _NOTICE_HREF.findall(html):
        seen.setdefault(urljoin(base_url, href), None)
    return list(seen)


def next_page_url(html: str, base_url: str = LISTING_URL) -> str | None:
    """The index page's own pagination link, if it has one."""
    match = _NEXT_OFFSET.search(html)
    if match is None:
        return None
    return urljoin(base_url, f"?offset={match.group(1)}")


def published_date(notice_url: str) -> str | None:
    """The date the college filed the notice, taken from its URL path."""
    match = _DATE_IN_PATH.search(urlparse(notice_url).path + "/")
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    return f"{year:04d}-{month:02d}-{day:02d}"


def clean_title(raw: str) -> str:
    """A notice's title without the site's own suffix."""
    title = html_module.unescape(raw)
    title = _SITE_SUFFIX.sub("", title)
    return re.sub(r"\s+", " ", title).strip()


def page_title(html: str) -> str | None:
    match = _TITLE.search(html)
    if match is None:
        return None
    title = clean_title(match.group(1))
    return title or None


def classify_document(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host == "box.com" or host.endswith(".box.com"):
        return "box"
    if urlparse(url).path.lower().endswith(".pdf"):
        return "pdf"
    return "other"


def document_url(html: str, base_url: str) -> str | None:
    """The first link on a notice page that points at the document itself."""
    for href in _HREF.findall(html):
        absolute = urljoin(base_url, html_module.unescape(href))
        kind = classify_document(absolute)
        if kind in ("box", "pdf"):
            return absolute
    return None


def parse_notice(html: str, notice_url: str) -> Notice:
    doc = document_url(html, notice_url)
    return Notice(
        notice_url=notice_url,
        title=page_title(html),
        published=published_date(notice_url),
        document_url=doc,
        document_kind=classify_document(doc) if doc else None,
    )


# ---------------------------------------------------------------- fetching


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def http_fetch(url: str, timeout: float = 30.0) -> FetchResult:
    """Fetch a URL as bytes. HTTP error statuses come back as results, not raises."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return FetchResult(
                status=response.status,
                content_type=response.headers.get("content-type", ""),
                body=response.read(),
            )
    except urllib.error.HTTPError as exc:  # 403 from Box, 404 from a moved notice
        return FetchResult(
            status=exc.code,
            content_type=exc.headers.get("content-type", "") if exc.headers else "",
            body=exc.read() or b"",
        )


def _measure_pdf(data: bytes) -> Retrieval:
    try:
        blocks = extract_blocks(data)
        pages = page_count(data)
    except Exception as exc:  # a PDF header on a broken file
        return Retrieval(status="not_a_pdf", sha256=sha256_hex(data), byte_size=len(data), note=str(exc))
    return Retrieval(
        status="retrieved",
        sha256=sha256_hex(data),
        byte_size=len(data),
        page_count=pages,
        text_blocks=len(blocks),
        note=None if blocks else "no text layer: this is a scan and needs OCR",
    )


def _box_download_url(share_url: str, page_html: str) -> str | None:
    """The Box direct-download endpoint for a share link, if the page names a file id."""
    parsed = urlparse(share_url)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0] != "s":
        return None
    match = _BOX_FILE_ID.search(page_html)
    if match is None:
        return None
    return (
        f"https://{parsed.netloc}/index.php?rm=box_download_shared_file"
        f"&shared_name={parts[1]}&file_id={match.group(0)}"
    )


def probe_document(document_url: str | None, fetch: Fetcher = http_fetch) -> Retrieval:
    """Fetch a notice's document and say exactly what came back.

    A Box share page is followed to the download endpoint the page itself names,
    because that is the only place the refusal appears; a direct PDF link is
    fetched and hashed. Either way the result is recorded rather than assumed.
    """
    if document_url is None:
        return Retrieval(status="no_document")

    first = fetch(document_url)
    if first.body[:4] == b"%PDF":
        if first.status != 200:
            return Retrieval(status="http_error", http_status=first.status)
        return _measure_pdf(first.body)

    if classify_document(document_url) == "box":
        download = _box_download_url(document_url, first.body.decode("utf-8", "replace"))
        if download is None:
            return Retrieval(
                status="not_a_pdf",
                http_status=first.status,
                note="box share page named no file id",
            )
        second = fetch(download)
        if second.body[:4] == b"%PDF":
            return _measure_pdf(second.body)
        text = second.body.decode("utf-8", "replace")
        if BOX_DIRECT_LINK_REFUSAL in text:
            return Retrieval(
                status="blocked_direct_links",
                http_status=second.status,
                note="the college's Box account refuses direct downloads; the document needs a browser session",
            )
        return Retrieval(status="not_a_pdf", http_status=second.status)

    if first.status != 200:
        return Retrieval(status="http_error", http_status=first.status)
    return Retrieval(status="not_a_pdf", http_status=first.status)


# ---------------------------------------------------------------- manifest


def collect_notices(
    listing_url: str = LISTING_URL,
    pages: int = 1,
    limit: int | None = None,
    fetch: Fetcher = http_fetch,
    delay: float = 0.0,
) -> list[Notice]:
    """Walk the index for `pages` pages and resolve each notice's document link."""
    urls: list[str] = []
    page_url: str | None = listing_url
    for _ in range(max(pages, 1)):
        if page_url is None:
            break
        listing = fetch(page_url)
        if listing.status != 200:
            break
        html = listing.body.decode("utf-8", "replace")
        for url in notice_urls(html, page_url):
            if url not in urls:
                urls.append(url)
        page_url = next_page_url(html, page_url)
        if delay:
            time.sleep(delay)
        if limit is not None and len(urls) >= limit:
            break

    if limit is not None:
        urls = urls[:limit]

    notices: list[Notice] = []
    for url in urls:
        page = fetch(url)
        html = page.body.decode("utf-8", "replace") if page.body else ""
        notices.append(parse_notice(html, url))
        if delay:
            time.sleep(delay)
    return notices


def build_manifest(
    listing_url: str = LISTING_URL,
    pages: int = 1,
    limit: int | None = None,
    fetch: Fetcher = http_fetch,
    delay: float = 0.0,
) -> dict:
    """A manifest of notices with the provenance of every document."""
    notices = collect_notices(listing_url, pages, limit, fetch, delay)
    entries = []
    for notice in notices:
        retrieval = probe_document(notice.document_url, fetch)
        entries.append({**asdict(notice), "retrieval": asdict(retrieval)})
        if delay:
            time.sleep(delay)

    counts: dict[str, int] = {}
    for entry in entries:
        status = entry["retrieval"]["status"]
        counts[status] = counts.get(status, 0) + 1

    return {
        "source": "ITER student notifications, SOA University",
        "listing_url": listing_url,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notice_count": len(entries),
        "status_counts": counts,
        "notices": entries,
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the ITER notice corpus manifest.")
    parser.add_argument("--listing", default=LISTING_URL)
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--out", default="corpus/manifest.json")
    parser.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
    args = parser.parse_args(list(argv) if argv is not None else None)

    manifest = build_manifest(args.listing, args.pages, args.limit, delay=args.delay)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    counts = manifest["status_counts"]
    print(f"{manifest['notice_count']} notices -> {args.out}")
    for status in sorted(counts):
        print(f"  {status}: {counts[status]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
