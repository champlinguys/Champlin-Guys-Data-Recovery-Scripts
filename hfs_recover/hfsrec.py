#!/usr/bin/env python3
"""
hfsrec.py - Classic (HFS / MFS-era) Macintosh HFS volume parser & recovery tool.

Parses the Master Directory Block, reassembles the Catalog and Extents-Overflow
files by following their extent records, walks the catalog B-tree, and lists /
extracts files including fragmented forks. Designed for damaged / truncated
floppy images that mainstream tools (DMDE, Sleuth Kit) won't open.

Usage:
    python3 hfsrec.py <image> list                 # full tree
    python3 hfsrec.py <image> info                 # volume header summary
    python3 hfsrec.py <image> extract <outdir>     # dump all forks
"""
import sys, os, struct, datetime

# ---- low level readers -----------------------------------------------------

def u16(b, o): return struct.unpack_from(">H", b, o)[0]
def u32(b, o): return struct.unpack_from(">I", b, o)[0]
def s8(b, o):  return struct.unpack_from(">b", b, o)[0]

# HFS epoch: 1904-01-01 (seconds). Convert to readable UTC-ish string.
HFS_EPOCH = datetime.datetime(1904, 1, 1)
def hfsdate(v):
    if v == 0:
        return ""
    try:
        return (HFS_EPOCH + datetime.timedelta(seconds=v)).isoformat()
    except OverflowError:
        return "?"

def macroman(pstr):
    """Decode a MacRoman pascal string bytes -> str."""
    try:
        return pstr.decode("mac_roman")
    except Exception:
        return pstr.decode("latin-1", "replace")


class HFSVolume:
    SECTOR = 512

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        self.size = len(self.data)
        self.warnings = []
        self._parse_mdb()
        self._load_special_files()

    # -- raw helpers ---------------------------------------------------------
    def _read(self, off, length):
        """Read length bytes at byte offset; pad with zeros past EOF (truncated img)."""
        end = off + length
        if off >= self.size:
            self.warnings.append(f"read fully past EOF at {off}")
            return b"\x00" * length
        chunk = self.data[off:end]
        if len(chunk) < length:
            self.warnings.append(f"read past EOF: wanted {length} at {off}, got {len(chunk)}")
            chunk = chunk + b"\x00" * (length - len(chunk))
        return chunk

    def ablk_offset(self, ablk):
        """Byte offset of allocation block number ablk."""
        return (self.drAlBlSt + ablk * self.sectors_per_ablk) * self.SECTOR

    def read_extents(self, extents, length):
        """extents = list of (startBlock, blockCount). Return reassembled bytes
        up to length, following allocation blocks."""
        out = bytearray()
        for start, count in extents:
            if count == 0:
                continue
            off = self.ablk_offset(start)
            out += self._read(off, count * self.ablk_size)
            if len(out) >= length:
                break
        return bytes(out[:length])

    # -- MDB -----------------------------------------------------------------
    def _parse_mdb(self):
        b = self._read(2 * self.SECTOR, self.SECTOR)  # sector 2
        if b[0:2] != b"BD":
            raise ValueError(f"No HFS MDB signature at sector 2 (got {b[0:2]!r})")
        self.drCrDate  = u32(b, 0x02)
        self.drLsMod   = u32(b, 0x06)
        self.drAtrb    = u16(b, 0x0A)
        self.drNmFls   = u16(b, 0x0C)
        self.drVBMSt   = u16(b, 0x0E)
        self.drNmAlBlks= u16(b, 0x12)
        self.ablk_size = u32(b, 0x14)          # drAlBlkSiz
        self.drClpSiz  = u32(b, 0x18)
        self.drAlBlSt  = u16(b, 0x1C)
        self.drNxtCNID = u32(b, 0x1E)
        self.drFreeBks = u16(b, 0x22)
        vnlen = b[0x24]
        self.name = macroman(b[0x25:0x25 + min(vnlen, 27)])
        self.drFilCnt = u32(b, 0x54)
        self.drDirCnt = u32(b, 0x58)
        self.sectors_per_ablk = self.ablk_size // self.SECTOR

        # Extents-overflow file
        self.xt_size = u32(b, 0x82)
        self.xt_extents = self._extrec(b, 0x86)
        # Catalog file
        self.ct_size = u32(b, 0x92)
        self.ct_extents = self._extrec(b, 0x96)

    @staticmethod
    def _extrec(b, off):
        """Parse a 3-entry HFS extent record -> list of (start, count) non-empty."""
        ex = []
        for i in range(3):
            start = u16(b, off + i * 4)
            count = u16(b, off + i * 4 + 2)
            if count:
                ex.append((start, count))
        return ex

    # -- special files -------------------------------------------------------
    def _load_special_files(self):
        # Extents overflow first (catalog walking may need it for fragmented forks)
        self.xt_data = self.read_extents(self.xt_extents, self.xt_size)
        self.extents_btree = BTree(self.xt_data) if self.xt_size else None
        self.ct_data = self.read_extents(self.ct_extents, self.ct_size)
        self.catalog_btree = BTree(self.ct_data)

    # -- extents overflow lookup --------------------------------------------
    def overflow_extents(self, cnid, fork_type, start_fabn):
        """Look up additional extents for a fork from the extents-overflow B-tree.
        fork_type: 0x00 data, 0xFF resource. Returns list of (start,count)."""
        if not self.extents_btree:
            return []
        result = []
        for key, datarec in self.extents_btree.leaf_records():
            if len(key) < 7:
                continue
            xkrFkType = key[1]
            xkrFNum = u32(key, 2)
            xkrFABN = u16(key, 6)
            if xkrFNum == cnid and xkrFkType == fork_type and xkrFABN >= start_fabn:
                ex = self._extrec(datarec_pad(datarec), 0)
                result.append((xkrFABN, ex))
        result.sort()
        merged = []
        for _, ex in result:
            merged.extend(ex)
        return merged

    def fork_extents(self, cnid, fork_type, base_extents, logical_len):
        """Return the full extent list for a fork, consulting extents overflow if
        the base (3) extents don't cover the logical length."""
        extents = list(base_extents)
        covered = sum(c for _, c in extents) * self.ablk_size
        if covered < logical_len:
            start_fabn = sum(c for _, c in extents)
            extents += self.overflow_extents(cnid, fork_type, start_fabn)
        return extents


