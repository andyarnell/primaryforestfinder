"""PFF batch export for the Gabon workshop countries (1-5 Feb 2027), in Python.

Python port of tools/pff_batch_export_gabon_workshop.js (itself a copy of
pff_batch_export_asia_pacific.js v1.2.1). The JS version needs the GEE Code
Editor (it loads modules/timeseriesAnthro.js via require()); this one submits
and starts the Drive export tasks directly with the earthengine-api.

The dataset functions below are ported line-for-line from
modules/timeSeriesAnthro.js (getWSFCollection, getGhslCollection,
processingOilPalmDescals, processingPlantedForestSDPT, processingTreeCropsSDPT,
processingCroplandsGlad, roadsMosaicStatic). If that module changes, update
this file too. MODULE_VERSION and KNOWN_ISSUES ids are read from the local
copy of the module and written into the run metadata.

Per country and year it exports (300 m, EPSG:4326, Byte GeoTIFF unless noted):
  00a AOI vector (SHP), 02a tree_cover_binary, 02a glad_tree_height_raw,
  02b other_land_with_tree_cover, 02d planted_forest, 03a builtup_small,
  03a builtup_large, 03a agriculture, 03a roads, 03b protection_legal,
  03b protection_natural_dem (Int16), 03b protection_natural_slope,
  03c pre_refinement_primary_forest, 04a primary_forest, run metadata (GeoJSON).

Usage:
    python tools/pff_batch_export_gabon_workshop.py --countries GAB            # dry run: list tasks
    python tools/pff_batch_export_gabon_workshop.py --countries GAB --check    # + quick server-side sanity check
    python tools/pff_batch_export_gabon_workshop.py --countries GAB --start    # submit + start the tasks
"""

import argparse
import datetime as dt
import re
import sys
import unicodedata
from pathlib import Path

import ee

SCRIPT_VERSION = '1.3.1-py'  # 1.3.1: WDPA SITE_ID fix (protected-area layer was empty)
EE_PROJECT = 'ee-andyarnellgee'
EXPORT_SCALE = 300
EXPORT_CRS = 'EPSG:4326'
DRIVE_FOLDER = 'PFF_Africa_data'   # GEE can't nest Drive folders; files are ISO3-prefixed

BASELINE_FOREST_YEAR = 2000        # AND each year's forest with 2000 forest (no "new" forest)

COUNTRIES = {
    # iso3: (GAUL 2024 name, gaul0 code from modules/gaulLut.js)
    'GAB': ('Gabon', 127),
    'MDG': ('Madagascar', 141),
    'AGO': ('Angola', 102),
    'COD': ('Democratic Republic of the Congo', 118),
}
DEFAULT_YEARS = [2020]

# Analysis parameters (same as the AP batch run)
TREE_HEIGHT_THRESHOLD = 5
COUNTRY_BUFFER_THRESHOLD = 2000
NEIGHBORHOOD_SIZE = 170
ALL_BUFFER_DISTANCE = 1000
SLOPE_THRESHOLD = 45
YEARS_PROTECTED = 30
SELECTED_IUCN_CATEGORIES = ['Ia', 'Ib', 'II']
SMOOTH_RADIUS = 2000
SMALL_PIXEL_THRESHOLD = 0.5
ENABLE_REFINE_OUTPUT = True
ENABLE_SLOPE = True
ENABLE_PROTECTED_AREAS = True
REFINE_TO_FOREST = True
REFINE_TO_NRF = True
INCLUDE_WSF = True
INCLUDE_GHSL = True
FORWARD_FILL_YEARS = [2000, 2010, 2015, 2020]
MODULE_TARGET_YEARS = [1990, 2000, 2010, 2015, 2020]

REPO = Path(__file__).resolve().parent.parent
MODULE_PATH = REPO / 'modules' / 'timeSeriesAnthro.js'


def module_version_and_issues():
    try:
        src = MODULE_PATH.read_text(encoding='utf-8')
    except OSError:
        return 'unknown', 'unknown'
    m = re.search(r"var MODULE_VERSION = '([^']+)'", src)
    block = re.search(r'var KNOWN_ISSUES = \[(.*?)\n\];', src, re.S)
    ids = re.findall(r"id: '([^']+)'", block.group(1)) if block else []
    return (m.group(1) if m else 'unversioned'), (', '.join(ids) or 'none')


# ── Ported from modules/timeSeriesAnthro.js ─────────────────────────────

