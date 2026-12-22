# Visualisation tools

Two small interactive pages, each explaining one step of the Primary Forest Finder. They use the same names as the controls in the app.

Each tool is a single HTML file with nothing to install. Download it and open it in a web browser; it also works offline. On GitHub, open the file and use **Download raw file**, because GitHub shows HTML as code rather than running it.

**Language:** use the EN / FR / ES buttons at the top of the page, or add `?lang=fr` (or `en`, `es`) to the end of the address. The page remembers the last choice.

| File | What it explains |
|---|---|
| [neighbourhood_filter_simulator.html](neighbourhood_filter_simulator.html) | How "Refine output" drops isolated primary-forest pixels |
| [resolution_zonal_stats_simulator.html](resolution_zonal_stats_simulator.html) | Why area statistics change with pixel size |

## 1. Neighbourhood filter simulator

**What it shows:** how the "Refine output" filter removes primary-forest pixels that are isolated or sit in thin strips, even if they passed the earlier steps.

**How it works:**
- The map is a 10 × 10 grid of 250 m pixels. Green pixels are forest; grey pixels are non-forest.
- Click a green pixel to make it the candidate. The simulator draws a circle around it, with the radius set by the first slider (250 m to 1.25 km).
- It counts the forest pixels inside the circle and divides by all the pixels inside the circle. That is the density.
- It compares the density with the threshold set by the second slider. At or above the threshold the pixel is kept (green); below it the pixel is dropped (orange).
- The same calculation runs for every forest pixel at once, so the counters show how many pixels are kept and excluded for each radius and threshold.

**What to take away:**
- The radius sets how far the filter looks around each pixel.
- The threshold sets how much forest a pixel needs around it.
- A pixel in the middle of a block almost always stays. One on an edge, or on its own, is dropped first.

## 2. Resolution effect on zonal statistics simulator

**What it shows:** why the primary-forest area of a zone changes with the pixel size used to calculate it. In the GEE app this is the resolution setting for area statistics, shown as "(Estimated at 300m resolution)" above the results.

**How it works:**
- The base image is a 14 × 14 grid of 30 m pixels in four classes: primary forest (PF), other forest, shrubland and no vegetation.
- The pixel size slider (30, 60, 120, 240 and 480 m) groups the fine pixels into blocks. Each block becomes one coarse pixel and takes the most common class among its sub-pixels.
- Zones A and B are two fixed ellipses. A coarse pixel counts towards a zone only if it is PF and its centre is inside the ellipse. Area in hectares = number of PF pixels × pixel size² ÷ 10,000.
- The difference column compares each result with the 30 m result.

**What to take away:**
- Zone A is a dense PF core. At larger pixel sizes the edge blocks still have a PF majority, so more area is counted than is really there (overestimate).
- Zone B is an isolated PF patch. At larger pixel sizes PF becomes a minority in each block and another class takes over, so the area goes down (underestimate).
- The road shows only at 30 m and disappears at larger pixel sizes. Thin features like roads get lost at low resolution.

## Before you present them

- The road is only drawn on the map. It isn't part of the grid data and doesn't affect the Zone A and Zone B numbers.
- At 480 m the grouping factor (16) is bigger than the map (14 pixels), so the whole image becomes a single pixel. It exaggerates the effect, but its numbers aren't meaningful.
- The data are made up and the hectare values are examples. They show the logic of the effect, not real values for any country. Whether a zone is over- or underestimated also depends on where the grid falls relative to the zone's edge.

## Where the GEE app differs

The simulators simplify. If someone asks:

- **Neighbourhood filter:** the app counts candidate primary-forest pixels (what is left after the human-influence step, before refinement), not all forest. It keeps a pixel only if the density is above the threshold, not equal to it. The defaults are a 2 km radius and a 0.5 (50%) threshold, on 30 m pixels, so the default radius is larger than the simulator's slider goes.
- **Resolution:** the app doesn't group a finished 30 m map into blocks. Earth Engine runs the whole analysis again at the coarser pixel size, from coarser versions of the input layers. The numbers won't match the simulator, but the same things happen: edges shift, and small patches and thin features drop out.
