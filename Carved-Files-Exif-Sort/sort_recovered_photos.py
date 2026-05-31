#!/usr/bin/env python3
"""
Sort recovered images into folders organized by camera model and year:

    <destination>/CameraModel/Year/IMG_0001.jpg

Likely thumbnails are separated automatically:

    <destination>/_thumbnails/THUMB_0001.jpg

Features:
    - Recursive scan of source directory
    - Reads EXIF metadata when available
    - Separates likely thumbnails by filename hint or small dimensions
    - Sorts by camera model and year (falls back gracefully if EXIF is missing)
    - Copies files by default (safe); use --move to move instead
    - Handles duplicate filenames safely with sequential counters

Requirements:
    pip install pillow

Usage:
    python sort_recovered_photos.py /path/to/carved /path/to/sorted

    # Move files instead of copying
    python sort_recovered_photos.py /path/to/carved /path/to/sorted --move

Output examples:
    Nikon D90/2013/IMG_0001.jpg
    Canon EOS REBEL T3/2015/IMG_0007.jpg
    UnknownCamera/UnknownYear/IMG_0042.jpg
    _thumbnails/THUMB_0001.jpg
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ExifTags

# Extensions to process. Add or remove as needed.
SUPPORTED_EXTS = {
    ".jpg", ".jpeg", ".png", ".tif", ".tiff",
    ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".dng"
}

# Substrings in a filename or path that suggest a thumbnail.
THUMB_HINTS = {
    "thumb",
    "thumbnail",
    "preview",
    "small",
    "cache",
    "icon",
    "tn_",
    "_tn",
}

# Build a name -> tag ID lookup from Pillow's EXIF tag map.
EXIF_NAME_TO_ID = {name: tag_id for tag_id, name in ExifTags.TAGS.items()}


def sanitize_name(name: str) -> str:
    """Strip characters that are illegal in folder names on any OS."""
    name = name.strip()
    if not name:
        return "UnknownCamera"

    # Remove characters disallowed on Windows/Linux/macOS
    name = re.sub(r'[<>:"/\\|?*]', "", name)
    # Collapse internal whitespace
    name = re.sub(r"\s+", " ", name).strip()

    return name if name else "UnknownCamera"


def get_exif_data(img_path: Path) -> Tuple[str, str]:
    """
    Read EXIF metadata and return (camera_model, year).
    Falls back to ("UnknownCamera", "UnknownYear") if EXIF is absent or unreadable.
    Tries DateTimeOriginal first, then DateTimeDigitized, then DateTime.
    """
    camera_model = "UnknownCamera"
    year = "UnknownYear"

    try:
        with Image.open(img_path) as img:
            exif = img.getexif()
            if not exif:
                return camera_model, year

            model = exif.get(EXIF_NAME_TO_ID.get("Model"))
            if model:
                camera_model = sanitize_name(str(model))

            # Prefer the original capture time; fall back through digitized and modified
            date_original  = exif.get(EXIF_NAME_TO_ID.get("DateTimeOriginal"))
            date_digitized = exif.get(EXIF_NAME_TO_ID.get("DateTimeDigitized"))
            date_modified  = exif.get(EXIF_NAME_TO_ID.get("DateTime"))

            date_value = date_original or date_digitized or date_modified
            if date_value:
                # EXIF dates are formatted as "YYYY:MM:DD HH:MM:SS"
                match = re.match(r"^(\d{4})[:\-]", str(date_value))
                if match:
                    year = match.group(1)

    except Exception:
        # Pillow can't open the file or EXIF is malformed — fall back silently
        pass

    return camera_model, year


def get_image_dimensions(img_path: Path) -> Tuple[Optional[int], Optional[int]]:
    """Return (width, height) if Pillow can read the file, else (None, None)."""
    try:
        with Image.open(img_path) as img:
            return img.size
    except Exception:
        return None, None


def is_likely_thumbnail(img_path: Path) -> bool:
    """
    Heuristic thumbnail detection. A file is treated as a thumbnail if:
      - Its filename or any parent folder name contains a known thumbnail hint, OR
      - Its dimensions are 320x320 or smaller, OR
      - Its total pixel count is <= 50,000 (roughly 224x224)
    """
    lower_name = img_path.name.lower()
    lower_path = str(img_path).lower()

    if any(hint in lower_name for hint in THUMB_HINTS):
        return True
    if any(hint in lower_path for hint in THUMB_HINTS):
        return True

    width, height = get_image_dimensions(img_path)
    if width is not None and height is not None:
        if width <= 320 and height <= 320:
            return True
        if (width * height) <= 50_000:
            return True

    return False


def next_available_name(dest_dir: Path, prefix: str, ext: str, counters: dict[str, int]) -> Path:
    """
    Return the next non-colliding filename in dest_dir using a per-folder counter.
    Files are named:  <PREFIX>_<NNNN><ext>  e.g. IMG_0001.jpg, THUMB_0042.png
    The counter is stored by directory path so each folder has its own sequence.
    """
    key = str(dest_dir)
    if key not in counters:
        counters[key] = 1

    while True:
        filename = f"{prefix}_{counters[key]:04d}{ext.lower()}"
        candidate = dest_dir / filename
        counters[key] += 1
        if not candidate.exists():
            return candidate


def process_file(
    src_file: Path,
    dst_root: Path,
    move_files: bool,
    counters: dict[str, int]
) -> Optional[Path]:
    """
    Classify and copy/move one file to its destination.
    Returns the destination path, or None if the file was skipped (unsupported extension).
    """
    ext = src_file.suffix.lower()
    if ext not in SUPPORTED_EXTS:
        return None

    if is_likely_thumbnail(src_file):
        dest_dir = dst_root / "_thumbnails"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = next_available_name(dest_dir, "THUMB", ext, counters)
    else:
        camera_model, year = get_exif_data(src_file)
        dest_dir = dst_root / camera_model / year
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = next_available_name(dest_dir, "IMG", ext, counters)

    if move_files:
        shutil.move(str(src_file), str(dest_file))
    else:
        shutil.copy2(src_file, dest_file)

    return dest_file


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sort recovered photos by camera model and year.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # Copy recovered files into a sorted structure (safe default)
  python sort_recovered_photos.py /path/to/carved /path/to/sorted

  # Move instead of copy
  python sort_recovered_photos.py /path/to/carved /path/to/sorted --move
        """
    )
    parser.add_argument(
        "source",
        type=Path,
        help="Source directory to scan recursively (e.g. PhotoRec output folder)"
    )
    parser.add_argument(
        "destination",
        type=Path,
        help="Destination root directory (will be created if it does not exist)"
    )
    parser.add_argument(
        "--move",
        action="store_true",
        help="Move files instead of copying them (default: copy)"
    )
    args = parser.parse_args()

    source      = args.source.resolve()
    destination = args.destination.resolve()

    if not source.exists() or not source.is_dir():
        raise SystemExit(f"[error] Source does not exist or is not a directory: {source}")

    destination.mkdir(parents=True, exist_ok=True)

    counters: dict[str, int] = {}
    processed = skipped = errors = 0

    for path in source.rglob("*"):
        if not path.is_file():
            continue
        try:
            result = process_file(path, destination, args.move, counters)
            if result is None:
                skipped += 1
            else:
                processed += 1
                print(f"[ok]   {path.name} -> {result.relative_to(destination)}")
        except Exception as exc:
            errors += 1
            print(f"[err]  {path.name}: {exc}")

    print(f"\nDone. processed={processed} skipped={skipped} errors={errors}")


if __name__ == "__main__":
    main()