def get_ghsl_collection():
    def process_year(year):
        smod = ee.ImageCollection('JRC/GHSL/P2023A/GHS_SMOD').filter(
            ee.Filter.eq('system:index', str(year))).first()
        pop = ee.ImageCollection('JRC/GHSL/P2023A/GHS_POP').filter(
            ee.Filter.eq('system:index', str(year))).first()
        smod, pop = ee.Image(smod), ee.Image(pop)
        low = smod.gte(11).And(smod.lte(12))
        high = smod.gt(12)
        combined = low.multiply(1).add(high.multiply(2)).updateMask(pop.gt(0))
        return combined.set('year', year).rename('combined_built_up_' + str(year))
    return ee.ImageCollection([process_year(y) for y in MODULE_TARGET_YEARS])


def get_wsf_collection():
    wsf = ee.ImageCollection('projects/sat-io/open-datasets/WSF/WSF_EVO').mosaic()
    return ee.ImageCollection([
        wsf.lte(y).selfMask().set('year', y).rename('WSF_' + str(y))
        for y in MODULE_TARGET_YEARS])


def processing_croplands_glad():
    items = [
        ('users/potapovpeter/Global_cropland_2003', 1990),
        ('users/potapovpeter/Global_cropland_2003', 2000),
        ('users/potapovpeter/Global_cropland_2011', 2010),
        ('users/potapovpeter/Global_cropland_2015', 2015),
        ('users/potapovpeter/Global_cropland_2019', 2020),
    ]
    images = [
        ee.ImageCollection(asset).mosaic().set({
            'year': yr,
            'system:time_start': ee.Date.fromYMD(yr, 1, 1).millis(),
            'system:index': ee.String(str(yr)),
        })
        for asset, yr in items]
    return ee.ImageCollection.fromImages(images).filter(
        ee.Filter.inList('year', MODULE_TARGET_YEARS))


def processing_oil_palm_descals():
    yop = (ee.ImageCollection('projects/ee-globaloilpalm/assets/shared/GlobalOilPalm_YoP_2021')
           .mosaic().select(['minNBR_date']).rename(['minNBR'])
           .divide(365).add(1970).min(1989))
    images = []
    for y in MODULE_TARGET_YEARS:
        year = ee.Number(y)
        images.append(yop.lte(year).set({
            'year': year,
            'system:time_start': ee.Date.fromYMD(year, 1, 1).millis(),
            'system:index': ee.String(year.format()),
        }))
    return ee.ImageCollection.fromImages(images)


def _sdpt():
    return ee.Image('projects/sdpt-v2/assets/sdpt_v2_simpleType_v09032024_public').unmask()


def processing_tree_crops_sdpt():
    return _sdpt().eq(2)


def processing_planted_forest_sdpt():
    return _sdpt().eq(1)


def roads_mosaic_static():
    return ee.Image('projects/ee-andyarnellgee/assets/crosscutting/infrastructure/roads_osm/roadsAllImageOSM')


# ── Ported from the batch script (section 4) ────────────────────────────

def clean_country_name(name):
    name = ''.join(c for c in unicodedata.normalize('NFD', name)
                   if not unicodedata.combining(c))
    name = re.sub(r'[^a-zA-Z0-9 ]', '', name).strip()
    return re.sub(r'\s+', '_', name)


def make_distance_buffer(source, threshold):
    return (source.fastDistanceTransform(neighborhood=NEIGHBORHOOD_SIZE).sqrt()
            .multiply(ee.Image.pixelArea().sqrt()).lte(threshold).selfMask())


def make_distance_surface(source):
    return (source.fastDistanceTransform(neighborhood=NEIGHBORHOOD_SIZE).sqrt()
            .multiply(ee.Image.pixelArea().sqrt()))


def apply_distance_threshold(distance, threshold):
    return distance.lte(threshold).selfMask()


def forward_fill_binary_time_series(collection, target_years):
    ordered = collection.sort('year')

    def step(year, prev):
        year = ee.Number(year)
        prev = ee.Dictionary(prev)
        cumulative = ee.Image(prev.get('cumulative'))
        img = ee.Image(ordered.filter(ee.Filter.eq('year', year)).first()).unmask(0).gt(0)
        updated = cumulative.Or(img)
        year_image = updated.rename('forwardfill').set({
            'year': year,
            'system:time_start': ee.Date.fromYMD(year, 1, 1).millis(),
            'system:index': year.format(),
        })
        return ee.Dictionary({'cumulative': updated,
                              'list': ee.List(prev.get('list')).add(year_image)})

    initial = ee.Dictionary({'cumulative': ee.Image(0), 'list': ee.List([])})
    result = ee.List(target_years).iterate(step, initial)
    return ee.ImageCollection.fromImages(ee.Dictionary(result).get('list'))


