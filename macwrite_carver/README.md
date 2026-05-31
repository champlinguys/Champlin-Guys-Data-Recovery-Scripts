# MacWrite II disk-image carver

Recovers MacWrite II / MacWrite Pro word-processor documents from raw disk
images (`.img`, `.dsk`, `dd` dumps, etc.) when normal carvers can't.

## Why generic carvers fail on these

`foremost`, `scalpel`, and `photorec` carve files using either a **footer
signature** or a **fixed length**. MacWrite II data forks have **neither**:

* no end-of-file marker, and
* no length field anywhere in the header.

So those tools find nothing. This carver works around it using three facts
learned by analysing 233 real MacWrite II files:

| Fact | Value |
|------|-------|
| Header magic (16 bytes, identical in every sample) | `00 2E 00 2E 00 04 00 00 00 48 00 48 00 00 00 00` |
| Every file's logical length is a multiple of | **256 bytes** |
| `libmwaw` (LibreOffice's import filter) ignores trailing slack after the real content | yes |

## How it carves

1. Scan the image for the header magic (every occurrence).
2. Carve from each header to the **start of the next header** (or end of image),
   capped at `--max`.
3. Round the length **down to a 256-byte boundary** and trim a trailing run of
   zero padding. Because a real file's length is always a multiple of 256 and is
   `<=` the gap to the next file, this **never drops real content**; any extra
   slack that gets included is harmless (libmwaw stops at the true end).

This assumes each document is stored **contiguously** (the normal case on
floppies and small HFS volumes). Fragmented files may carve incompletely; the
`--convert` pass tells you which blobs actually open.

## Two-tier recovery (`--convert`)

For each carved blob the tool tries, in order:

1. **`.docx` via LibreOffice/libmwaw** — full text + formatting. Preferred.
2. **`.txt` via direct Mac-Roman extraction** — when libmwaw can't decode the
   document (a format variant, or fragmentation). Recovers the words (curly
   quotes/accents preserved) but not the layout.

## Usage

```bash
# carve only (produces .mw2 blobs + manifest.csv)
python3 mw2_carve.py disk1.img disk2.img -o carved/

# point at a directory = every file in it is treated as an image
python3 mw2_carve.py /path/to/floppies/ -o carved/

# carve AND convert/validate (needs LibreOffice installed)
python3 mw2_carve.py disk.img -o carved/ --convert
```

Options: `--max N` (cap per-file bytes, default 2 MB), `--no-trim` (keep trailing
zeros). Output includes `manifest.csv` listing image, offset, carved size,
output file, status (`OK` / `text-only` / `FAILED`) and recovered text length.

## Validation

* Run against 9 real floppy images: **56 documents recovered, 0 unrecoverable**
  (34 `.docx` with formatting, 22 `.txt` text-only).
* Synthetic-image regression test (`make_test` in the chat history): 5 known
  files of 2 KB–647 KB embedded with junk + slack + unrelated data between them;
  every recovered document's text matched the original **byte-for-byte**.

## Requirements

* Python 3 (standard library only).
* LibreOffice (for `--convert`); on Linux it must include the `libmwaw` filter
  (Ubuntu: it's bundled with `libreoffice-core` / package `libmwaw-0.3-3`).
