# redline

A version-aware intelligence layer for institutional notices, so students stop acting on a superseded notice.

Colleges publish a notice, then quietly replace it. The corrected PDF goes up, the old one stays in a WhatsApp group, and someone shows up on the wrong date. redline keeps every version of a notice, proves which bytes each version came from, and shows exactly what changed between two versions, with the page it changed on.

## What this commit does

- creates a notice and ingests a PDF as version 1, 2, 3 ... in order
- stores the exact bytes under their sha256, and records that hash on the version row
- extracts the text blocks of every page and stores them with the version
- refuses to create a second version from bytes it already has
- diffs any two versions of a notice and returns the changed blocks with page numbers

## Stack

Python 3.11, FastAPI, SQLAlchemy 2, Postgres, PyMuPDF, pytest, GitHub Actions.

Not in v1, on purpose: no Redis, no Celery, no pgvector, no Playwright. A queue, a vector index and a browser test suite are answers to problems this does not have yet.

## Run it

```bash
docker compose up -d db                       # Postgres on localhost:5432
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export REDLINE_DATABASE_URL=postgresql+psycopg://redline:redline@localhost:5432/redline
export REDLINE_STORAGE_DIR=./storage
uvicorn app.main:app --reload
```

Open http://localhost:8000/docs for the API.

```bash
# create a notice
curl -s -X POST localhost:8000/notices \
  -H 'content-type: application/json' \
  -d '{"title": "Notice 2027/14 - Mid semester examination", "source": "ITER notices"}'

# upload version 1, then a corrected version 2
curl -s -X POST localhost:8000/notices/1/versions -F 'file=@notice_v1.pdf'
curl -s -X POST localhost:8000/notices/1/versions -F 'file=@notice_v2.pdf'

# what changed, and on which page
curl -s 'localhost:8000/notices/1/diff?from_version=1&to_version=2'
```

Tests run against SQLite in a temp directory, so no database is needed:

```bash
pytest -q
```

## Why the provenance layer is deterministic

The whole product depends on one rule: the system must be able to say what a notice said, when it said it, and where that text came from. That rule dies the moment a language model sits in the middle of it.

So the diff is arithmetic, not judgement. Ingest hashes the received bytes with sha256 and stores them content-addressed. Text is extracted from those stored bytes with PyMuPDF, normalised for whitespace only, and stored as blocks with their page numbers. A diff aligns those blocks with `difflib.SequenceMatcher` over the block text and reports each block as added, removed or changed. Two blocks are called the same block edited only when they clear a fixed similarity threshold; below it they are a removal and an addition.

Consequences that matter:

- the same two versions always produce the same diff, in the same order, months later
- every change points at a page, and every version points at a sha256
- an upload that repeats bytes already stored is refused rather than counted as a new version, so "current" never drifts because of a duplicate
- no model can decide that a notice changed when it did not, because no model is in this path

Extraction for dates, deadlines and amounts comes later, and it will run on top of this layer: the model may propose a field, but it never decides which version is authoritative. That decision belongs to the hashes and the version order.

## Layout

```
app/config.py    settings from the environment
app/db.py        engine and session factory
app/models.py    Notice, DocumentVersion, VersionBlock
app/storage.py   content-addressed file store
app/extract.py   deterministic block extraction from a PDF
app/diff.py      deterministic block diff
app/main.py      the HTTP API
app/corpus.py    notice discovery, and the provenance manifest for the corpus
app/ocr.py       text from a screenshot, with the confidence that came with it
app/captures.py  the screenshot corpus: images, hashes, refs, dates
tests/           ingest and diff tests, with PDFs generated per test
```

## Screenshots are the real channel

The notices that reach students are forwarded screenshots, often cropped to the
paragraph that mattered, and the college's own PDFs sit behind Box share links
that are view-only: the direct-download endpoint answers 403, the share page has
no download control, and the preview's page images are not retrievable either.
So an image is a first-class version here, not a fallback.

Upload a screenshot and the version records `text_source: ocr`, the OCR engine
and its mean confidence, and whether the capture is `full` or `partial`. The diff
does not change: OCR supplies blocks exactly as PyMuPDF does for a PDF, and the
comparison stays arithmetic. What does change is honesty about edges: when either
side is a partial capture the diff says so, because a paragraph missing from the
top of a crop is cropping, not a change in the notice.

`corpus/captures.json` is the twelve screenshots this is built against, with each
image's sha256, its OCR text and confidence, and its ref and date where the
notice prints them.

## The corpus

`corpus/manifest.json` records the real notices this is built against: the notice
URL, its title, the date the college filed it, the document URL, and what came
back when the document was fetched. `python -m app.corpus` rebuilds it.

The first run found 30 notices and a hard fact: every document is a Box share
link, and the college's Box account refuses direct downloads, so the manifest
says `blocked_direct_links` for all 30 instead of inventing a hash. Retrieving
those bytes is the next piece of work; the manifest already carries the URL and
date each version will hang off. See `corpus/README.md`.

## Next

1. the provenance view: for one changed field, the version and page it came from
2. change alerts, so a student hears about version 3 without polling
3. field extraction (dates, deadlines, amounts), rules first, model second
4. an evaluation set of real changed notices, so the diff can be proven right