def calculate_slope(elevation_ic, aoi_mask):
    proj = elevation_ic.first().select(0).projection()
    dem = elevation_ic.mosaic()
    if aoi_mask is not None:
        dem = dem.updateMask(aoi_mask)
    return ee.Terrain.slope(dem.setDefaultProjection(proj))


def outcome_maps(input_layer, mask_layer):
    return (input_layer.updateMask(mask_layer).selfMask(),
            input_layer.updateMask(mask_layer.Not()))


def glad_lulc_forest_raw(year):
    land = ee.Image('projects/glad/GLCLU2020/v2/LCLUC_' + str(year)).updateMask(
        ee.Image('projects/glad/OceanMask').lte(1))
    frm = list(range(25, 49)) + list(range(125, 148))
    to = list(range(3, 27)) + list(range(3, 26))
    return land.remap(frm, to)


def glad_lulc_forest_prep(year, height_threshold):
    return glad_lulc_forest_raw(year).gte(height_threshold).rename('gladLulcForestSel_' + str(year))


# ── Export plumbing ─────────────────────────────────────────────────────

class Exporter:
    def __init__(self, folder, run_tag, only=None):
        self.folder = folder
        self.run_tag = run_tag
        self.only = only  # optional list of substrings; export only matching names
        self.tasks = []

    def _wanted(self, description):
        return not self.only or any(s in description for s in self.only)

    def name(self, iso3, step, stem):
        return '_'.join([iso3.upper(), 'gee', step, stem]) + self.run_tag

    def image(self, image, description, region, int16=False):
        if not self._wanted(description):
            return
        img = image.toInt16() if int16 else image.toByte()
        self.tasks.append(ee.batch.Export.image.toDrive(
            image=img, description=description, folder=self.folder, region=region,
            scale=EXPORT_SCALE, crs=EXPORT_CRS, maxPixels=1e13,
            fileFormat='GeoTIFF', formatOptions={'cloudOptimized': True}))

    def polygons(self, collection, description, keep_props):
        if not self._wanted(description):
            return
        filtered = (collection.map(lambda f: f.set('_pff_gt', f.geometry().type()))
                    .filter(ee.Filter.inList('_pff_gt', ['Polygon', 'MultiPolygon']))
                    .select(keep_props))
        self.tasks.append(ee.batch.Export.table.toDrive(
            collection=filtered, description=description, folder=self.folder,
            fileFormat='SHP'))

    def metadata(self, bundle, description, prefix):
        if not self._wanted(description):
            return
        fc = ee.FeatureCollection([ee.Feature(None, bundle)])
        self.tasks.append(ee.batch.Export.table.toDrive(
            collection=fc, description=description, folder=self.folder,
            fileNamePrefix=prefix, fileFormat='GeoJSON'))


# ── Pipeline (section 6 of the JS script) ───────────────────────────────

