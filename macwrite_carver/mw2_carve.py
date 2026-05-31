#!/usr/bin/env python3
"""
mw2_carve.py  --  File carver for MacWrite II / MacWrite Pro documents.

Why this exists
---------------
MacWrite II document data-forks have NO length field in the header and NO
end-of-file marker, which is why generic carvers (foremost, scalpel, photorec)
can't recover them: those tools need either a footer signature or a fixed size.

What we DO have, learned from 233 real sample files:
  * A very strong fixed 16-byte header magic.
  * Every file's logical length is a multiple of 256 bytes.
  * libmwaw (LibreOffice's import filter) parses the document's internal
    structure and ignores any trailing slack/garbage after the real content.

So the carving strategy is:
  1. Find every header by magic.
  2. Carve from each header to the start of the NEXT header (or EOF), capped.
  3. Round the length down to a 256-byte boundary, optionally trimming a
     trailing run of zero padding. This provably never drops real content
     (real length is a multiple of 256 <= the gap), and any extra slack is
     harmless because libmwaw stops at the true end of the document.

This assumes each document is stored contiguously on disk (the normal case on
floppies / small volumes). Fragmented files may carve incompletely -- use the
--convert validation pass to see which carved blobs actually open.

Usage
-----
  python3 mw2_carve.py IMAGE [IMAGE ...] -o OUTDIR
  python3 mw2_carve.py /path/to/floppies/ -o carved/        # dir = all files
  python3 mw2_carve.py disk.img -o carved/ --convert        # also make .docx

Output: one .mw2 file per recovered document, plus a manifest.csv.
"""
import argparse, os, sys, struct, csv, shutil, subprocess, tempfile, zipfile, re

# Font / desk-accessory names that appear in the header tables and aren't body text.
_NOISE = ("Helvetica", "Geneva", "Times", "Courier", "New York", "NewYork",
          "Monaco", "Palatino", "Symbol", "Chicago", "Claris", "Alarm Clock",
          "Control Panels", "Scrapbook")


def mw2_text(data, minrun=4):
    """Best-effort plain-text recovery straight from a MacWrite II data fork.

    Used when libmwaw cannot decode the document (format variant, or the file
    is fragmented on disk). Decodes the fork as Mac-Roman so curly quotes and
    accents survive, then keeps only runs that look like real prose.
    """
    s = data.decode("mac_roman", "ignore")
    runs = re.findall(r"[^\x00-\x08\x0b-\x1f]{%d,}" % minrun, s)
    out = []
    for r in runs:
        rs = r.strip()
        if len(rs) < minrun:
            continue
        texty = sum(c.isalpha() or c in " .,;:'\"!?()-–—’“”\t" for c in rs)
        if texty / len(rs) < 0.88:          # drop binary / style-table runs
            continue
        if len(rs) < 60 and " " not in rs:   # short token with no space = noise
            continue
        if sum(c.isalpha() for c in rs) < 4:
            continue
        if len(rs) < 30 and any(n in rs for n in _NOISE):
            continue
        out.append(r)
    return "\n".join(out)

# 16-byte signature common to every MacWrite II sample examined.
#   00 2e 00 2e 00 04 00 00 00 48 00 48 00 00 00 00
MAGIC = bytes.fromhex("002e002e000400000048004800000000")

ALIGN = 256          # all real MacWrite II files are a multiple of this
DEFAULT_MAX = 2_000_000   # cap on a single carved blob (bytes)
MIN_LEN = 512        # ignore absurdly tiny matches


def find_headers(data, magic=MAGIC):
    offs, pos = [], 0
    while True:
        i = data.find(magic, pos)
        if i < 0:
            break
        offs.append(i)
        pos = i + 1
    return offs


