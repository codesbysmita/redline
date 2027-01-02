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
