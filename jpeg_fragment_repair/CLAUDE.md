# jpeg_fragment_repair: rebuild carved JPEGs that came out broken because they were fragmented

Use this when carved photos from a FAT32 card or drive open half grey, banded, or shifted, and a camera
thumbnail is still in each file. The carver assumed the file was contiguous; it wasn't. This toolkit finds the
real continuation clusters on the raw image, verifies them against the photo's own EXIF thumbnail, and
rebuilds the file. Anything truly gone is filled from the upscaled thumbnail, which is soft but seamless.

Built and proven on a Dec 2026 job: a Canon PowerShot ELPH 360 HS SD card (32 GB FAT32, deleted photos, carved).
31 of 38 broken photos were rebuilt **bit-exact** (every MCU decodes, EOI exactly where expected, matches the
thumbnail). 5 more came back at 0.0–1.4% thumbnail-filled, 1 at 20% (that data wasn't on the card), and 1
was unrecoverable. Every script here reproduces that job's outputs byte for byte (tested 2026-12-16).

## Before anything: memory (this machine OOM-killed a session once)
- The box has **14 GiB RAM, 6 cores, and `/tmp` is tmpfs**, so files in the scratchpad also use RAM. Put the
  work dir (`JR_WORK`) on a real disk for big jobs.
- The reassemblers load the photo region of the card into RAM: about **2.2 GB for a 32 GB card**, ~4.3 GB peak
  per process. With `NP=5` the processes fork after loading, so that memory is shared, not multiplied.
- **Never** build a full `orphans × positions` score matrix. The first orphan search did; that was ~16 GB per
  worker × 5 workers, and the machine died. `orphan_search.py` streams orphans in batches and keeps only each
  one's best score (~0.5 GB per proc). Before launching anything new, estimate peak per worker × workers,
  then test on a subset with `/usr/bin/time -v` (`LIMIT=640` exists for exactly that).

## Requirements
gcc, python3 with numpy, scipy and pillow, exiftool, ImageMagick (`magick`). Build once: `./build.sh`, which
creates `build/jdec.so` and `build/jcoef.so`.

## Job setup
Everything job-specific is environment variables (see `config.py`). Make a `job.env` in the work dir:
```sh
export JR_IMG=/path/to/card.img          # raw image (MBR partition 1 or bare FAT32 volume)
export JR_WORK=/path/to/job/jr-work      # caches + outputs (NOT tmpfs for big jobs)
export JR_FIX=/path/to/carved-broken     # carved JPEGs to repair (read only, never modified)
export JR_GOOD=/path/to/carved-good      # optional: good photos recovered from the same card
export JR_REF=/path/to/one-good.JPG      # a good photo from the same camera and resolution
```
Run scripts as `python3 -I <script>` from anywhere; they find their modules themselves.

## Pipeline
| Step | Command | What it does |
|---|---|---|
| 0 | `python3 -I calib.py` | Decoder self-test on `JR_REF`. Must print `status 2 OK` and `bit-exact: True`. Also prints the true-seam cost baseline (ELPH 360: p50 ≈ 3.0, p99 ≈ 9.5). |
| 1 | `python3 -I scan.py` (`--geom` = layout only) | Reads the FAT32 layout from the boot sector, classifies every cluster (zero / SOI / entropy-coded / entropy+EOI), and finds each carved file's start cluster by its first 4 KiB. Writes `scan.pkl`. Takes about 5 min on 32 GB. |
| 2 | `PASS=1 NP=5 python3 -I reasm_basic.py out1 $JR_FIX/*.JPG` | Reassembly pass 1: edge continuity only. **Rebuilt 26/36.** |
| 3 | `PASS=2 NP=5 python3 -I reasm_basic.py out2 <not-complete files>` | Pass 2: edges + 0.3 × thumbnail cost, more sensitive seam detection. **+4.** |
| 4 | `python3 -I mark_taken.py out1 out2` | Clusters owned by complete files go into `taken.json`, so pass 3 never reuses them. |
| 5 | `NP=4 python3 -I reasm_strict.py out3 <still-broken files>` | Pass 3: normalized edge + thumbnail scoring, skips taken clusters, honours `override.json`, and stops with `missing_at` rather than splicing in junk. **+1.** |
| 6 | `python3 -I select_complete.py DEST out1 out2 out3` | Copies COMPLETE + thumbnail-clean files to DEST and writes `complete.json`. |
| 7 | `python3 -I orphan_runs.py out1 out2 out3` | Orphans = entropy clusters nobody owns (also excludes `JR_GOOD` files). Writes `orphan_runs.json`. |
| 8 | `NP=6 python3 -I orphan_decode.py` | Decodes the first 990 MCUs of every orphan into MCU means. Writes `orph_means.npy` (~450 MB for 37k orphans). |
| 9 | `PROCS=3 python3 -I orphan_search.py '{"IMG_x.JPG": [[hdr, hdr+1], anchor_end_mcu, hi_mcu?]}'` | Slides every orphan along each partial file's thumbnail (FFT, mean-removed). 1–5 min per file. |
| 10 | `python3 -I run_scores.py IMG_x.JPG hdr anchor_end hit [hit...]` | Scores each cluster of the hit runs one by one, to find where a fragment really starts. |
| 11 | `python3 -I repair_partial.py jobs.json OUTDIR [names]` | Final partial build: anchor + placed fragments + thumbnail fill, with a report of the filled %. |
| 12 | `python3 -I thumbcheck.py OUT/*.JPG`, then a contact sheet you look at | Verify. Look at the images yourself; the numbers aren't enough. |
| 13 | `python3 -I before_after_pdf.py PREVDIR OUT.pdf "Customer"` | Watermarked before/after PDF for the customer (house style). Docstring says how to make the previews. Mark photos with thumbnail fill honestly (`*`). |

`anchor_end_mcu` and the anchor runs come from the reasm `.json` logs (`FINAL mcus N`, `runs`, `missing_at`).
`hdr` is the file's first cluster. The format of `jobs.json` is in `examples/2026-12-canon-elph360/jobs.json`.

## Reading the numbers (calibrated on the ELPH 360)
- **COMPLETE** = `mcus == NMCU` and `status 2` (EOI exactly after the last MCU). Then thumbcheck: mean diff
  < 8 with 0% bad rows means good. Rebuilt files were mean diff 2–3.
- **Reassembly log**: `comb` ≈ 1–3 is a clean continuation. In strict mode, `th > 3` or `comb > 6` means
  nothing on the card continues the image ("data missing from here").
- **Orphan search**: a real fragment shows up as a **run of consecutive clusters whose positions climb
  ~700–1100 MCUs per cluster**, scoring ~2.5–7. The first cluster lands ~10 MCUs after the anchor end,
  because that's the `drop`. Isolated hits scoring ≥ 12 are noise; ignore them. A known true fragment scored
  6.9 and landed exactly at the right block.
- **repair_partial report**: compare variants (for example a run starting one cluster later) by
  `thumbnail-filled %` and `edge` cost. The lower edge cost plus fewer filled MCUs wins (IMG_0031: 0.4% filled,
  edge 3.3–3.9 for the right variant versus 1.7% filled, edge 6–7.5 for the wrong one).

## Things learned the hard way
- **Deleted FAT32 files have their FAT chain zeroed** (every FAT entry is 0x0), so only the directory entry's
  start cluster survives. The camera wrote around free-space holes, so many photos were 2–6 fragments, and
  carving that assumed contiguity broke them at the first hole.
- **A deleted FAT32 entry's start cluster can lose its high 16 bits.** IMG_0009 pointed at cluster 6
  (metadata). Try `cluster + 65536·k`. For IMG_0009 nothing matched, so it stayed lost.
- **Carved files keep junk after the real EOI.** File size comes from the directory entry or carver; one good
  original had 345 KB after EOI. Viewers stop at EOI, so it's harmless. Compare scans up to the decoder's end
  position, never to `rfind(FFD9)` (an embedded thumbnail also has an FFD9).
- **JPEG DC is differential**, so a fragment decoded after a gap has the wrong absolute brightness and colour.
  `patch.py` drops the first 10 MCUs (bad predictor) and fixes the DC offset from the thumbnail. Each fragment
  is tried at all 8 bit offsets.
- **Headerless fragments decode with the reference photo's Huffman tables.** The same camera uses the same
  tables (Canon: one DHT and one DQT segment, no restart markers).
- **A seam inside the first MCU row can't be scored** (there's no row above). Find the continuation by
  thumbnail match and force it in `override.json`: `{"IMG_0033.JPG": {"pre": [11818], "next": 11899}}`.
  The right one beat the runner-up by thumbnail difference 3.3 versus 120.
