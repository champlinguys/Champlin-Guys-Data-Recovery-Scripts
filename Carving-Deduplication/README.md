# dedupe_carved

A Python script for deduplicating files recovered through disk carving (e.g. with PhotoRec, Foremost, or similar tools) against a directory of known-good originals.

It hashes every file in your known directory into a local SQLite database, then walks your carved directory and either deletes files that match a known hash or renames unknowns to a clean sequential format for easier review.

## Requirements

- Python 3.7+
- No third-party dependencies — stdlib only

## Usage

```
python dedupe_carved.py --known <DIR> --carved <DIR> [options]
```

### Required arguments

| Argument | Description |
|----------|-------------|
| `--known DIR` | Directory of known-good original files to index |
| `--carved DIR` | Directory of carved/recovered files to deduplicate |

### Optional arguments

| Argument | Default | Description |
|----------|---------|-------------|
| `--db FILE` | `<carved>/known_hashes.sqlite` | Path to the SQLite hash database (created if absent) |
| `--prefix PREFIX` | `IMG-` | Filename prefix for renamed unknown files |
| `--start N` | `1` | Starting counter for sequential renames |
| `--exts LIST` | common image types | Comma-separated extensions to process. Use `*` for all files |
| `--log FILE` | _(none)_ | Optional path to write a log file |
| `--no-delete` | — | Keep known matches instead of deleting them |
| `--no-rename` | — | Keep unknown files as-is instead of renaming them |
| `--reindex` | — | Delete and rebuild the known-hash DB from scratch |

### Default extensions

`.jpg .jpeg .png .gif .bmp .tif .tiff .webp .heic`

## How it works

1. **Index** — walks `--known` and records each file's MD5 hash + size into a SQLite DB. The DB persists between runs, so re-indexing is only needed if your known directory changes (use `--reindex`).
2. **Deduplicate** — walks `--carved` and for each file:
   - If its hash+size matches a known file → **delete** it (or skip with `--no-delete`)
   - If it's not in the known DB → **rename** it to `<prefix><counter><ext>` (or skip with `--no-rename`)
3. **Summarize** — prints a final count of deleted, renamed, and skipped files.

## Examples

```bash
# Basic run — index known files and deduplicate carved output
python dedupe_carved.py --known /path/to/originals --carved /path/to/carved

# Rebuild the hash DB from scratch (e.g. known directory has changed)
python dedupe_carved.py --known /path/to/originals --carved /path/to/carved --reindex

# Write a log, custom prefix, don't delete known matches
python dedupe_carved.py --known /data/orig --carved /data/carved \
    --log /data/dedupe.log --prefix PHOTO- --no-delete

# Process all file types, not just images
python dedupe_carved.py --known /data/orig --carved /data/carved --exts '*'

# Store the hash DB somewhere specific
python dedupe_carved.py --known /data/orig --carved /data/carved --db /data/hashes.sqlite
```

## Notes

- The hash DB is cumulative — running the script multiple times without `--reindex` will add to it, not replace it.
- Files that can't be read (permission errors, etc.) are skipped and counted in the summary.
- Add `known_hashes.sqlite` to your `.gitignore` to avoid committing the DB.

## License

MIT
