# The notice corpus

`manifest.json` is the record of the real ITER notices redline is built against.
It is generated, never hand-written:

```bash
python -m app.corpus --pages 2 --limit 30 --delay 0.2 --out corpus/manifest.json
```

The fetcher walks the college's notice index, follows each notice page to the
document it carries, and tries to fetch that document. Every entry keeps the
notice URL, the title, the date the college filed it, the document URL and what
came back when the document was fetched.

## What the first run found

30 notices, filed between 17 August 2022 and 13 January 2024, and every one of
them links its document to `soadu.box.com`, the college's Box account. That
account refuses direct downloads:

```
403  This user is not allowed to use direct links.
```

So the manifest records `blocked_direct_links` for all 30 rather than a hash it
does not have. A link is not a document: nothing downstream may treat one as the
other, which is the same rule the rest of redline runs on.

## What that means for the next step

Retrieving the bytes needs either a browser session that can click through the
Box share page, or the PDFs collected by hand into a folder the corpus reads. The
manifest already carries the URL and the date for each notice, so whichever route
wins, ingest has something to attach a version to.

## Re-running

The index is paginated with `?offset=`, which the fetcher follows. Point
`--listing` at `https://www.soa.ac.in/iter-news-and-events` for the newer notices
that page carries. Please keep `--delay` at a few hundred milliseconds: this is a
college's web server, not an API.

## The screenshots

The corpus that actually exists is `captures.json`: twelve screenshots of notices
as they were forwarded to students, with the image itself under `images/`. Each
entry keeps the image's sha256, the text the OCR read out of it, the OCR's mean
confidence, and whether the capture is the whole notice or a cropped fragment.

```bash
python -m app.captures --source <dir of images> --out corpus/captures.json --partial <name>
```

Ref numbers and dates come from two rules, not from guessing: `Ref: SOA/ITER/2026/3188`
and `Date: 31/08/2026` are read when printed, and a notice that prints neither
records `null` rather than a plausible invention. One honest wrinkle: the ID-card
notice reads `SOA/ITER/2026/257` in OCR while the PDF preview it was screenshotted
from reads `4257`, which is exactly why the confidence is kept next to the text.

## Why the PDFs cannot be fetched

Checked on 2 January 2027, and worth writing down so nobody repeats it:

- both indexes (`/iter-student-notice`, `/iter-news-and-events`) publish every
  notice as a Box share link, 2022 through 2026, and every one of them refuses
- a signed-out browser on the share page gets a previewer with zoom, rotate and
  fullscreen, and no download control at all; the "More Options" menu holds only
  "Report Abuse"
- the documented direct-download endpoint answers `403` with
  "This user is not allowed to use direct links. Please email support@box.com"
- the preview's page-image URLs return `401` to a shell and are CORS-blocked to
  page scripts, so even the rendered pages cannot be pulled out as bytes

The college's Box account is configured view-only, and no amount of client code
changes that. That is why a screenshot is a first-class source here rather than a
fallback.
