"""Update the band name *inside* downloaded PFF `02a_tree_cover_binary` GeoTIFFs.

The PFF tree-cover export names its single band after the source + threshold it
was made with, e.g. a default run (GLAD LULC, 5 m height) writes the band
`tree_cover_glad_h5m`. Files exported before that scheme, or renamed by hand from
`02a_forest_raw`, may carry a stale/generic band name. New exports already get
the right band, so this is OPTIONAL cosmetic cleanup — the band name is just
self-documentation; nothing (GEE app / QGIS plugin auto-matching) keys off it.

Unlike `rename_pff_treecover_binary.py` (stdlib, file names only), editing a band
name changes raster content, so this needs **rasterio** or **GDAL**:

    pip install rasterio          # simplest
    # ...or run with the Python that ships with QGIS/OSGeo4W (has osgeo.gdal)

By default it assumes a DEFAULT run (GLAD LULC, 5 m) -> `tree_cover_glad_h5m`.
For other configs, set --source / --height / --canopy (mirrors the app):
    GLAD      -> tree_cover_glad_h<H>m
    Hansen    -> tree_cover_hansen_c<C>pct
    Agreement -> tree_cover_agreement_h<H>m_c<C>pct
    Combined  -> tree_cover_combined_h<H>m_c<C>pct
Or pass an exact name with --band to skip the source/threshold logic entirely.

Usage:
  # Dry run (default) -- shows old band -> new band, changes nothing:
  python update_pff_band_names.py "C:/path/to/PFF_tifs"

  # Apply, default GLAD 5 m:
  python update_pff_band_names.py "C:/path/to/PFF_tifs" --apply

  # Non-default config (e.g. Hansen, 10% canopy):
  python update_pff_band_names.py "<folder>" --source hansen --canopy 10 --apply

  # Force a literal band name:
  python update_pff_band_names.py "<folder>" --band tree_cover_glad_h5m --apply
"""
from __future__ import annotations

import argparse
import os
import sys

DEFAULT_PATTERN = "02a_tree_cover_binary"

# source key -> (code, uses_height, uses_canopy). Mirrors the app's tcBand logic.
SOURCES = {
    "glad": ("glad", True, False),
    "hansen": ("hansen", False, True),
    "agreement": ("agreement", True, True),
    "combined": ("combined", True, True),
}
_SOURCE_ALIASES = {
    "lulc": "glad", "glad lulc": "glad",
    "gfc": "hansen", "hansen gfc": "hansen",
    "agree": "agreement", "agreement (hansen & glad)": "agreement",
    "union": "combined", "combined extent": "combined",
    "combined extent (hansen | glad)": "combined",
}
_SKIP_DIRS = {"__pycache__", ".tmp.driveupload", ".tmp.drivedownload"}


def make_band_name(source, height, canopy):
    key = _SOURCE_ALIASES.get(source.strip().lower(), source.strip().lower())
    if key not in SOURCES:
        sys.exit("ERROR: unknown --source %r (use glad / hansen / agreement / combined)" % source)
    code, uses_h, uses_c = SOURCES[key]
    name = "tree_cover_" + code
    if uses_h:
        name += "_h%gm" % height
    if uses_c:
        name += "_c%gpct" % canopy
    return name


def get_backend():
    """Return ('rasterio'|'gdal', module) or (None, None)."""
    try:
        import rasterio
        return "rasterio", rasterio
    except ImportError:
        pass
    try:
        from osgeo import gdal
        return "gdal", gdal
    except ImportError:
        return None, None


def read_band1(path, backend, mod):
    if backend == "rasterio":
        with mod.open(path) as ds:
            d = ds.descriptions
            return d[0] if d else None
    ds = mod.Open(path)
    name = ds.GetRasterBand(1).GetDescription()
    ds = None
    return name or None


def set_band1(path, new_name, backend, mod):
    if backend == "rasterio":
        with mod.open(path, "r+") as ds:
            ds.set_band_description(1, new_name)
    else:
        ds = mod.Open(path, mod.GA_Update)
        ds.GetRasterBand(1).SetDescription(new_name)
        ds.FlushCache()
        ds = None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", help="Folder to walk recursively.")
    ap.add_argument("--apply", action="store_true",
                    help="Actually write the band name. Default is a dry run.")
    ap.add_argument("--source", default="glad",
                    help="glad (default) / hansen / agreement / combined.")
    ap.add_argument("--height", type=float, default=5, help="Tree-height threshold m (default 5).")
    ap.add_argument("--canopy", type=float, default=10, help="Canopy %% threshold (default 10).")
    ap.add_argument("--band", help="Exact band name; overrides --source/--height/--canopy.")
    ap.add_argument("--pattern", default=DEFAULT_PATTERN,
                    help="Only touch .tif files whose name contains this (default %s)." % DEFAULT_PATTERN)
    args = ap.parse_args()

    if not os.path.isdir(args.root):
        sys.exit("ERROR: not a directory: %s" % args.root)

    backend, mod = get_backend()
    if backend is None:
        sys.exit("ERROR: needs rasterio or GDAL. Install with:  pip install rasterio\n"
                 "       (or run with the Python that ships with QGIS / OSGeo4W).")

    new_name = args.band or make_band_name(args.source, args.height, args.canopy)
    print("Walking: %s" % args.root)
    print("Backend: %s | target band name: %s" % (backend, new_name))
    print("Mode:    %s\n" % ("APPLY (writes band names)" if args.apply else "DRY RUN (no changes)"))

    changed = already = failed = 0
    for dirpath, dirnames, filenames in os.walk(args.root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in _SKIP_DIRS]
        for fn in filenames:
            if args.pattern not in fn or not fn.lower().endswith(".tif"):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, args.root)
            try:
                cur = read_band1(path, backend, mod)
            except Exception as e:  # noqa: BLE001
                print("  [ERROR ] %s  (%s)" % (rel, str(e).splitlines()[0][:70]))
                failed += 1
                continue
            if cur == new_name:
                already += 1
                continue
            print("  %s\n    band: %s -> %s" % (rel, cur, new_name))
            if args.apply:
                try:
                    set_band1(path, new_name, backend, mod)
                    changed += 1
                except Exception as e:  # noqa: BLE001
                    print("    [FAIL] %s" % str(e).splitlines()[0][:70])
                    failed += 1

    verb = "changed" if args.apply else "would change"
    print("\n%d %s, %d already correct, %d failed." % (changed, verb, already, failed))
    if not args.apply and changed:
        print("Dry run — re-run with --apply to write the band name(s).")
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