def datarec_pad(d):
    if len(d) < 12:
        d = d + b"\x00" * (12 - len(d))
    return d


# ---- B-tree ----------------------------------------------------------------

class BTree:
    """Generic classic-HFS B-tree reader over a reassembled file image."""
    def __init__(self, filedata):
        self.data = filedata
        # Header node is node 0. Need node size from BTHeaderRec.
        # Node descriptor is 14 bytes; header rec follows.
        if len(filedata) < 512:
            raise ValueError("B-tree file too small")
        # bthNodeSize at offset 14+18 = 32 within node 0
        self.node_size = u16(filedata, 14 + 18) or 512
        self.depth     = u16(filedata, 14 + 0)
        self.root      = u32(filedata, 14 + 2)
        self.nrecs     = u32(filedata, 14 + 6)
        self.first_leaf= u32(filedata, 14 + 10)
        self.last_leaf = u32(filedata, 14 + 14)
        self.n_nodes   = u32(filedata, 14 + 22)

    def node(self, n):
        off = n * self.node_size
        return self.data[off:off + self.node_size]

    def node_records(self, node):
        """Return list of record byte-slices for a node, parsing the offset table."""
        if len(node) < 14:
            return None, []
        fLink = u32(node, 0)
        bLink = u32(node, 4)
        ndType = node[8]
        if ndType >= 128:
            ndType -= 256  # signed
        nrecs = u16(node, 10)
        recs = []
        ns = len(node)
        # offsets stored at end of node, 2 bytes each, reversed
        for i in range(nrecs):
            ofs_pos = ns - 2 * (i + 1)
            if ofs_pos < 0:
                break
            start = u16(node, ofs_pos)
            # end = offset of previous record (i-1), or for last the free-space ptr
            if i == 0:
                # next offset entry points to free space / record end
                end_pos = ns - 2 * (i + 2)
                end = u16(node, end_pos) if end_pos >= 0 else start
            else:
                end_pos = ns - 2 * (i + 1 + 1)
                end = u16(node, end_pos) if end_pos >= 0 else start
            if end < start or end > ns:
                end = start
            recs.append(node[start:end])
        return ndType, recs

    def leaf_records(self):
        """Generator yielding (key_bytes, data_bytes) for every leaf record,
        walking the leaf chain from first_leaf via fLink (robust to depth)."""
        seen = set()
        n = self.first_leaf
        # If first_leaf is 0/garbage, fall back to scanning every node.
        if n == 0 or n >= self.n_nodes:
            yield from self._scan_all_leaves()
            return
        while n and n not in seen:
            seen.add(n)
            node = self.node(n)
            if len(node) < 14:
                break
            ndType, recs = self.node_records(node)
            fLink = u32(node, 0)
            if ndType == -1:  # leaf
                for r in recs:
                    kv = split_key_data(r)
                    if kv:
                        yield kv
            n = fLink
            if n in seen:
                break

    def _scan_all_leaves(self):
        for n in range(self.n_nodes or (len(self.data)//self.node_size)):
            node = self.node(n)
            if len(node) < 14:
                continue
            ndType, recs = self.node_records(node)
            if ndType == -1:
                for r in recs:
                    kv = split_key_data(r)
                    if kv:
                        yield kv


def split_key_data(rec):
    """Split a B-tree leaf record into (key, data). key length is rec[0]."""
    if not rec:
        return None
    keylen = rec[0]
    if keylen == 0:
        return None
    # key occupies keylen+1 bytes (incl length byte); data is word-aligned after.
    # Return key WITH the leading length byte so field offsets match Inside Mac
    # (ckrParID @2, ckrCName @6 ; extents xkrFNum @2, xkrFABN @6).
    key = rec[0:1 + keylen]
    data_off = 1 + keylen
    if data_off % 2 == 1:
        data_off += 1  # align to even boundary
    data = rec[data_off:]
    return (key, data)


# ---- catalog records -------------------------------------------------------

CDR_DIR, CDR_FILE, CDR_DIRTHREAD, CDR_FILETHREAD = 1, 2, 3, 4

class CatEntry:
    pass

def parse_catalog(vol):
    """Build {cnid: dir_or_file_entry} and parent->children map."""
    entries = {}   # cnid -> entry
    children = {}  # parent_cnid -> list of (name, entry)
    for key, data in vol.catalog_btree.leaf_records():
        if len(key) < 6 or len(data) < 1:
            continue
        parID = u32(key, 2)
        nlen = key[6] if len(key) > 6 else 0
        name = macroman(key[7:7 + nlen])
        cdrType = data[0]
        e = CatEntry()
        e.parID = parID
        e.name = name
        e.type = cdrType
        if cdrType == CDR_DIR:
            e.flags = u16(data, 2)
            e.valence = u16(data, 4)
            e.cnid = u32(data, 6)
            e.crdate = u32(data, 10)
            e.mddate = u32(data, 14)
            entries[e.cnid] = e
            children.setdefault(parID, []).append((name, e))
        elif cdrType == CDR_FILE:
            e.flags = data[2]
            e.ftype = data[4:8].decode("mac_roman", "replace")
            e.creator = data[8:12].decode("mac_roman", "replace")
            e.cnid = u32(data, 20)
            e.dlen = u32(data, 26)   # data fork logical len
            e.dplen = u32(data, 30)
            e.rlen = u32(data, 36)   # resource fork logical len
            e.rplen = u32(data, 40)
            e.crdate = u32(data, 44)
            e.mddate = u32(data, 48)
            e.dextents = HFSVolume._extrec(data, 74)
            e.rextents = HFSVolume._extrec(data, 86)
            entries[e.cnid] = e
            children.setdefault(parID, []).append((name, e))
        # thread records (3,4) ignored for listing
    return entries, children


def walk_tree(vol, entries, children, root=2):
    """Yield (depth, path, entry) for the whole tree starting at root dir (CNID 2)."""
    def rec(cnid, depth, prefix):
        for name, e in sorted(children.get(cnid, []), key=lambda x: x[0].lower()):
            path = prefix + "/" + name
            yield (depth, path, e)
            if e.type == CDR_DIR:
                yield from rec(e.cnid, depth + 1, path)
    yield from rec(root, 0, "")


# ---- CLI -------------------------------------------------------------------

def cmd_info(vol):
    print(f"Volume name : {vol.name!r}")
    print(f"Created     : {hfsdate(vol.drCrDate)}")
    print(f"Modified    : {hfsdate(vol.drLsMod)}")
    print(f"Alloc blocks: {vol.drNmAlBlks} x {vol.ablk_size}B  (free {vol.drFreeBks})")
    print(f"AlBlSt      : sector {vol.drAlBlSt}")
    print(f"Files/Dirs  : {vol.drFilCnt} files / {vol.drDirCnt} dirs")
    print(f"Catalog     : {vol.ct_size} bytes, extents {vol.ct_extents}")
    print(f"Extents file: {vol.xt_size} bytes, extents {vol.xt_extents}")
    print(f"Image size  : {vol.size} bytes "
          f"(full volume needs {(vol.drAlBlSt + vol.drNmAlBlks*vol.sectors_per_ablk + 2)*512})")
    if vol.catalog_btree:
        bt = vol.catalog_btree
        print(f"Catalog btree: nodesize {bt.node_size}, depth {bt.depth}, "
              f"root {bt.root}, leafrecs {bt.nrecs}, nodes {bt.n_nodes}")
    if vol.warnings:
        print(f"** {len(vol.warnings)} I/O warnings (truncated/damaged image)")

def cmd_list(vol):
    entries, children = parse_catalog(vol)
    cmd_info(vol)
    print("-" * 70)
    nf = nd = 0
    for depth, path, e in walk_tree(vol, entries, children):
        indent = "  " * depth
        if e.type == CDR_DIR:
            nd += 1
            print(f"{indent}{e.name}/   [dir cnid={e.cnid} valence={e.valence}]")
        else:
            nf += 1
            tc = f"{e.ftype}/{e.creator}".strip()
            frag = ""
            if len(e.dextents) > 1 or len(e.rextents) > 1:
                frag = "  *fragmented*"
            print(f"{indent}{e.name}   [{tc}] data={e.dlen} rsrc={e.rlen} "
                  f"cnid={e.cnid}{frag}")
    print("-" * 70)
    print(f"Listed {nf} files, {nd} dirs (catalog claims {vol.drFilCnt}f/{vol.drDirCnt}d)")

def sanitize(name):
    return "".join(c if c not in '/\x00' else "_" for c in name) or "unnamed"

def cmd_extract(vol, outdir):
    entries, children = parse_catalog(vol)
    os.makedirs(outdir, exist_ok=True)
    count = 0
    for depth, path, e in walk_tree(vol, entries, children):
        rel = "/".join(sanitize(p) for p in path.strip("/").split("/"))
        if e.type == CDR_DIR:
            os.makedirs(os.path.join(outdir, rel), exist_ok=True)
            continue
        target_dir = os.path.join(outdir, os.path.dirname(rel))
        os.makedirs(target_dir, exist_ok=True)
        base = os.path.join(outdir, rel)
        # data fork
        if e.dlen:
            ext = vol.fork_extents(e.cnid, 0x00, e.dextents, e.dlen)
            data = vol.read_extents(ext, e.dlen)
            with open(base, "wb") as f:
                f.write(data)
            count += 1
        # resource fork -> .rsrc sidecar
        if e.rlen:
            ext = vol.fork_extents(e.cnid, 0xFF, e.rextents, e.rlen)
            data = vol.read_extents(ext, e.rlen)
            with open(base + ".rsrc", "wb") as f:
                f.write(data)
            count += 1
    print(f"Extracted {count} forks to {outdir}")
    if vol.warnings:
        print(f"** {len(vol.warnings)} I/O warnings during read (truncated image): "
              f"recovered data may be partial")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    img, cmd = sys.argv[1], sys.argv[2]
    vol = HFSVolume(img)
    if cmd == "info":
        cmd_info(vol)
    elif cmd == "list":
        cmd_list(vol)
    elif cmd == "extract":
        cmd_extract(vol, sys.argv[3] if len(sys.argv) > 3 else "recovered")
    else:
        print("unknown command", cmd)

if __name__ == "__main__":
    main()
