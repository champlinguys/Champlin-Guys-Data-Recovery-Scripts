# Aldus PageMaker 4/5 (Mac) binary format - reverse-engineering notes

Everything below was derived from three real customer files (two PM4, one
PM5) plus cross-reference with libpagemaker's PM6 findings, and is verified
against all three. Multi-byte values are big-endian on Mac; Windows PM files
store the byte-swapped signature and little-endian values.

## Header

| offset | size | meaning |
|--------|------|---------|
| 0x06   | u16  | signature: `0x99FF` (Mac/BE) or `0xFF99` (Windows/LE) |
| 0x0B   | u8   | version: `0x02` = PageMaker 4, `0x06` = PageMaker 5 |
| 0x16   | u32  | file size in bytes |
| 0x24   | u32  | `512` (constant; likely block size) |
| 0x2E   | u16  | TOC entry count (32 in all samples) |
| 0x30   | u32  | TOC file offset (often size-512, but can be anywhere - one sample has it at 0xA40 with live data after it) |

## Table of contents

At the TOC offset: `count` entries of **16 bytes**:

| offset | size | meaning |
|--------|------|---------|
| 0x00   | u16  | record type |
| 0x02   | u16  | record count / element count (meaning is per-type) |
| 0x04   | u32  | file offset of the record data |
| 0x08   | u16  | `0xFFFF` |
| 0x0A   | u16  | `0x8000 \| type` (echo of the type) |
| 0x0C   | u32  | 0 |

The same record type may appear multiple times (e.g. one text block + one
style-run record **per story**). Entries with count=0 are empty slots.
Records are 64-byte-aligned; a record's extent runs to the next record's
offset. This matches libpagemaker's PM6 TOC entry layout - but in PM6 the
table moved and the types were renumbered/byte-swapped.

## Record types (as seen in PM4/5 Mac files)

| type | contents |
|------|----------|
| 0x05 | pages |
| 0x09 | per-line layout, 16B/entry: u16@0 line char count, u16@6 leading (1/20 pt), u16@12 line width |
| 0x0d | **story text**: raw MacRoman bytes at the record offset; TOC `count` = character count; `\r` = paragraph break |
| 0x13 | **font table**: 0x90 (144)-byte entries, Mac font name as C string at entry start. Index 0 up. First entries follow the classic Mac font list (Times, Geneva, Chicago, Monaco, ...) |
| 0x18 | global info (page dims etc., cf. libpagemaker NOTES) |
| 0x19 | shapes |
| 0x1c | **character style runs**, 26B/entry (see below) |
| 0x0b/0x0c | paragraph-level records (not decoded; not needed for text+char styling) |
| 0x2d | style sheet names ("Body text" visible) |

## Character style runs (type 0x1c, 26 bytes per entry)

| offset | size | meaning |
|--------|------|---------|
| 0x00   | u16  | run length in characters |
| 0x02   | u16  | font index into the 0x13 font table |
| 0x04   | u16  | font size in **tenths of a point** (0x78 = 12.0pt) |
| 0x0B   | u8   | QuickDraw face bits: 1=bold, 2=italic, 4=underline (8=outline, 16=shadow) |
| rest   |      | metrics/constants (0xFFFF, 0x0002, 0x007F, 0x02BC, 0x0247, 0x014D...) - not needed |

**Validation invariant**: the sum of run lengths of a story's 0x1c record
equals that story's 0x0d character count exactly (verified: 4180 = 359+94+
895+4+1380+2+1446 on one sample; 969/970 on another's two stories).
Stories and style-run records pair up **in TOC order** (i-th 0x0d with i-th
0x1c).

## Slack / deleted text

Regions between live records frequently contain fragments of earlier
versions of the document (truncated mid-word). One sample's live story is
only 77 characters, while several hundred characters of an older draft
survive in slack space. A recovery tool should offer these fragments as a
separate output, never mixed into the live text.
