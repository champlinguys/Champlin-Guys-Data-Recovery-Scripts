#!/usr/bin/env python3
"""
pm_to_docx.py - recover text (with basic character styling) from Aldus
PageMaker 4/5 documents and write .docx.

No open-source tool reads these: LibreOffice's libpagemaker only handles
PageMaker 6.x, InDesign dropped PageMaker import, and Adobe killed the
product in 2001. The format was reverse-engineered from real recovery jobs -
see FORMAT_NOTES.md for the structures this parser relies on.

What it recovers per document:
  * every live story's text (paragraphs preserved; MacRoman -> UTF-8),
  * per-run character styling: font family, size, bold/italic/underline,
  * optionally, prose fragments from slack space (deleted/older drafts).

Usage:
    python3 pm_to_docx.py FILE [FILE ...] -o OUTDIR
    python3 pm_to_docx.py /path/dir/ -o OUTDIR      # every PM file in dir

Output: OUTDIR/<name>.docx per document (plus <name>.fragments.txt when
slack text is found), and a manifest.csv. Pure Python 3, stdlib only.
"""
import argparse, csv, os, re, struct, sys, zipfile

# QuickDraw face bits
FACE_BOLD, FACE_ITALIC, FACE_UNDERLINE = 0x01, 0x02, 0x04

TOC_COUNT_OFF = 0x2E
TOC_OFFSET_OFF = 0x30
REC_TEXT, REC_FONTS, REC_STYLES = 0x0D, 0x13, 0x1C
FONT_ENTRY_SIZE = 0x90
STYLE_ENTRY_SIZE = 26


class NotPageMaker(Exception):
    pass


class PMFile:
    def __init__(self, path):
        self.path = path
        self.data = open(path, "rb").read()
        d = self.data
        if len(d) < 0x40:
            raise NotPageMaker("file too small")
        if d[6:8] == b"\x99\xff":
            self.be = True          # Mac
        elif d[6:8] == b"\xff\x99":
            self.be = False         # Windows
        else:
            raise NotPageMaker("no PageMaker signature at offset 6")
        self.version = {2: "PM4", 6: "PM5"}.get(d[0x0B], f"PM?({d[0x0B]})")
        self.toc = self._parse_toc()

    def u16(self, off): return struct.unpack_from(">H" if self.be else "<H", self.data, off)[0]
    def u32(self, off): return struct.unpack_from(">I" if self.be else "<I", self.data, off)[0]

    def _parse_toc(self):
        n = self.u16(TOC_COUNT_OFF)
        base = self.u32(TOC_OFFSET_OFF)
        if not (0x40 <= base < len(self.data)) or not (0 < n <= 256):
            raise NotPageMaker("TOC pointer out of range (not PM4/5 layout?)")
        toc = []
        for i in range(n):
            p = base + i * 16
            if p + 16 > len(self.data):
                break
            rtype, count, off = self.u16(p), self.u16(p + 2), self.u32(p + 4)
            if count and off < len(self.data):
                toc.append((rtype, count, off))
        if not toc:
            raise NotPageMaker("empty TOC")
        return toc

    def fonts(self):
        """Font index -> name, from the first 0x13 record."""
        table = {}
        for rtype, count, off in self.toc:
            if rtype != REC_FONTS:
                continue
            for i in range(count):
                p = off + i * FONT_ENTRY_SIZE
                raw = self.data[p:p + 0x40].split(b"\0")[0]
                if raw:
                    table[i] = raw.decode("mac_roman", "replace")
            break
        return table

    def stories(self):
        """List of (text, style_runs). style_runs is a list of
        (length, fontIdx, sizeTenths, faceBits), or None when the paired
        style record doesn't validate against the text length."""
        texts = [(count, off) for rtype, count, off in self.toc if rtype == REC_TEXT]
        styles = [(count, off) for rtype, count, off in self.toc if rtype == REC_STYLES]
        out = []
        for i, (count, off) in enumerate(texts):
            raw = self.data[off:off + count]
            text = raw.decode("mac_roman", "replace")
            runs = None
            if i < len(styles):
                scount, soff = styles[i]
                cand = []
                for j in range(scount):
                    p = soff + j * STYLE_ENTRY_SIZE
                    if p + STYLE_ENTRY_SIZE > len(self.data):
                        break
                    cand.append((self.u16(p), self.u16(p + 2), self.u16(p + 4),
                                 self.data[p + 0x0B]))
                # invariant: run lengths cover the story exactly (tolerate 2)
                if cand and abs(sum(r[0] for r in cand) - len(raw)) <= 2:
                    runs = cand
            out.append((text, runs))
        return out

    def live_ranges(self):
        """Byte ranges holding live story text (for slack detection)."""
        return [(off, off + count) for rtype, count, off in self.toc if rtype == REC_TEXT]

    def slack_fragments(self, minlen=16):
        """Prose runs that live OUTSIDE the live stories - remnants of
        deleted/older drafts. Never mixed into the main output."""
        live = self.live_ranges()
        s = self.data.decode("mac_roman")
        frags = []
        for m in re.finditer(r"[^\x00-\x08\x0b-\x1f]{%d,}" % minlen, s):
            t = m.group().strip()
            if len(t) < minlen or " " not in t:
                continue
            letters = sum(c.isalpha() or c in " .,;:'\"!?()-" for c in t)
            if letters / len(t) < 0.85:
                continue
            if any(a <= m.start() < b for a, b in live):
                continue
            frags.append(t)
        return frags


# ---- .docx writer (stdlib only) --------------------------------------------

