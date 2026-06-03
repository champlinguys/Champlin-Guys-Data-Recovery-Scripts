# Classic HFS recovery — catalog & extent B-tree parser

Lists and extracts files from **classic Macintosh HFS** volumes (the
pre-HFS+ filesystem used on 1980s–1990s Mac floppies and small disks) by
parsing the on-disk structures directly: the Master Directory Block, the
Catalog B-tree, and the Extents-Overflow B-tree.

It is built for **damaged or truncated disk images** where mainstream tools
give up — see below.

## Why mainstream tools can't open these

| Tool | What happens on a bare classic-HFS floppy image |
|------|--------------------------------------------------|
| **The Sleuth Kit** (`fls`, `icat`, `fsstat`) | Refuses: *"HFS file systems (other than wrappers HFS+/HFSX) are not supported."* TSK only does HFS+/HFSX. |
| **DMDE** | Doesn't recognize the HFS structures; lists no file tree. |
| **photorec / foremost / scalpel** | Carve by signature only — recover file *bodies* with no names, no folders, and incompletely for fragmented files. |
| Linux `hfs` kernel module | Can mount read-only, but needs root and won't touch a truncated/damaged image. |

A classic-HFS floppy has no partition map and the volume signature is `BD`
(`0x4244`) at sector 2, not the HFS+ `H+`. That combination is what trips up
the modern tools.

## What this parser does

1. **Master Directory Block** — reads the volume header (sector 2): allocation
   block size/start, volume name, file/dir counts, and the extent records that
   locate the Catalog and Extents-Overflow files.
2. **Reassembles the special files** by following their extent records. (On
   these disks the Catalog file is frequently **fragmented into two extents** —
   a likely reason naive readers choke.)
3. **Walks the Catalog B-tree** leaf chain to enumerate the full directory tree:
   folders, files, Mac **type/creator** codes, and both data + resource fork
   sizes.
4. **Follows fork extents** to read file contents, consulting the
   **Extents-Overflow B-tree** for any fork that needs more than the 3 extents
   stored inline in the catalog record (i.e. heavily fragmented files).
5. **Tolerates truncated images** — reads past end-of-image return zero-fill and
   a warning, so a partial dump recovers what's present instead of crashing.

## `hfsrec.py` — usage

```bash
python3 hfsrec.py <image> info               # volume header + B-tree summary
python3 hfsrec.py <image> list               # full directory tree
python3 hfsrec.py <image> extract <outdir>   # dump every data + resource fork
```

`list` marks fragmented files (`*fragmented*`) and prints type/creator codes.
`extract` mirrors the folder structure; resource forks are written as
`<name>.rsrc` sidecars. Pure-Python, standard library only — no dependencies,
no root.

Example:

```
$ python3 hfsrec.py disk.img list
Volume name : 'west coast'
...
ODYSSEY/   [dir cnid=17 valence=8]
  left coast preview   [MW2D/MWII] data=500736 rsrc=0 cnid=22  *fragmented*
```

## `mw2_to_docx.py` — MacWrite documents straight to `.docx`

A companion tool that pulls **MacWrite II / MacWrite Pro** documents out of HFS
images and converts them to `.docx`. It selects files by their catalog **type
code** (`MW2D` / `MWPR`) and reassembles each fork via the extent trees, then
reuses the conversion stage of the sibling
[`macwrite_carver`](../macwrite_carver) (libmwaw → `.docx`, with a Mac-Roman
text fallback).

This is strictly better than signature carving for these documents because it:

* catches MacWrite II header **variants** a single magic misses (e.g. files
  beginning `FF FF FF FC` rather than `00 2E 00 2E`),
* reassembles **fragmented** documents the carver can't, and
* preserves the **original filenames and folder layout**.

```bash
python3 mw2_to_docx.py IMAGE [IMAGE ...] -o OUTDIR
python3 mw2_to_docx.py /path/to/floppies/ -o OUTDIR     # dir = every *.img/*.dsk
```

Output: `OUTDIR/<volume-name>/<folder>/<file>.docx` (or `.txt` fallback when
libmwaw can't decode a variant). Requires LibreOffice with the `libmwaw` filter
for the `.docx` path (Ubuntu: package `libmwaw-0.3-3`, bundled with
`libreoffice-core`); without it the tool still emits recovered text.

Expects `macwrite_carver/` to sit alongside this folder in the repo (it imports
`mw2_carve` from there).

## Requirements

* Python 3, standard library only (the parser).
* LibreOffice + `libmwaw` only for the `.docx` conversion in `mw2_to_docx.py`.

## Scope / limitations

* **Classic HFS only** — not HFS+/HFSX (use TSK or `hfsplus` for those).
* Reads are non-destructive; the tools never write to the source image.
* Reconstructs the live catalog tree. Recovering catalog entries that were
  *deleted* (unlinked from the B-tree) is a separate problem not handled here.