def carve_one(data, start, end, max_size, trim_zeros=True):
    """Return the carved bytes for a document beginning at `start`."""
    end = min(end, start + max_size, len(data))
    blob = data[start:end]
    # Round length down to a 256-byte boundary (never loses real content).
    n = (len(blob) // ALIGN) * ALIGN
    if trim_zeros:
        stripped = blob[:n].rstrip(b"\x00")
        # keep content padded up to the next 256 boundary
        n2 = ((len(stripped) + ALIGN - 1) // ALIGN) * ALIGN
        n2 = max(n2, ALIGN)
        n = min(n, max(n2, ALIGN))
    return blob[:n]


def iter_images(paths):
    for p in paths:
        if os.path.isdir(p):
            for dp, _, fns in os.walk(p):
                for fn in sorted(fns):
                    yield os.path.join(dp, fn)
        else:
            yield p


def docx_text_len(path):
    """Length of extracted text from a .docx (0 if unreadable/empty)."""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        return len(re.sub(r"<[^>]*>", "", xml).strip())
    except Exception:
        return 0


def find_soffice():
    for c in ("soffice", "libreoffice"):
        p = shutil.which(c)
        if p:
            return p
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    return mac if os.path.exists(mac) else None


def main():
    ap = argparse.ArgumentParser(description="Carve MacWrite II docs from raw images.")
    ap.add_argument("images", nargs="+", help="image file(s) or directory")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--max", type=int, default=DEFAULT_MAX,
                    help=f"max bytes per carved file (default {DEFAULT_MAX})")
    ap.add_argument("--no-trim", action="store_true",
                    help="do not trim trailing zero padding")
    ap.add_argument("--convert", action="store_true",
                    help="also convert each carved file to .docx and validate")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    soffice = find_soffice() if args.convert else None
    if args.convert and not soffice:
        print("!! --convert requested but LibreOffice not found; skipping conversion",
              file=sys.stderr)

    rows = []
    total = 0
    for img in iter_images(args.images):
        try:
            with open(img, "rb") as f:
                data = f.read()
        except OSError:
            continue
        offs = find_headers(data)
        if not offs:
            continue
        bounds = offs + [len(data)]
        print(f"[{os.path.basename(img)}] {len(offs)} header(s)")
        for idx, start in enumerate(offs):
            blob = carve_one(data, start, bounds[idx + 1], args.max,
                             trim_zeros=not args.no_trim)
            if len(blob) < MIN_LEN:
                continue
            name = f"{os.path.splitext(os.path.basename(img))[0]}_off{start:08x}.mw2"
            outp = os.path.join(args.outdir, name)
            with open(outp, "wb") as f:
                f.write(blob)
            total += 1
            row = {"image": os.path.basename(img), "offset": start,
                   "carved_bytes": len(blob), "file": name,
                   "status": "", "text_len": ""}
            rows.append(row)
            print(f"   off=0x{start:08x}  carved={len(blob):>8}  -> {name}")

    if args.convert and soffice:
        print("\n=== validating by conversion to .docx ===")
        prof = "-env:UserInstallation=file://" + tempfile.mkdtemp(prefix="lo_mw2_")
        for row in rows:
            src = os.path.join(args.outdir, row["file"])
            subprocess.run([soffice, prof, "--headless",
                            "--convert-to", "docx:MS Word 2007 XML",
                            "--outdir", args.outdir, src],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            docx = os.path.splitext(src)[0] + ".docx"
            tl = docx_text_len(docx) if os.path.exists(docx) else 0
            if tl >= 20:
                row["status"], row["text_len"] = "OK", tl
            else:
                # libmwaw couldn't decode it -> recover the words directly.
                if os.path.exists(docx):
                    os.remove(docx)
                txt = mw2_text(open(src, "rb").read())
                if len(txt.strip()) >= 20:
                    with open(os.path.splitext(src)[0] + ".txt", "w") as tf:
                        tf.write(txt)
                    row["status"], row["text_len"] = "text-only", len(txt)
                else:
                    row["status"], row["text_len"] = "FAILED", 0
            print(f"   {row['file']:32} {row['status']:9} text={row['text_len']}")

    man = os.path.join(args.outdir, "manifest.csv")
    with open(man, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["image", "offset", "carved_bytes",
                                          "file", "status", "text_len"])
        w.writeheader()
        w.writerows(rows)
    ok = sum(1 for r in rows if r["status"] == "OK")
    txtonly = sum(1 for r in rows if r["status"] == "text-only")
    failed = sum(1 for r in rows if r["status"] == "FAILED")
    print(f"\nCarved {total} document(s) -> {args.outdir}")
    if args.convert and soffice:
        print(f"  .docx (full formatting via libmwaw): {ok}")
        print(f"  .txt  (text recovered directly)    : {txtonly}")
        print(f"  unrecoverable                      : {failed}")
    print(f"Manifest: {man}")


if __name__ == "__main__":
    main()
