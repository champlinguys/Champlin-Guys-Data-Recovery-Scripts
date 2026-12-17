"""Job configuration. Everything job-specific comes from environment variables
(put them in a job.env and `source` it) so the code itself never needs editing.

  JR_IMG   raw image of the card/drive (dd/ddrescue image, MBR or bare FAT32)      required
  JR_WORK  per-job work dir for scan.pkl, taken.json, npy caches, outputs           default: cwd
  JR_FIX   folder of carved / damaged JPEGs to repair                               required for scan/reasm
  JR_GOOD  folder of known-good JPEGs recovered from the same card (optional; their clusters are marked taken)
  JR_REF   one known-good JPEG from the same camera at the same resolution          required
           (sets MCU geometry + is the decoder self-test in calib.py)
"""
import os, struct, pickle

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.environ.get('JR_IMG', '')
WORK = os.path.abspath(os.environ.get('JR_WORK', os.getcwd()))
FIX = os.environ.get('JR_FIX', '')
GOOD = os.environ.get('JR_GOOD', '')
REF = os.environ.get('JR_REF', '')


def lib(name):
    return os.path.join(HERE, 'build', name)


def wpath(*p):
    return os.path.join(WORK, *p)


def _sof_geometry(path):
    """MCUs per row / MCU rows from the reference JPEG's SOF0. Only baseline H2V1 (4:2:2) is supported:
    the C decoder hard-codes 4 blocks per MCU (Y Y Cb Cr). That is what Canon compacts (ELPH/IXUS) write."""
    d = open(path, 'rb').read(1 << 20)
    i = 2
    while i < len(d) - 4:
        if d[i] != 0xFF:
            raise ValueError(f'{path}: lost marker sync at {i}')
        m = d[i + 1]
        L = struct.unpack('>H', d[i + 2:i + 4])[0]
        if m in (0xC1, 0xC2, 0xC3, 0xC9, 0xCA):
            raise ValueError(f'{path}: SOF{m - 0xC0} (progressive/extended) is not supported, baseline only')
        if m == 0xC0:
            seg = d[i + 4:i + 2 + L]
            H, W = struct.unpack('>HH', seg[1:5])
            nc = seg[5]
            samp = [seg[6 + 3 * k + 1] for k in range(nc)]
            if nc != 3 or samp != [0x21, 0x11, 0x11]:
                raise ValueError(f'{path}: sampling {[hex(s) for s in samp]} - only 4:2:2 H2V1 (0x21,0x11,0x11) supported')
            return -(-W // 16), -(-H // 8), W, H
        i += 2 + L
    raise ValueError(f'{path}: no SOF0 found')


if REF:
    MPR, ROWS, WIDTH, HEIGHT = _sof_geometry(REF)
else:   # Canon PowerShot ELPH 360 HS full-size 5184x3888 (first job this was built for)
    MPR, ROWS, WIDTH, HEIGHT = 324, 486, 5184, 3888
NMCU = MPR * ROWS


def fat32_geometry(img=None):
    """Find the FAT32 volume in the image (MBR partition 1, or a bare volume) and return its layout."""
    img = img or IMG
    with open(img, 'rb') as f:
        s0 = f.read(512)
        part = 0
        if s0[82:87] != b'FAT32':
            ptype = s0[450]
            if s0[510:512] != b'\x55\xaa' or ptype not in (0x0B, 0x0C, 0x1B, 0x1C):
                raise ValueError(f'no FAT32 boot sector or FAT32 MBR partition in {img} (type {ptype:#x})')
            part = struct.unpack('<I', s0[454:458])[0] * 512
            f.seek(part)
            s0 = f.read(512)
        bps, spc, rsvd, nfats = struct.unpack('<HBHB', s0[11:17])
        fatsz = struct.unpack('<I', s0[36:40])[0]
        root = struct.unpack('<I', s0[44:48])[0]
    fat_off = part + rsvd * bps
    data_off = part + (rsvd + nfats * fatsz) * bps
    return dict(part=part, bps=bps, spc=spc, CL=bps * spc, rsvd=rsvd, nfats=nfats, fatsz=fatsz,
                rootclus=root, fat_off=fat_off, data_off=data_off)


_S = None


def scan():
    """scan.pkl written by scan.py (fat, kind per cluster, start cluster per carved file, data_off, CL, maxc)."""
    global _S
    if _S is None:
        _S = pickle.load(open(wpath('scan.pkl'), 'rb'))
        _S.setdefault('maxc', 67700)   # scan.pkl files from before maxc was stored
    return _S
