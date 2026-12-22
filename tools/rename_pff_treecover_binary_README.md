# Renaming old PFF tree-cover TIFs

A small one-off cleanup for already-downloaded PFF GeoTIFFs, run by
[`rename_pff_treecover_binary.py`](rename_pff_treecover_binary.py). It only
touches **local files** — it does not connect to Earth Engine or change anything
online.

## What it renames

Two `02a` export names changed (GEE app v4.16.0-beta.14 / QGIS plugin 0.16.0-beta.17):

| Old name (token) | New name (token) | What the layer is |
|---|---|---|
| `02a_forest_raw` | `02a_tree_cover_binary` | thresholded tree-cover input — a 1/0 mask |
| `02a_glad_tree_height_m` | `02a_glad_tree_height_raw` | continuous GLAD tree height, in metres |

The script does a plain substring swap of those tokens in each file name, so the
rest of the name (country, year, `30m` scale suffix, etc.) is untouched.

## Why the rename

`02a_forest_raw` clashed with the genuine Hansen/GLAD `*_raw` **source** exports,
so it read like raw source data when it's actually a *thresholded mask*. The
names now follow one simple convention:

- **`raw`** = continuous source data (e.g. GLAD tree height in metres)
- **`binary`** = a thresholded 1/0 mask (e.g. tree cover above the chosen threshold)

It's **optional housekeeping.** The GEE app and the QGIS plugin still auto-match
the old `02a_forest_raw` files, so nothing breaks if you skip it — the rename
just makes already-downloaded folders line up with the new naming.

## How to run it

You only need **Python 3** installed — no install, no virtual environment, no
login.

1. Save `rename_pff_treecover_binary.py` somewhere (e.g. your Desktop).
2. **Dry run** first — lists what *would* change, changes nothing:
   ```
   python rename_pff_treecover_binary.py "C:\path\to\your\PFF_tifs"
   ```
3. Review the list, then **apply** it for real:
   ```
   python rename_pff_treecover_binary.py "C:\path\to\your\PFF_tifs" --apply
   ```

Tips: quote the folder path if it contains spaces; if `python` isn't recognised,
try `py` instead. Add `--manifest changes.csv` to also save a record of every
rename.

## Why it's safe to hand to anyone

- **Dry run is the default** — nothing changes until you add `--apply`.
- Walks sub-folders, and renames the `.tif` **and** its sidecars
  (`.tif.aux.xml`, `.tfw`, `.tif.ovr`, …) together, so they stay paired.
- **Never overwrites** — if a file with the new name already exists, it's skipped.
- **Idempotent** — safe to re-run; already-renamed files are left alone.
- On a Google Drive for Desktop mount, a rename is metadata-only (no re-upload).
