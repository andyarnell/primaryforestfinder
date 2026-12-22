#!/usr/bin/env python
"""Submit + monitor the tiled OSM roads raster export (roadsAllImageOSM_v2_tiles).

Why Python rather than the Code Editor: 16 tile tasks means 16 Run clicks and
no way to watch them together. ee.batch.Export(...).start() submits them
directly, and ee.data.listOperations() gives real progress/EECU/attempt
numbers -- the same fields that revealed the global export was looping
(progress going backwards, attempt #3, >4M EECU-s).

Method matches the v0/original export exactly: reduceToImage all-touched
rasterisation on the Hansen grid. Output goes INTO an ImageCollection, so
there is no second global "combine" export -- consumers call .mosaic().

Usage:
    python tools/export_osm_road_tiles.py --create        # make the collection
    python tools/export_osm_road_tiles.py --pilot         # ONE worst-case tile
    python tools/export_osm_road_tiles.py --all           # remaining tiles
    python tools/export_osm_road_tiles.py --status        # progress of all
    python tools/export_osm_road_tiles.py --pilot --coarse   # scaleFactor 3

Always run --pilot first and let it finish. It exports the densest tile
(Europe, 0-45E / 12-80N); if that one succeeds, the rest are easier.
"""
import argparse
import sys

import ee

PROJECT = "ee-andyarnellgee"
FOLDER = ("projects/ee-andyarnellgee/assets/crosscutting/infrastructure/"
          "roads_osm/")
DEST = FOLDER + "roadsAllImageOSM_v2_tiles"

ASSET_IDS = [
    "africa_0_to_10000000_of_20329501",
    "africa_10000000_to_20000000_of_20329501",
    "africa_20000000_to_20329501_of_20329501",
    "antartica_0_to_1102_of_1102",
    "asia_0_to_10000000_of_62409033",
    "asia_10000000_to_20000000_of_62409033",
    "asia_20000000_to_30000000_of_62409033",  # previously missing chunk
    "asia_30000000_to_40000000_of_62409033",
    "asia_40000000_to_50000000_of_62409033",
    "asia_50000000_to_60000000_of_62409033",
    "asia_60000000_to_62409033_of_62409033",
    "australia_oceania_0_to_4176086_of_4176086",
    "central_america_0_to_2174319_of_2174319",
    "europe_0_to_9945776_of_96258629",
    "europe_9945776_to_11974838_of_96258629",
    "europe_11974838_to_21974838_of_96258629",
    "europe_21974838_to_23598911_of_96258629",
    "europe_23598911_to_33598911_of_96258629",
    "europe_33598911_to_42897747_of_96258629",
    "europe_42897747_to_50932175_of_96258629",
    "europe_50932175_to_55425784_of_96258629",
    "europe_55425784_to_63749243_of_96258629",
    "europe_63749243_to_73035626_of_96258629",
    "europe_73035626_to_81889699_of_96258629",
    "europe_81889699_to_88610282_of_96258629",
    "europe_88610282_to_96258629_of_96258629",
    "north_america_0_to_10000000_of_55568828",
    "north_america_10000000_to_20000000_of_55568828",
    "north_america_20000000_to_30000000_of_55568828",
    "north_america_30000000_to_40000000_of_55568828",
    "north_america_40000000_to_50000000_of_55568828",
    "north_america_50000000_to_55568828_of_55568828",
    "south_america_0_to_10000000_of_13549774",
    "south_america_10000000_to_13549774_of_13549774",
]

LON_EDGES = [-180, -135, -90, -45, 0, 45, 90, 135, 180]
LAT_EDGES = [-57, 12, 80]
PILOT = "roads_x4_y1"   # 0-45E, 12-80N: densest tile (core of Europe)


def roads_in(region):
    """Per-asset filterBounds BEFORE flatten (P1.30 pattern), then the
    same proposed/planned filter the original export used."""
    parts = [ee.FeatureCollection(FOLDER + a).filterBounds(region)
             for a in ASSET_IDS]
    return (ee.FeatureCollection(parts).flatten()
            .filter(ee.Filter.neq("highway", "proposed"))
            .filter(ee.Filter.neq("highway", "planned")))


