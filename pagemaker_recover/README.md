# PageMaker 4/5 recovery - text + styling to .docx

Recovers the contents of **Aldus PageMaker 4 and 5** documents (Mac and
Windows) when nothing else can open them.

## Why nothing else opens these

| Tool | What happens |
|------|--------------|
| LibreOffice (`libpagemaker` filter) | Only understands PageMaker **6.x**; PM4/5 files fail with "source file could not be loaded" (verified - the PM6 header/TOC layout reads garbage on PM4/5 files). |
| Adobe InDesign | Dropped PageMaker import after CS6, and even then only PM 6.0-7.0. |
| Adobe PageMaker | Discontinued 2001; doesn't run on modern systems. |
| Generic carvers | No footer/length; text is embedded in binary layout records. |

The on-disk format was reverse-engineered from real recovery jobs - the
structures this parser relies on are documented in
[FORMAT_NOTES.md](FORMAT_NOTES.md).

## What `pm_to_docx.py` recovers

* **Every live story's text** - paragraphs preserved, MacRoman decoded to
  UTF-8 (curly quotes, em-dashes, accents survive).
* **Basic character styling** - font family (via the document's font table),
  point size, bold / italic / underline - written as real `.docx` runs.
* **Deleted-draft fragments** (optional) - PageMaker files carry slack space
  full of earlier versions of the document. Prose found there is written to
  a separate `<name>.fragments.txt`, clearly marked, never mixed into the
  live text. On one real job the live document was a 77-character title page
  while hundreds of characters of the deleted resume survived only in slack.

Recovery is validated by an invariant in the format itself: a story's
style-run lengths must sum exactly to its character count. When they don't,
the tool degrades to unstyled text for that story rather than guessing.

## Usage

```bash
python3 pm_to_docx.py FILE [FILE ...] -o OUTDIR
python3 pm_to_docx.py /path/to/files/ -o OUTDIR    # dir = every PM file in it
```

Options: `--keep-duplicates` (PM docs sometimes contain two identical copies
of a story; by default the extra copy is dropped), `--no-slack` (skip the
fragments files). Output includes a `manifest.csv`.

Pure Python 3, standard library only. Never writes to the source files.

## `pm_explore.py`

The reverse-engineering workbench used to map the format (annotated header
dump, TOC walker, prose/offset map, font-table finder, reverse pointer
search). Kept for future format work; not needed to run the converter.
