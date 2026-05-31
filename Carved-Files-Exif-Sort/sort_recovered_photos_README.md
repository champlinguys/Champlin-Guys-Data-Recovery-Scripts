# sort_recovered_photos

A Python script that takes the raw output of a disk carver (PhotoRec, Foremost, etc.) and sorts recovered image files into a clean, human-readable folder structure organized by camera model and year.

```
sorted/
├── Canon EOS REBEL T3/
│   └── 2015/
│       ├── IMG_0001.jpg
│       └── IMG_0002.jpg
├── Nikon D90/
│   └── 2013/
│       └── IMG_0001.jpg
├── UnknownCamera/
│   └── UnknownYear/
│       └── IMG_0001.jpg
└── _thumbnails/
    ├── THUMB_0001.jpg
    └── THUMB_0002.jpg
```

## Requirements

- Python 3.7+
- [Pillow](https://python-pillow.org/)

```
pip install pillow
```

## Usage

```bash
python sort_recovered_photos.py <source> <destination> [--move]
```

| Argument | Description |
|----------|-------------|
| `source` | Directory to scan recursively (e.g. PhotoRec output folder) |
| `destination` | Root directory to write the sorted output into (created if absent) |
| `--move` | Move files instead of copying them. Default is **copy** (safer for recovery work) |

## Examples

```bash
# Copy recovered files into a sorted structure (safe default)
python sort_recovered_photos.py /path/to/carved /path/to/sorted

# Move instead of copy once you're confident in the output
python sort_recovered_photos.py /path/to/carved /path/to/sorted --move
```

## How it works

1. **Scan** — recursively walks the source directory for files with supported extensions.
2. **Classify** — each file is checked for thumbnail hints (filename, folder name, or small dimensions). Thumbnails go to `_thumbnails/`; everything else is classified by EXIF.
3. **Read EXIF** — extracts camera model and capture year. Falls back to `UnknownCamera` / `UnknownYear` if EXIF is missing or unreadable.
4. **Copy or move** — files land at `<destination>/<CameraModel>/<Year>/IMG_<NNNN>.<ext>`. Each folder has its own sequential counter, so filenames never collide.

### Thumbnail detection

A file is treated as a thumbnail if any of the following are true:
- Its filename or a parent folder contains a hint word: `thumb`, `thumbnail`, `preview`, `small`, `cache`, `icon`, `tn_`, `_tn`
- Its dimensions are 320×320 pixels or smaller
- Its total pixel count is ≤ 50,000 (roughly 224×224)

### Supported formats

`.jpg` `.jpeg` `.png` `.tif` `.tiff` `.cr2` `.cr3` `.nef` `.arw` `.orf` `.rw2` `.dng`

## Notes

- Files are **copied by default** — your carved source directory is never modified unless you pass `--move`.
- Files that can't be read by Pillow (truncated, corrupt) are still sorted by filename heuristics; EXIF just won't be available.
- Each destination folder maintains its own counter, so `Canon EOS REBEL T3/2015/` and `Nikon D90/2013/` each start at `IMG_0001`.
- Works on Linux, macOS, and Windows.

## License

MIT