def tile_image(region, scale):
    fc = roads_in(region).map(lambda f: f.set("constant_value", 1))
    return (fc.reduceToImage(["constant_value"], ee.Reducer.first())
            .rename("constant").toInt8()
            .reproject(crs="EPSG:4326", scale=scale))


def tiles(scale_factor):
    hansen = ee.Image("UMD/hansen/global_forest_change_2023_v1_11").select(0)
    scale = hansen.projection().nominalScale().multiply(scale_factor).getInfo()
    out = []
    for xi in range(len(LON_EDGES) - 1):
        for yi in range(len(LAT_EDGES) - 1):
            region = ee.Geometry.Rectangle(
                [LON_EDGES[xi], LAT_EDGES[yi],
                 LON_EDGES[xi + 1], LAT_EDGES[yi + 1]], None, False)
            out.append((f"roads_x{xi}_y{yi}", region, scale))
    return out


def existing():
    try:
        return {a["id"].split("/")[-1]
                for a in ee.data.listAssets({"parent": DEST}).get("assets", [])}
    except Exception:
        return set()


def running():
    names = set()
    for op in ee.data.listOperations():
        md = op.get("metadata", {})
        if md.get("state") in ("RUNNING", "PENDING"):
            names.add(md.get("description", ""))
    return names


def submit(only_pilot, scale_factor):
    done, busy = existing(), running()
    started = 0
    for name, region, scale in tiles(scale_factor):
        if only_pilot and name != PILOT:
            continue
        if name in done:
            print(f"  skip {name}: asset already exists")
            continue
        if name in busy:
            print(f"  skip {name}: already running/pending")
            continue
        task = ee.batch.Export.image.toAsset(
            image=tile_image(region, scale),
            description=name,
            assetId=f"{DEST}/{name}",
            region=region,
            scale=scale,
            maxPixels=1e12,
        )
        task.start()
        started += 1
        print(f"  started {name}  (task {task.id})")
    print(f"\n{started} task(s) submitted.")
    if started:
        print("Watch with: python tools/export_osm_road_tiles.py --status")


def status():
    done = existing()
    print(f"tiles already in collection: {len(done)}/"
          f"{(len(LON_EDGES)-1)*(len(LAT_EDGES)-1)}")
    for n in sorted(done):
        print(f"   done  {n}")
    any_live = False
    for op in ee.data.listOperations():
        md = op.get("metadata", {})
        desc = md.get("description", "")
        if not desc.startswith("roads_x") and desc != "roadsAllImageOSM_v2":
            continue
        st = md.get("state")
        if st in ("RUNNING", "PENDING"):
            any_live = True
        prog = md.get("progress", 0) or 0
        eecu = md.get("batchEecuUsageSeconds", 0) or 0
        print(f"   {st:9s} {desc:22s} {prog:6.1%}  attempt "
              f"{md.get('attempt', '-')}  eecu {eecu:,.0f}")
    if not any_live:
        print("   (no live tile tasks)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--create", action="store_true",
                   help="create the destination ImageCollection")
    p.add_argument("--pilot", action="store_true",
                   help="submit only the densest tile (do this first)")
    p.add_argument("--all", action="store_true",
                   help="submit every tile not already done/running")
    p.add_argument("--status", action="store_true")
    p.add_argument("--coarse", action="store_true",
                   help="scaleFactor 3 (~83 m) instead of full res")
    a = p.parse_args()
    if not any([a.create, a.pilot, a.all, a.status]):
        p.print_help()
        return 1

    ee.Initialize(project=PROJECT)
    sf = 3 if a.coarse else 1

    if a.create:
        try:
            ee.data.createAsset({"type": "ImageCollection"}, DEST)
            print(f"created collection {DEST}")
        except Exception as exc:
            print(f"create collection: {exc}")
    if a.pilot or a.all:
        print(f"submitting ({'coarse ~83m' if a.coarse else 'full res ~27.8m'}):")
        submit(only_pilot=a.pilot and not a.all, scale_factor=sf)
    if a.status:
        status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