def esc(t):
    # PM stories embed special marker bytes (e.g. 0x15/0x16 page-number
    # markers) that are illegal in XML 1.0 even escaped - drop them. This
    # runs after style runs are aligned, so run lengths stay correct.
    t = "".join(c for c in t if ord(c) >= 0x20 or c == "\t")
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def run_xml(text, font, size_tenths, face):
    props = []
    if font:
        props.append(f'<w:rFonts w:ascii="{esc(font)}" w:hAnsi="{esc(font)}"/>')
    if face & FACE_BOLD:
        props.append("<w:b/>")
    if face & FACE_ITALIC:
        props.append("<w:i/>")
    if face & FACE_UNDERLINE:
        props.append('<w:u w:val="single"/>')
    if size_tenths:
        props.append(f'<w:sz w:val="{size_tenths // 5}"/>')  # tenths-pt -> half-pt
    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    body = "".join("<w:tab/>" if c == "\t"
                   else f'<w:t xml:space="preserve">{esc(c)}</w:t>'
                   for c in re.split(r"(\t)", text) if c)
    return f"<w:r>{rpr}{body}</w:r>"


def story_paragraphs(text, runs, fonts):
    """Yield paragraphs; each is a list of (chunk, font, sizeTenths, face)."""
    # expand runs into a per-character style index; None style when no runs
    styled = []           # list of (char, run_id)
    if runs:
        pos = 0
        for rid, (ln, *_rest) in enumerate(runs):
            for c in text[pos:pos + ln]:
                styled.append((c, rid))
            pos += ln
        for c in text[pos:]:
            styled.append((c, len(runs) - 1))
    else:
        styled = [(c, None) for c in text]

    para = []
    for c, rid in styled:
        if c == "\r":
            yield para
            para = []
        else:
            para.append((c, rid))
    if para:
        yield para


def write_docx(path, stories, fonts):
    doc_parts = []
    for text, runs in stories:
        for para in story_paragraphs(text, runs, fonts):
            if not para:
                doc_parts.append("<w:p/>")
                continue
            xml_runs, buf, cur = [], [], para[0][1]
            for c, rid in para:
                if rid != cur:
                    xml_runs.append((cur, "".join(buf)))
                    buf, cur = [], rid
                buf.append(c)
            xml_runs.append((cur, "".join(buf)))
            ps = []
            for rid, chunk in xml_runs:
                if rid is None or runs is None:
                    ps.append(run_xml(chunk, None, 0, 0))
                else:
                    ln, fidx, size, face = runs[rid]
                    ps.append(run_xml(chunk, fonts.get(fidx), size, face))
            doc_parts.append(f"<w:p>{''.join(ps)}</w:p>")

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(doc_parts)}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)


# ---- CLI --------------------------------------------------------------------

def iter_inputs(paths):
    for p in paths:
        if os.path.isdir(p):
            for fn in sorted(os.listdir(p)):
                fp = os.path.join(p, fn)
                if os.path.isfile(fp):
                    yield fp
        else:
            yield p


def dedupe(stories):
    """Drop stories whose text exactly duplicates an earlier one (PM docs
    sometimes carry two identical copies of a story)."""
    seen, out, dropped = set(), [], 0
    for text, runs in stories:
        key = text.strip()
        if key and key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append((text, runs))
    return out, dropped


def main():
    ap = argparse.ArgumentParser(description="Recover PageMaker 4/5 documents to .docx")
    ap.add_argument("inputs", nargs="+", help="PM file(s) or a directory")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--keep-duplicates", action="store_true",
                    help="keep stories whose text duplicates an earlier story")
    ap.add_argument("--no-slack", action="store_true",
                    help="do not write <name>.fragments.txt for slack-space text")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    rows = []
    for path in iter_inputs(args.inputs):
        name = os.path.basename(path)
        try:
            pm = PMFile(path)
        except NotPageMaker as e:
            if os.path.isdir(args.inputs[0]):
                continue            # silently skip non-PM files in dir mode
            print(f"[{name}] skipped: {e}")
            rows.append({"file": name, "status": f"skipped: {e}", "version": "",
                         "stories": 0, "chars": 0, "styled": 0, "fragments": 0})
            continue

        fonts = pm.fonts()
        stories = pm.stories()
        dropped = 0
        if not args.keep_duplicates:
            stories, dropped = dedupe(stories)
        chars = sum(len(t) for t, _ in stories)
        styled = sum(1 for _, r in stories if r)

        out_docx = os.path.join(args.outdir, name + ".docx")
        write_docx(out_docx, stories, fonts)

        frags = [] if args.no_slack else pm.slack_fragments()
        if frags:
            with open(os.path.join(args.outdir, name + ".fragments.txt"), "w") as f:
                f.write("Recovered fragments from slack space (deleted/older drafts).\n"
                        "These are NOT part of the live document; fragments may be "
                        "truncated mid-word.\n" + "=" * 70 + "\n\n")
                f.write("\n\n---\n\n".join(frags))

        note = f", {dropped} duplicate story dropped" if dropped else ""
        print(f"[{name}] {pm.version}: {len(stories)} story(ies), {chars} chars, "
              f"{styled} with styling, {len(frags)} slack fragment(s){note}")
        rows.append({"file": name, "status": "ok", "version": pm.version,
                     "stories": len(stories), "chars": chars, "styled": styled,
                     "fragments": len(frags)})

    man = os.path.join(args.outdir, "manifest.csv")
    with open(man, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "status", "version", "stories",
                                          "chars", "styled", "fragments"])
        w.writeheader()
        w.writerows(rows)
    print(f"Manifest: {man}")


if __name__ == "__main__":
    main()
