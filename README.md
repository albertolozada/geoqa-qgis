# geoqa-qgis

[![tests](https://github.com/albertolozada/geoqa-qgis/actions/workflows/tests.yml/badge.svg)](https://github.com/albertolozada/geoqa-qgis/actions/workflows/tests.yml)
[![License: GPL v2+](https://img.shields.io/badge/License-GPL%20v2%2B-blue.svg)](LICENSE)
![QGIS 3.44 and 4.x](https://img.shields.io/badge/QGIS-3.44%20%7C%204.x-589632.svg)

**A QGIS plugin that checks a map delivery the way an auditor reads it: what was delivered, whether the declared areas match the map, and how much of each land cover class changed inside each stratum.**

![GeoQA run on the synthetic sample](docs/demo.gif)

## Question

When a forestry or carbon project hands over its layers, three questions come before any analysis. What is in the delivery, and is every layer in a usable CRS and on the same grid? Do the strata cover the project boundary without gaps, overlaps or pieces outside it, and do their areas match the ones declared in the documents? Between two land cover maps, how many hectares moved from each class to each other class, stratum by stratum?

GeoQA answers the three inside QGIS, with outputs that can be opened, filtered and kept as evidence.

## How it works

```mermaid
flowchart LR
    D[(Delivery folder<br/>shp, gpkg, geojson,<br/>kml, gdb, tif, vrt, img)] --> I[Inventariar entrega<br/>CRS, extent, grid]
    B[Boundary + strata<br/>declared areas CSV] --> V[Conciliar superficies<br/>planar, metric CRS]
    R[Categorical rasters<br/>+ zones] --> S[Superficies ráster por zona<br/>pixel centres]
    M[Two cover maps<br/>same grid] --> P[Transition panel<br/>matrix per zone]
    I --> O1[inventario.csv]
    V --> O2[conciliacion.xlsx<br/>incidencias.gpkg]
    S --> O3[superficies.csv]
    P --> O4[matriz.csv<br/>transiciones.tif]
    O2 & O3 & O4 --> J[ejecucion.json<br/>inputs, CRS, versions]
```

The inputs are never modified. Each run writes to a new subfolder with a manifest (`ejecucion.json`) that records the inputs, the CRS, the method and the QGIS and GDAL versions, so a result can be traced back to how it was produced.

## What it does

The plugin adds a **GeoQA** group to the Processing Toolbox and a **GeoQA** panel (Plugins > GeoQA > Abrir panel GeoQA). The interface, column names and messages are in Spanish, as I use it at work; the tables below translate them.

| Tool | What it checks | Output |
|---|---|---|
| Inventariar entrega cartográfica | Walks a delivery folder and lists every vector layer and raster: CRS, extent, feature count, geometry type, size, pixel type, NoData and transform. Compares every raster grid with the first georeferenced raster. | `inventario.csv` |
| Conciliar superficies | Areas by group (stratum or year) inside a project boundary, in a projected CRS in metres: sum of features, dissolved area, inside and outside the boundary, declared area and difference. Maps the gaps, overlaps and areas outside the boundary. | `conciliacion.xlsx`, `incidencias.gpkg` |
| Conciliar superficies ráster por zona | Hectares of each class of one or more categorical rasters inside each zone, on the original grid (pixel centre rule), with the NoData share and the vector vs. rasterised area of each zone. | `superficies.csv` |
| Transition panel | Crosses two cover maps on the same grid and shows the matrix of hectares from each class to each class for the selected zone. Clicking a cell highlights that transition on the map. | `matriz.csv`, `transiciones.tif` |

Main columns and status values:

| Spanish | Meaning |
|---|---|
| `grupo`, `estrato` | group, stratum |
| `suma_entidades_ha` / `area_unica_ha` | sum of feature areas / dissolved area (overlaps counted once) |
| `dentro_ha` / `fuera_ha` | dissolved area inside / outside the boundary |
| `declarada_ha` / `diferencia_ha` | declared area from the CSV / inside minus declared |
| `COINCIDE` / `REVISAR` | difference within / beyond the tolerance (0.005 ha by default) |
| `SIN_GEOMETRIA` / `SIN_REFERENCIA` | declared but not mapped / mapped but not declared |
| `hueco`, `solape`, `fuera` | gap, overlap, outside the boundary |
| `cuadricula_identica` (`SI`/`NO`) | same CRS, size and transform as the reference raster |
| `SIN_CRS`, `SIN_DATOS` | layer without CRS, pixels without data |
| `origen` / `destino` | class in the first map / in the second map |

## Results on a synthetic sample

`scripts/make_sample_data.py` builds a 200 ha project in UTM zone 18N (EPSG:32618) with three strata, a declared-areas CSV, two land cover maps on a 10 m grid and a delivery folder. Every problem in it is planted with an exact area, and the tests check that GeoQA reports each one.

**How well it works.**

| Planted problem | Planted | Reported by GeoQA |
|---|---|---|
| Strip of the boundary with no stratum | 10 ha | `hueco` 10.00 ha |
| Stratum C drawn over A and B | 10 ha | `solape` 10.00 ha |
| Part of stratum B outside the boundary | 3 ha | `fuera` 3.00 ha; B inside 90.00 ha |
| B declared as 92.5 ha | -2.5 ha | `diferencia_ha` -2.50, `REVISAR` |
| Stratum D declared but not drawn | 5 ha | `SIN_GEOMETRIA` |
| Raster resampled to 20 m in the delivery | 1 file | `cuadricula_identica` = `NO` |
| Shapefile delivered without `.prj` | 1 file | `SIN_CRS` |
| Forest to pasture inside stratum A | 9 ha | matrix cell 1 to 3: 9.00 ha |
| Clouds (code 9) passed as extra NoData | 1 ha | `SIN_DATOS` 1.00 ha |
| Geographic CRS given for the area calculation | 1 run | run refused before measuring |

Ten tests, including two of the panel, pass on QGIS 3.44.14 (Qt 5) and QGIS 4.2.3 (Qt 6), both from conda-forge on Linux, and run on every push. The sample is made of rectangles aligned with the 10 m grid, so it checks the bookkeeping and the area arithmetic but not how pixels cut by a polygon edge are assigned; that case follows the pixel centre rule described below.

## Limitations

- **Areas are planar** in the CRS you choose (vector tool) or in the raster's own CRS (raster tools). Choose an equal-area or local projected CRS for large areas; the plugin refuses geographic CRS but does not judge whether a projected CRS is appropriate.
- **Invalid or empty geometries stop the run** and the message names the feature ID. GeoQA reports them and does not repair them, because an automatic fix can change the area being audited.
- **Raster tools count pixel centres**: a pixel belongs to a zone when its centre falls inside. Edge pixels are therefore all in or all out, and the vector and rasterised areas of each zone are reported side by side so the difference is visible.
- **Raster zones are measured independently**, so if two zones overlap, their shared pixels are counted in both.
- **Size limits**: 100 million pixels per raster in the area tool and 25 million in the transition panel. Clip larger maps to the area of interest first.
- **Class codes are shown as stored**. The plugin does not know what each code means; confirm the legend before excluding or interpreting codes.
- Tested on Linux builds of QGIS. The Windows installer of QGIS uses the same Python API, but I have not run the test suite on it.

## Install and run

1. Download or clone this repository and build the ZIP: `python scripts/build_zip.py` (writes `dist/geoqa-0.4.1.zip`).
2. In QGIS: Plugins > Manage and Install Plugins > Install from ZIP, select the file and check that GeoQA is enabled.
3. Open the tools in Processing > Toolbox > GeoQA, or the panel in Plugins > GeoQA > Abrir panel GeoQA.
4. To try it, open the layers in `sample/` (boundary `limite.gpkg`, strata `estratos.gpkg` with the field `estrato`, declared areas `declaradas.csv`, maps `cobertura_2020.tif` and `cobertura_2025.tif`).

Run the tests with a Python that has QGIS (for example a conda environment with `qgis` and `pytest`):

```bash
python scripts/make_sample_data.py
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
QT_QPA_PLATFORM=offscreen python scripts/make_demo.py   # rebuilds docs/demo.gif
```

## Repository structure

```
├── geoqa/                 the plugin (this folder is what QGIS installs)
│   ├── inventario.py          delivery inventory
│   ├── superficies.py         vector area reconciliation
│   ├── superficies_raster.py  raster areas by zone
│   ├── transiciones.py        transition matrix
│   ├── panel.py               transition panel
│   └── metadata.txt
├── sample/                synthetic data with planted problems
├── scripts/               sample data, demo GIF and ZIP builder
├── tests/                 pytest suite run inside QGIS
└── docs/                  demo GIF and preview image
```

## Resumen en español

GeoQA es un complemento de QGIS para revisar una entrega cartográfica como lo haría un auditor. Inventaría la carpeta entregada (CRS, extensión, cuadrícula de cada ráster y capas sin CRS), concilia las superficies de cada estrato dentro del límite del proyecto frente a las declaradas, con mapa de huecos, solapes y áreas fuera del límite, calcula las hectáreas de cada clase ráster por zona y muestra en un panel la matriz de transiciones entre dos mapas de cobertura, con la transición seleccionada resaltada en el mapa. No modifica los insumos y cada ejecución deja un manifiesto con los datos de entrada, el CRS y las versiones usadas. La interfaz está en español. Las pruebas con datos sintéticos recuperan con el área exacta todos los problemas plantados en QGIS 3.44 y 4.2.

## Author

**Alberto Lozada Silva**, forestry engineer and carbon project auditor.
Portfolio: [albertolozada.github.io](https://albertolozada.github.io) · [LinkedIn](https://www.linkedin.com/in/alberto-lozada-silva/)

## Changelog

- **0.4.1**: first public version. Fully scoped enums so the plugin runs on QGIS 4 (Qt 6) as well as 3.44, error messages from the panel shown in a dialog instead of a Python traceback, status text in the panel no longer cut off, one version number for all manifests, synthetic sample, tests and CI.

## Licence

[GNU General Public License v2.0 or later](LICENSE), the same licence as QGIS.
