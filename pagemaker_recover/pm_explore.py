#!/usr/bin/env python3
"""
pm_explore.py - reverse-engineering explorer for Aldus PageMaker 4/5 files.

Dev tool used to map the PM4/5 binary format (see FORMAT_NOTES.md for the
findings it produced). Not needed to run the converter.

Usage:
    python3 pm_explore.py FILE header          # annotated header dump
    python3 pm_explore.py FILE strings         # prose runs with offsets
    python3 pm_explore.py FILE fonts           # locate font-name table
    python3 pm_explore.py FILE pointers        # header words that look like file offsets
    python3 pm_explore.py FILE refs OFFSET     # who references OFFSET (u16/u32, both endians)
    python3 pm_explore.py FILE hex OFFSET LEN  # hex dump slice
"""
import re, struct, sys


def u16(b, o, be=True): return struct.unpack_from(">H" if be else "<H", b, o)[0]
def u32(b, o, be=True): return struct.unpack_from(">I" if be else "<I", b, o)[0]


def load(path):
    data = open(path, "rb").read()
    if len(data) < 0x40 or data[6:8] not in (b"\x99\xff", b"\xff\x99"):
        print(f"warning: {path} lacks the PM 99FF signature at offset 6", file=sys.stderr)
    big_endian = data[6:8] == b"\x99\xff"
    return data, big_endian


def hexdump(data, start, length):
    for off in range(start, min(start + length, len(data)), 16):
        row = data[off:off + 16]
        hx = " ".join(f"{b:02x}" for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"{off:06x}: {hx:<48} {asc}")


def cmd_header(data, be):
    print(f"size={len(data)}  bigEndian={be}  version_byte@0x0B=0x{data[0x0B]:02x} "
          f"({ {2: 'PM4', 6: 'PM5'}.get(data[0x0B], '?') })")
    hexdump(data, 0, 0x100)


def prose_runs(data, minlen=16):
    """Yield (offset, text) for MacRoman runs that look like prose."""
    s = data.decode("mac_roman")
    for m in re.finditer(r"[^\x00-\x08\x0b-\x1f]{%d,}" % minlen, s):
        t = m.group()
        letters = sum(c.isalpha() or c in " .,;:'\"!?()-" for c in t)
        if letters / len(t) >= 0.85 and " " in t:
            yield m.start(), t


def cmd_strings(data, be):
    for off, t in prose_runs(data):
        print(f"0x{off:06x} +{len(t):5}  {t[:80]!r}")


def cmd_fonts(data, be):
    # Look for clusters of known font names to locate the font table.
    for name in (b"Times", b"Helvetica", b"Bookman", b"Palatino", b"Courier",
                 b"New Century Schlbk", b"New Caledonia", b"Zapf"):
        pos = 0
        while True:
            i = data.find(name, pos)
            if i < 0:
                break
            print(f"0x{i:06x}  {name.decode()}")
            hexdump(data, max(0, i - 16), 48)
            print()
            pos = i + 1


def cmd_pointers(data, be):
    # Any u16/u32 in the first 0x60 bytes that lands inside the file.
    for off in range(0, 0x60, 2):
        v16 = u16(data, off, be)
        line = f"0x{off:02x}: u16={v16:6} (0x{v16:04x})"
        if 0x40 <= v16 < len(data):
            line += "  <-- in-file"
        if off + 4 <= len(data):
            v32 = u32(data, off, be)
            line += f"   u32={v32:10} (0x{v32:08x})"
            if 0x40 <= v32 < len(data):
                line += "  <-- in-file"
        print(line)


def cmd_refs(data, be, target):
    """Find u16/u32 fields anywhere in the file whose value is near `target`."""
    for width, fmt_be, fmt_le in ((2, ">H", "<H"), (4, ">I", "<I")):
        for off in range(0, len(data) - width, 2):
            for fmt, label in ((fmt_be, "BE"), (fmt_le, "LE")):
                v = struct.unpack_from(fmt, data, off)[0]
                if target - 8 <= v <= target + 8:
                    print(f"0x{off:06x}: u{width*8}{label} = 0x{v:x} (target 0x{target:x})")
                    break  # don't double-report same offset for both endians


def parse_toc(data, be):
    """PM4/5 TOC: u16@0x2E = entry count, u32@0x30 = table offset.
    16-byte entries: type u16, count u16, offset u32, 0xFFFF, 0x8000|type, u32 0."""
    n = u16(data, 0x2E, be)
    toc_off = u32(data, 0x30, be)
    entries = []
    for i in range(n):
        p = toc_off + i * 16
        if p + 16 > len(data):
            break
        entries.append({
            "idx": i,
            "type": u16(data, p, be),
            "count": u16(data, p + 2, be),
            "offset": u32(data, p + 4, be),
        })
    return entries


def cmd_toc(data, be):
    entries = parse_toc(data, be)
    runs = list(prose_runs(data))
    # sort populated entries by offset to infer extents (to next entry's offset)
    pop = sorted([e for e in entries if e["count"]], key=lambda e: e["offset"])
    print(f"{len(entries)} TOC entries, {len(pop)} populated")
    for i, e in enumerate(pop):
        end = pop[i + 1]["offset"] if i + 1 < len(pop) else len(data)
        text_here = [r for r in runs if e["offset"] <= r[0] < end]
        chars = sum(len(t) for _, t in text_here)
        mark = f"  <== {len(text_here)} prose runs, {chars} chars" if text_here else ""
        print(f"  type=0x{e['type']:02x} count={e['count']:3} "
              f"off=0x{e['offset']:06x}..0x{end:06x} ({end-e['offset']:6}B){mark}")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    path, cmd = sys.argv[1], sys.argv[2]
    data, be = load(path)
    if cmd == "header":
        cmd_header(data, be)
    elif cmd == "toc":
        cmd_toc(data, be)
    elif cmd == "strings":
        cmd_strings(data, be)
    elif cmd == "fonts":
        cmd_fonts(data, be)
    elif cmd == "pointers":
        cmd_pointers(data, be)
    elif cmd == "refs":
        cmd_refs(data, be, int(sys.argv[3], 0))
    elif cmd == "hex":
        hexdump(data, int(sys.argv[3], 0), int(sys.argv[4], 0))
    else:
        print("unknown command", cmd)


if __name__ == "__main__":
    main()