- **The coefficient decode → re-encode is bit-exact**, so repaired files keep every real byte. Only the gaps
  and moved fragments are re-encoded. EXIF (camera, date) survives because the original header is reused.
- **Thumbnail fill is 160×120 upscaled to 5184×3888.** It's fine at preview size and visibly soft up close.
  Tell the customer which photos have fill and roughly where (REPORT.txt).
- **Why the passes cascade**: each one fixes photos the others get wrong. Pass 1/2 always splice the best
  candidate, so their partial outputs can contain wrong clusters; only COMPLETE + thumbcheck-clean files count.
  Strict mode is the one that knows when to stop.
- **Research context**: DiskTuna (Joep van Steen; JPEG-Repair Toolkit, now "JAR – JPEG Auto Repair") is
  the reference for header grafting from a sample file, marker repair, and extracting embedded previews.
  No published method was found for reassembling fragments from the raw image or filling gaps from the
  thumbnail at coefficient level; this toolkit does both. If only the header is broken, a header graft from a
  reference photo (JPEG-Repair) is the faster fix.

## Limits / next ideas
- Baseline JPEG, 4:2:2 (H2V1) only, no restart markers (`config.py` refuses anything else with a clear
  error). Other cameras with 4:2:0 or DRI need `nblk`/sampling changes in `csrc/*.c`.
- FAT32 only in `scan.py` (exFAT cards >32 GB need a different layout parser; the rest works on cluster numbers).
- Possible improvement: trim the junk after EOI in delivered files (`size = decoder end + 2`).
- The orphan search compares MCU means only. A run that's mostly flat sky or wall matches weakly (IMG_0099
  scored 9–14 but was right; the steadily climbing positions are what proved it).

## Files
`config.py` env + geometry · `scan.py` cluster classify · `jdec.py`/`csrc/jdec.c` feature decoder + seam scoring ·
`jcoef.py`/`csrc/jcoef.c` bit-exact coefficient codec · `reasm_basic.py` passes 1–2 · `reasm_strict.py` pass 3 ·
`mark_taken.py` · `select_complete.py` · `orphan_runs.py` · `orphan_decode.py` · `orphan_search.py` ·
`run_scores.py` · `before_after_pdf.py` customer PDF · `patch.py` repair engine · `repair_partial.py` · `thumbcheck.py` · `thumbsetup.py` · `calib.py` ·
`examples/2026-12-canon-elph360/` (jobs.json, override.json, reports, a reasm log).