def run_country(iso3, years, ex, module_version, known_issues, checks):
    country_name, gaul_code = COUNTRIES[iso3]
    country_clean = clean_country_name(country_name)
    s = '%dm' % EXPORT_SCALE

    countries = ee.FeatureCollection('projects/sat-io/open-datasets/FAO/GAUL/GAUL_2024_L0')
    gaul_raster = ee.Image('projects/ee-andyarnellgee/assets/gaul_2024_level_0_code_500m')

    country_sel = countries.filter(ee.Filter.eq('gaul0_name', country_name))
    country_geom = country_sel.geometry()
    export_region = country_geom.buffer(COUNTRY_BUFFER_THRESHOLD + 1000).bounds()

    country_clip = gaul_raster.eq(gaul_code).selfMask()
    country_buffer = make_distance_buffer(country_clip, COUNTRY_BUFFER_THRESHOLD)
    country_and_buffer_mask = country_buffer.where(country_clip, 1).selfMask()

    # 00a AOI vector (one feature)
    aoi = ee.FeatureCollection([ee.Feature(country_geom, {'gaul0_name': country_name})])
    ex.polygons(aoi, ex.name(iso3, '00a', 'aoi_' + country_clean + '_vector'), ['gaul0_name'])

    # 03b DEM + slope (once per country)
    alos = ee.ImageCollection('JAXA/ALOS/AW3D30/V3_2').select('DSM')
    slope_image = calculate_slope(alos, country_and_buffer_mask)
    ex.image(alos.mosaic().updateMask(country_and_buffer_mask).unmask(0),
             ex.name(iso3, '03b', 'protection_natural_dem_' + s), export_region, int16=True)
    ex.image(slope_image.updateMask(country_and_buffer_mask).unmask(0).toByte(),
             ex.name(iso3, '03b', 'protection_natural_slope_' + s), export_region)
    slope_keep = slope_image.gt(SLOPE_THRESHOLD)

    # 03b legal protection (WDPA, >= 30 years, IUCN Ia/Ib/II)
    wdpa_base = ee.FeatureCollection('WCMC/WDPA/current/polygons').filter(ee.Filter.And(
        ee.Filter.neq('STATUS', 'Proposed'),
        ee.Filter.neq('STATUS', 'Not Reported'),
        ee.Filter.neq('DESIG_ENG', 'UNESCO-MAB Biosphere Reserve')))
    wdpa_status_year = wdpa_base.reduceToImage(properties=['STATUS_YR'], reducer=ee.Reducer.min())
    wdpa = wdpa_status_year.lte(dt.date.today().year - YEARS_PROTECTED)
    if 0 < len(SELECTED_IUCN_CATEGORIES) < 10:
        cat_mask = ee.Image(0)
        for cat in SELECTED_IUCN_CATEGORIES:
            cat_mask = cat_mask.Or(
                wdpa_base.filter(ee.Filter.eq('IUCN_CAT', cat))
                # WDPA renamed WDPAID -> SITE_ID; WDPAID now reads as null,
                # which left this mask (and the whole layer) empty.
                .reduceToImage(properties=['SITE_ID'], reducer=ee.Reducer.first())
                .unmask(0).gt(0))
        wdpa = wdpa.updateMask(cat_mask)
    wdpa = wdpa.selfMask().updateMask(country_and_buffer_mask)
    ex.image(wdpa.unmask(0).toByte().rename('protected'),
             ex.name(iso3, '03b', 'protection_legal_' + s), export_region)

    baseline_forest = (glad_lulc_forest_prep(BASELINE_FOREST_YEAR, TREE_HEIGHT_THRESHOLD)
                       if BASELINE_FOREST_YEAR else None)

    for year in years:
        forest_map = glad_lulc_forest_prep(year, TREE_HEIGHT_THRESHOLD)
        if baseline_forest is not None and year != BASELINE_FOREST_YEAR:
            forest_map = forest_map.And(baseline_forest).selfMask().rename(
                'forest_constrained_to_%d' % BASELINE_FOREST_YEAR)

        tree_height = (glad_lulc_forest_raw(year).updateMask(country_and_buffer_mask)
                       .unmask(0).toByte().rename('tree_height_m'))
        ex.image(tree_height, ex.name(iso3, '02a', 'glad_tree_height_raw_%d_%s' % (year, s)), export_region)

        # Built-up
        built_small = ee.Image(0)
        built_large = ee.Image(0)
        if INCLUDE_WSF:
            wsf = ee.Image(get_wsf_collection().filter(ee.Filter.eq('year', year)).first())
            built_small = built_small.Or(wsf.eq(1)).updateMask(country_and_buffer_mask)
        if INCLUDE_GHSL:
            ghsl = ee.Image(get_ghsl_collection().filter(ee.Filter.eq('year', year)).first()) \
                .updateMask(country_and_buffer_mask)
            built_small = built_small.Or(ghsl.eq(1))
            built_large = ghsl.eq(2)
        ex.image(built_small.updateMask(country_and_buffer_mask).unmask(0),
                 ex.name(iso3, '03a', 'builtup_small_%d_%s' % (year, s)), export_region)
        ex.image(built_large.updateMask(country_and_buffer_mask).unmask(0),
                 ex.name(iso3, '03a', 'builtup_large_%d_%s' % (year, s)), export_region)

        # Agriculture components
        pasture = ee.ImageCollection('projects/global-pasture-watch/assets/ggc-30m/v1/grassland_c') \
            .map(lambda im: im.eq(1).set('year', ee.Number.parse(im.get('system:index'))))
        pasture_ff = forward_fill_binary_time_series(pasture, [y for y in FORWARD_FILL_YEARS if y >= 2000])
        pasture_sel = ee.Image(pasture_ff.filter(ee.Filter.eq('year', year)).first()) \
            .updateMask(country_and_buffer_mask)

        oil_palm = ee.Image(processing_oil_palm_descals().filter(ee.Filter.eq('year', year)).first()) \
            .updateMask(country_and_buffer_mask)
        planted = processing_planted_forest_sdpt().updateMask(country_and_buffer_mask)
        tree_crops = processing_tree_crops_sdpt().updateMask(country_and_buffer_mask)

        # OLWTC (02b)
        tc_for_olwtc = forest_map.updateMask(country_and_buffer_mask)
        urban_tree_cover = built_small.unmask(0).Or(built_large.unmask(0)).And(tc_for_olwtc.unmask(0))
        olwtc = oil_palm.unmask(0).Or(tree_crops.unmask(0)).Or(urban_tree_cover)
        forest_fra = forest_map.updateMask(olwtc.Not()) if REFINE_TO_FOREST else forest_map
        ex.image(olwtc.updateMask(country_and_buffer_mask).unmask(0).toByte(),
                 ex.name(iso3, '02b', 'other_land_with_tree_cover_%d_%s' % (year, s)), export_region)

        # 02a tree cover binary, 02d planted forest
        ex.image(forest_map.updateMask(country_and_buffer_mask).unmask(0),
                 ex.name(iso3, '02a', 'tree_cover_binary_%d_%s' % (year, s)), export_region)
        ex.image(planted.unmask(0).toByte(),
                 ex.name(iso3, '02d', 'planted_forest_%d_%s' % (year, s)), export_region)

        # Agriculture
        cropland = ee.Image(forward_fill_binary_time_series(processing_croplands_glad(), FORWARD_FILL_YEARS)
                            .filter(ee.Filter.eq('year', year)).first()).updateMask(country_and_buffer_mask)
        agriculture = (pasture_sel.Or(planted.unmask()).Or(tree_crops.unmask())
                       .Or(oil_palm.unmask()).Or(cropland))
        ex.image(agriculture.unmask(0),
                 ex.name(iso3, '03a', 'agriculture_%d_%s' % (year, s)), export_region)

        # Tier cascade
        forest_baseline = forest_fra.updateMask(planted.unmask().Not()) if REFINE_TO_NRF else forest_fra
        forest_baseline = forest_baseline.updateMask(country_and_buffer_mask)

        roads = roads_mosaic_static().updateMask(country_and_buffer_mask)
        ex.image(roads.unmask(0), ex.name(iso3, '03a', 'roads_%d_%s' % (year, s)), export_region)

        buffers = ee.ImageCollection([
            apply_distance_threshold(make_distance_surface(roads), ALL_BUFFER_DISTANCE),
            apply_distance_threshold(make_distance_surface(built_small), ALL_BUFFER_DISTANCE),
            apply_distance_threshold(make_distance_surface(built_large), ALL_BUFFER_DISTANCE),
            apply_distance_threshold(make_distance_surface(agriculture), ALL_BUFFER_DISTANCE),
        ]).reduce(ee.Reducer.anyNonZero())
        all_edge_effects = buffers.unmask()

        f11_y, f11_n = outcome_maps(forest_baseline, all_edge_effects)
        if ENABLE_SLOPE:
            f12_y, f12_n = outcome_maps(f11_y, slope_keep)
        else:
            f12_y, f12_n = f11_y.updateMask(ee.Image(0)), f11_y
        if ENABLE_PROTECTED_AREAS:
            f13_y, f13_n = outcome_maps(f12_n, wdpa)
        else:
            f13_y, f13_n = f12_n.updateMask(ee.Image(0)), f12_n

        combined = (forest_map
                    .where(f11_y.mask(), 1).where(f11_n.mask(), 2)
                    .where(f12_y.mask(), 3).where(f12_n.mask(), 4)
                    .where(f13_y.mask(), 5).where(f13_n.mask(), 6)
                    .where(forest_map.eq(0), 0))
        pre_ref = combined.eq(2).Or(combined.eq(3)).Or(combined.eq(5))
        ex.image(pre_ref.updateMask(country_clip).unmask(0),
                 ex.name(iso3, '03c', 'pre_refinement_primary_forest_%d_%s' % (year, s)), export_region)

        if ENABLE_REFINE_OUTPUT:
            density = pre_ref.reduceNeighborhood(
                reducer=ee.Reducer.sum(),
                kernel=ee.Kernel.circle(radius=SMOOTH_RADIUS, units='meters'),
                skipMasked=False)
            primary = density.gt(SMALL_PIXEL_THRESHOLD).updateMask(pre_ref)
        else:
            primary = pre_ref
        primary_out = primary.updateMask(country_clip).unmask(0)
        ex.image(primary_out, ex.name(iso3, '04a', 'primary_forest_%d_%s' % (year, s)), export_region)

        if checks:
            checks.append((iso3, year, primary_out, export_region))

        bundle = {
            'config__forest_source': 'GLAD LULC',
            'config__tree_height_threshold': TREE_HEIGHT_THRESHOLD,
            'config__buffer_roads_m': ALL_BUFFER_DISTANCE,
            'config__buffer_builtup_small_m': ALL_BUFFER_DISTANCE,
            'config__buffer_builtup_large_m': ALL_BUFFER_DISTANCE,
            'config__buffer_agriculture_m': ALL_BUFFER_DISTANCE,
            'config__enable_roads': True,
            'config__enable_builtup_small': True,
            'config__enable_builtup_large': True,
            'config__enable_agriculture': True,
            'config__enable_slope': ENABLE_SLOPE,
            'config__slope_threshold_deg': SLOPE_THRESHOLD,
            'config__enable_protected_areas': ENABLE_PROTECTED_AREAS,
            'config__iucn_categories': ','.join(SELECTED_IUCN_CATEGORIES),
            'config__years_protected': YEARS_PROTECTED,
            'config__refine_output': ENABLE_REFINE_OUTPUT,
            'config__smooth_radius_m': SMOOTH_RADIUS,
            'config__density_threshold': SMALL_PIXEL_THRESHOLD,
            'config__refine_to_forest': REFINE_TO_FOREST,
            'config__refine_to_nrf': REFINE_TO_NRF,
            'config__country_buffer_m': COUNTRY_BUFFER_THRESHOLD,
            'config__fast_buffer': True,
            'config__baseline_forest_year': BASELINE_FOREST_YEAR,
            'run__batch_script_version': SCRIPT_VERSION,
            'run__timeseries_anthro_version': module_version,
            'run__pff_script_version': '4.15.2',
            'run__timestamp': dt.datetime.now(dt.timezone.utc).isoformat(),
            'run__country': country_name,
            'run__iso3': iso3,
            'run__year_exported': year,
            'run__scale_m': EXPORT_SCALE,
            'run__export_destination': 'google_drive',
            'run__export_folder': ex.folder,
            'run__known_data_issues': known_issues,
        }
        prefix = '%s_gee_run_metadata_%d_%s' % (iso3, year, s)
        ex.metadata(bundle, prefix + ex.run_tag, prefix)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--countries', nargs='+', default=['GAB'], choices=sorted(COUNTRIES))
    ap.add_argument('--years', nargs='+', type=int, default=DEFAULT_YEARS)
    ap.add_argument('--folder', default=DRIVE_FOLDER)
    ap.add_argument('--check', action='store_true',
                    help='quick server-side sanity check (primary-forest share at 5 km) before anything starts')
    ap.add_argument('--start', action='store_true', help='submit and start the tasks (default: dry run)')
    ap.add_argument('--only', nargs='+',
                    help='export only tasks whose name contains one of these substrings '
                         '(e.g. protection_legal 03c 04a run_metadata)')
    args = ap.parse_args()

    ee.Initialize(project=EE_PROJECT)
    module_version, known_issues = module_version_and_issues()
    now = dt.datetime.now(dt.timezone.utc)
    run_tag = now.strftime('_%Y%m%dT%H%MZ')
    ex = Exporter(args.folder, run_tag, args.only)
    checks = [] if args.check else None
    if checks is not None:
        checks.append(None)  # non-empty sentinel so run_country appends

    print('PFF batch export v%s | timeseriesAnthro.js v%s | %d m | Drive folder: %s'
          % (SCRIPT_VERSION, module_version, EXPORT_SCALE, args.folder))
    for iso3 in args.countries:
        run_country(iso3, args.years, ex, module_version, known_issues, checks)

    if checks:
        for item in checks[1:]:
            iso3, year, primary_out, region = item
            stats = primary_out.reduceRegion(
                reducer=ee.Reducer.mean(), geometry=region, scale=5000,
                maxPixels=1e9, bestEffort=True).getInfo()
            print('check %s %d: primary-forest share of export box at 5 km = %s' % (iso3, year, stats))

    for t in ex.tasks:
        desc = t.config.get('description', '?')
        if args.start:
            t.start()
            print('started  %s  %s' % (t.id, desc))
        else:
            print('dry-run  %s' % desc)
    print('%d tasks %s.' % (len(ex.tasks), 'started' if args.start else 'listed (add --start to submit)'))


if __name__ == '__main__':
    sys.exit(main())
