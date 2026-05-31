#!/usr/bin/env python3
import os
import sqlite3
import hashlib
import argparse
from pathlib import Path
from typing import Optional, Set, Tuple

# ---------- Hashing ----------

def md5_file(path: Path, bufsize: int = 1024 * 1024) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while True:
            chunk = f.read(bufsize)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

# ---------- SQLite ----------

def init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS known_hashes (
            md5 TEXT NOT NULL,
            size INTEGER NOT NULL,
            PRIMARY KEY (md5, size)
        )
    """)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn

def insert_known(conn: sqlite3.Connection, md5: str, size: int) -> None:
    conn.execute("INSERT OR IGNORE INTO known_hashes (md5, size) VALUES (?, ?)", (md5, size))

def is_known(conn: sqlite3.Connection, md5: str, size: int) -> bool:
    cur = conn.execute("SELECT 1 FROM known_hashes WHERE md5=? AND size=? LIMIT 1", (md5, size))
    return cur.fetchone() is not None

# ---------- File walking ----------

def iter_files(root: Path):
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.is_file():
                yield p

# ---------- Renaming ----------

def safe_rename_sequential(
    src: Path,
    dst_dir: Path,
    prefix: str,
    counter: int,
) -> Tuple[Path, int]:
    ext = src.suffix.lower()
    if not ext:
        ext = ".bin"

    while True:
        new_name = f"{prefix}{counter:06d}{ext}"
        dst = dst_dir / new_name
        if not dst.exists():
            src.rename(dst)
            return dst, counter + 1
        counter += 1

# ---------- Main workflow ----------

def build_known_db(known_dir: Path, db_path: Path, commit_every: int = 2000) -> None:
    conn = init_db(db_path)
    try:
        count = 0
        for p in iter_files(known_dir):
            try:
                st = p.stat()
                size = st.st_size
                md5 = md5_file(p)
                insert_known(conn, md5, size)
                count += 1
                if count % commit_every == 0:
                    conn.commit()
                    print(f"[known] indexed {count} files...")
            except (PermissionError, FileNotFoundError, OSError) as e:
                print(f"[known] skip {p} ({e})")
        conn.commit()
        print(f"[known] done. indexed {count} files into {db_path}")
    finally:
        conn.close()

def process_carved(
    carved_dir: Path,
    db_path: Path,
    prefix: str = "IMG-",
    start_index: int = 1,
    allowed_exts: Optional[Set[str]] = None,
    delete_known: bool = True,
    rename_unknown: bool = True,
    log_path: Optional[Path] = None
) -> None:
    conn = init_db(db_path)
    counter = start_index
    deleted = renamed = skipped = 0

    def log(msg: str):
        print(msg)
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as lf:
                lf.write(msg + "\n")

    try:
        for p in iter_files(carved_dir):
            try:
                ext = p.suffix.lower()
                if allowed_exts is not None and ext not in allowed_exts:
                    skipped += 1
                    continue

                size = p.stat().st_size
                md5 = md5_file(p)

                if is_known(conn, md5, size):
                    if delete_known:
                        p.unlink()
                        deleted += 1
                        log(f"[delete] {p} (known match)")
                    else:
                        skipped += 1
                        log(f"[keep]   {p} (known match; delete disabled)")
                else:
                    if rename_unknown:
                        dst, counter = safe_rename_sequential(p, carved_dir, prefix, counter)
                        renamed += 1
                        log(f"[rename] {p.name} -> {dst.name}")
                    else:
                        skipped += 1
                        log(f"[keep]   {p} (unknown; rename disabled)")
            except (PermissionError, FileNotFoundError, OSError) as e:
                skipped += 1
                log(f"[skip]   {p} ({e})")

        log(f"[summary] deleted={deleted} renamed={renamed} skipped={skipped} next_index={counter}")
    finally:
        conn.close()

def main():
    ap = argparse.ArgumentParser(
        description="Deduplicate carved files by hashing against a known-good directory.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # First run: build DB and process carved files (DB saved inside carved dir)
  python dedupe_carved.py --known /path/to/originals --carved /path/to/carved

  # Specify a custom DB location
  python dedupe_carved.py --known /path/to/originals --carved /path/to/carved --db /path/to/hashes.sqlite

  # Rebuild the known-hash DB from scratch before processing
  python dedupe_carved.py --known /path/to/originals --carved /path/to/carved --reindex

  # Write a log, use a custom rename prefix, don't delete known matches
  python dedupe_carved.py --known /data/orig --carved /data/carved \\
      --log /data/dedupe.log --prefix PHOTO- --no-delete
        """
    )

    # Required
    ap.add_argument("--known",   required=True, metavar="DIR",  help="Directory of known-good (original) files to hash into the DB.")
    ap.add_argument("--carved",  required=True, metavar="DIR",  help="Directory of carved/recovered files to deduplicate.")

    # Optional with computed default
    ap.add_argument("--db",      metavar="FILE", default=None,  help="Path to the SQLite hash database (default: <carved>/known_hashes.sqlite).")

    # Optional
    ap.add_argument("--prefix",  default="IMG-",  help="Filename prefix for renamed unknowns (default: IMG-).")
    ap.add_argument("--start",   type=int, default=1, help="Starting counter for sequential renames (default: 1).")
    ap.add_argument("--exts",    default=".jpg,.jpeg,.png,.gif,.bmp,.tif,.tiff,.webp,.heic",
                                 help="Comma-separated extensions to process. Use '*' for all. (default: common image types)")
    ap.add_argument("--log",     metavar="FILE", default=None, help="Optional path to write a log file.")
    ap.add_argument("--no-delete",  action="store_true", help="Keep known matches instead of deleting them.")
    ap.add_argument("--no-rename",  action="store_true", help="Keep unknown files as-is instead of renaming them.")
    ap.add_argument("--reindex",    action="store_true", help="Delete and rebuild the known-hash DB before processing.")

    args = ap.parse_args()

    known_dir  = Path(args.known)
    carved_dir = Path(args.carved)
    db_path    = Path(args.db) if args.db else carved_dir / "known_hashes.sqlite"
    log_path   = Path(args.log) if args.log else None

    if not known_dir.is_dir():
        ap.error(f"--known path does not exist or is not a directory: {known_dir}")
    if not carved_dir.is_dir():
        ap.error(f"--carved path does not exist or is not a directory: {carved_dir}")

    if args.reindex and db_path.exists():
        db_path.unlink()
        print(f"[reindex] removed existing DB: {db_path}")

    build_known_db(known_dir, db_path)

    allowed_exts: Optional[Set[str]] = None
    if args.exts.strip() != "*":
        allowed_exts = {
            e.strip().lower() if e.strip().startswith(".") else "." + e.strip().lower()
            for e in args.exts.split(",") if e.strip()
        }

    process_carved(
        carved_dir=carved_dir,
        db_path=db_path,
        prefix=args.prefix,
        start_index=args.start,
        allowed_exts=allowed_exts,
        delete_known=not args.no_delete,
        rename_unknown=not args.no_rename,
        log_path=log_path,
    )

if __name__ == "__main__":
    main()
