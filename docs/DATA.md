# Data and external resources

The MIT license of this repository covers the project's code. It does not relicense anything below.

| Resource | Used for | In this repository | Terms |
|---|---|---|---|
| nuPlan map `us-nv-las-vegas-strip` | Lanes, connectors, intersections, speed limits | No. You download it | nuPlan dataset terms |
| nuPlan logs (Las Vegas) | Recorded drives for the doPlan evaluation | No | nuPlan dataset terms |
| doPlan annotations | Instructions written for recorded drives | Annotation ids only | No license file in its repository |
| OpenStreetMap | Names and outlines of places | A derived table of 752 places | ODbL 1.0 |
| word-list 4.1.0 (npm) | Real words that must not be "corrected" | A derived list of 351 words | MIT |

## nuPlan

Obtain nuPlan through its [official project](https://www.nuscenes.org/nuplan) and
[devkit](https://github.com/motional/nuplan-devkit) and follow its dataset terms. Place the map at:

```text
data/nuplan/maps/us-nv-las-vegas-strip/9.15.1915/map.gpkg
```

`ECE191_DATA_ROOT` can point to another folder that contains `data/nuplan/maps/...`; it defaults to this repository
root. `ECE191_MAP_PATH` can name the map file directly. The map is not committed, and neither are logs.

The program reads the whole map for every scene. A scene only chooses where the car starts:
`sim/data/scenes/sceneNN.json` holds the origin, projection, start pose, the relative map location and the
identifiers of the files the pose was first extracted from (`sim/tools/export_scenes.py` is that extractor; the
server never reads those files).

What the repository does carry from the map: lane and connector ids (in the place table, the test fixtures and the
tests), start poses and short route geometry in a few test fixtures, and the map snapshot of the review subset
(`sim/review-data/maps/1.json`, 1.7 MB, unchanged since the first import). No map export was added.

## doPlan

[doPlan](https://github.com/Mi3-Lab/doPlan) ([paper](https://arxiv.org/html/2609.38028v1)) annotates nuPlan
recordings with instructions that labelers wrote while watching video of the drive. The evaluation uses its
`release_annotationsV1.csv` at commit `99b684bc38dabcd7e6a6fd6033920043be5746b6`.

The doPlan repository carries no license file. This repository therefore publishes only:

- annotation ids and the names of nuPlan logs, as lists that define the evaluation sets
  (`evaluation/doplan/data/`);
- the project's own outcome for each id, and aggregate numbers (`evaluation/doplan/results/`, `REPORT.md`).

It does not publish the instruction texts as a set, or the parses made from them.
`evaluation/doplan/src/restore_sets.py` joins the ids with your own checkout of doPlan. doPlan videos, GPS files
and its sharing links are not here.

What does remain from doPlan's wording, because tests feed it to the engine and check the result:

- in `sim/tests/doplan_regression.mjs` and `sim/tests/places_regression.mjs`, the recorded start pose of 15 cases,
  the short phrases a parser put into a step's fields ("at the stop sign", "the brown bus"), and five one-sentence
  requests of the kind many annotators wrote the same way ("Go to the Luxor."). Longer instructions are described in
  a label and not quoted;
- in three unit tests (`language_policy_unit.py`, `junction_language_unit.py`, `places_unit.py`), phrases of that
  kind as inputs;
- in `evaluation/doplan/REPORT.md`, a few two- to five-word phrases and three misspelt words, quoted to explain a
  failure.

Whether that is acceptable is doPlan's authors' call; the phrases can be reworded if they object.

A window of a recording is not the moment a passenger spoke, and the recorded future is not the only correct drive
for an instruction.

## OpenStreetMap

`sim/engine/places-las-vegas.json` is derived from OpenStreetMap: names, kinds and outlines of places, joined to
nuPlan lane ids by `sim/tools/build_places.py`.

> OpenStreetMap data © OpenStreetMap contributors, available under the Open Database License (ODbL) 1.0.
> <https://www.openstreetmap.org/copyright>

Retrieved 2026-11-19 from the Overpass API (`https://overpass-api.de/api/interpreter`) for the bounding box of the
map, 36.0600,-115.1850 to 36.1340,-115.1400, with the three queries in `sim/tools/osm/`. The raw extract is not
committed: run the queries and save the answers as `data/osm/las-vegas-strip-pois.json`,
`las-vegas-strip-pois-geom.json` and `las-vegas-strip-pois-relations.json` under the data root to rebuild the table.
The table combines two sources that keep their own terms: names, kinds and outlines come from OpenStreetMap (ODbL
1.0: keep the attribution, and share a changed table under the same license); lane ids, lane offsets and speed
limits come from the nuPlan map (nuPlan dataset terms). The MIT license does not apply to it.

Arrival lanes in the table follow a rule over the map's speed limits. They are not surveyed entrances.
OpenStreetMap is from 2026 and the lane map from 2021.

## Word list

`sim/engine/not-slips.txt` lists 351 real English words that are one typing slip away from a word the engine reads,
so that the spelling correction never changes them. It was built by `sim/tools/build_not_slips.py` from the npm
package [word-list](https://www.npmjs.com/package/word-list) 4.1.0 (MIT), whose words come from
<https://github.com/atebits/Words>. The full word list is not committed: to rebuild, put the package's `words.txt`
at `data/wordlists/word-list-4.1.0/words.txt` under the data root.

## Review subset

`sim/review-data/` contains six recorded examples (`v40-browser-example-*`) and the map snapshot they need. They are
interpolated checkpoints, not videos, and they predate the current version. The project's full review library and
its human ratings are not published. Scores you enter on the review page are saved locally in `logs/reviews/`.
A fuller local collection can be placed in the ignored `sim/review-data-full/` and selected with
`ECE191_REVIEW_DATA_ROOT`.

## Not in this repository

Maps and databases (`*.gpkg`, `*.db`), sensor recordings and videos, the raw OpenStreetMap extract, model weights,
doPlan texts, runtime traces and logs, human ratings, provider settings and credentials, scene caches (`*.pkl`) and
test results. `.gitignore` keeps them out.
