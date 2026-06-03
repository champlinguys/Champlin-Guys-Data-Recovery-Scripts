#!/usr/bin/env python3
"""
mw2_to_docx.py -- Convert MacWrite II / MacWrite Pro documents out of classic
HFS disk images, driven by the filesystem catalog instead of signature carving.

How this differs from the sibling ``macwrite_carver`` tool
----------------------------------------------------------
The carver scans raw bytes for a single MacWrite II header magic and assumes
each document is stored *contiguously*. That works well on simple floppies but
has two blind spots:

  * MacWrite II has more than one header variant (e.g. files beginning
    ``FF FF FF FC`` instead of ``00 2E 00 2E``); a single-magic scan misses some.
  * Fragmented documents carve incompletely, because carving can't follow the
    file across non-adjacent disk regions.

This tool sidesteps both by reading the HFS *catalog*: it selects files by their
real Mac type code (``MW2D`` / ``MWPR``) and reassembles each fork by following
the HFS *extent records* (including the extents-overflow B-tree), so fragmented
documents come out whole and we get the original filenames and folder layout.
The actual ``.mw2`` -> ``.docx`` (libmwaw) conversion and the Mac-Roman text
fallback are reused verbatim from ``macwrite_carver/mw2_carve.py``.

Usage
-----
  python3 mw2_to_docx.py IMAGE [IMAGE ...] -o OUTDIR
  python3 mw2_to_docx.py /path/to/floppies/ -o OUTDIR     # dir = every *.img

Output mirrors  OUTDIR/<volume-name>/<folder>/<file>.docx  (or .txt fallback).
Requires LibreOffice with the libmwaw filter for the .docx path.
"""
import argparse, os, sys, glob, subprocess, tempfile, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)                                   # hfsrec.py (this dir)
sys.path.insert(0, os.path.join(HERE, os.pardir, "macwrite_carver"))  # sibling

import hfsrec
import mw2_carve as C            # mw2_text, docx_text_len, find_soffice

MW_TYPES = {"MW2D", "MWPR"}      # MacWrite II + MacWrite Pro type codes


def iter_images(paths):
    for p in paths:
        if os.path.isdir(p):
            for f in sorted(glob.glob(os.path.join(p, "*.img")) +
                            glob.glob(os.path.join(p, "*.dsk"))):
                yield f
        else:
            yield p


def safe(name):
    return "".join(c if c not in "/\x00" else "_" for c in name) or "unnamed"


def convert(src_bytes, out_base, soffice, prof):
    """Write out_base.docx (preferred) or out_base.txt. Return (status, length)."""
    with tempfile.TemporaryDirectory() as td:
        tmp_in = os.path.join(td, "doc.mw2")
        with open(tmp_in, "wb") as f:
            f.write(src_bytes)
        if soffice:
            subprocess.run([soffice, prof, "--headless",
                            "--convert-to", "docx:MS Word 2007 XML",
                            "--outdir", td, tmp_in],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            tmp_docx = os.path.join(td, "doc.docx")
            tl = C.docx_text_len(tmp_docx) if os.path.exists(tmp_docx) else 0
            if tl >= 20:
                shutil.move(tmp_docx, out_base + ".docx")
                return "docx", tl
    text = C.mw2_text(src_bytes)
    if len(text.strip()) >= 20:
        with open(out_base + ".txt", "w") as f:
            f.write(text)
        return "text", len(text)
    return "FAILED", 0


def main():
    ap = argparse.ArgumentParser(description="Convert MacWrite II docs from HFS images to .docx")
    ap.add_argument("images", nargs="+", help="HFS image file(s) or a directory")
    ap.add_argument("-o", "--outdir", required=True)
    args = ap.parse_args()

    soffice = C.find_soffice()
    if not soffice:
        print("!! LibreOffice not found; will produce .txt only", file=sys.stderr)
    prof = ("-env:UserInstallation=file://" + tempfile.mkdtemp(prefix="lo_mw2_")) if soffice else ""
    os.makedirs(args.outdir, exist_ok=True)

    docx = txt = failed = 0
    for img in iter_images(args.images):
        try:
            vol = hfsrec.HFSVolume(img)
        except Exception as e:
            print(f"[{os.path.basename(img)}] skipped: {e}")
            continue
        entries, children = hfsrec.parse_catalog(vol)
        vol_dir = os.path.join(args.outdir, safe(vol.name or os.path.basename(img)))
        n = 0
        for depth, path, e in hfsrec.walk_tree(vol, entries, children):
            if e.type != hfsrec.CDR_FILE or e.ftype not in MW_TYPES or not e.dlen:
                continue
            n += 1
            rel = "/".join(safe(p) for p in path.strip("/").split("/"))
            out_base = os.path.join(vol_dir, rel)
            os.makedirs(os.path.dirname(out_base), exist_ok=True)
            ext = vol.fork_extents(e.cnid, 0x00, e.dextents, e.dlen)
            data = vol.read_extents(ext, e.dlen)
            if not any(data):                      # all zero -> past a truncated image
                print(f"  [{vol.name}] {rel:40} EMPTY (data past end of image)")
                failed += 1; continue
            status, length = convert(data, out_base, soffice, prof)
            print(f"  [{vol.name}] {rel:40} {status:6} {length}")
            if status == "docx": docx += 1
            elif status == "text": txt += 1
            else: failed += 1
        print(f"[{os.path.basename(img)}] {vol.name!r}: {n} MacWrite doc(s)")
    print(f"\n{docx} docx, {txt} text-only, {failed} empty/failed -> {args.outdir}/")


if __name__ == "__main__":
    main()
