"""Build the synthetic sample used by the tests and the demo.

Everything is made up: a 200 ha rectangle in UTM zone 18N (EPSG:32618)
with three strata, two land cover maps and a small map delivery folder.
The problems below are planted on purpose so the tests can check that
GeoQA finds each one with the exact area.

Run from the repository root:
    python scripts/make_sample_data.py

Datos sinteticos con problemas plantados para las pruebas y la demo.
"""

from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sample"
X0, Y0 = 500_000.0, 400_000.0  # lower-left corner of the boundary (m)
PIXEL = 10.0  # m, so one pixel is 0.01 ha

# Planted problems, in hectares. Each one is a rectangle with exact area.
PLANTED = {
    "gap_ha": 10.0,       # strip x 1900-2000 m with no stratum
    "overlap_ha": 10.0,   # stratum C over A (5 ha) and over B (5 ha)
    "outside_ha": 3.0,    # part of stratum B drawn outside the boundary
    "declared_B_ha": 92.5,  # declared area of B; mapped inside is 90 ha
    "loss_A_ha": 9.0,     # forest (1) to pasture (3) inside stratum A
    "cloud_ha": 1.0,      # class 9 in the 2025 map, to pass as extra NoData
}


def rect(x1, y1, x2, y2):
    """Polygon from metre offsets relative to the boundary corner."""
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)):
        ring.AddPoint_2D(X0 + x, Y0 + y)
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(ring)
    return poly


def write_layer(path, name, features, srs, field=None):
    driver = ogr.GetDriverByName("GPKG" if path.suffix == ".gpkg" else "ESRI Shapefile")
    if path.exists():
        driver.DeleteDataSource(str(path))
    ds = driver.CreateDataSource(str(path))
    layer = ds.CreateLayer(name, srs=srs, geom_type=ogr.wkbPolygon)
    if field:
        layer.CreateField(ogr.FieldDefn(field, ogr.OFTString))
    for value, geom in features:
        feat = ogr.Feature(layer.GetLayerDefn())
        if field:
            feat.SetField(field, value)
        feat.SetGeometry(geom)
        layer.CreateFeature(feat)
    ds = None


def write_raster(path, array, srs, pixel=PIXEL, nodata=255):
    rows, cols = array.shape
    ds = gdal.GetDriverByName("GTiff").Create(
        str(path), cols, rows, 1, gdal.GDT_Byte, ["COMPRESS=DEFLATE"])
    ds.SetGeoTransform((X0, pixel, 0, Y0 + rows * pixel, 0, -pixel))
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(array)
    ds = None


def main():
    OUT.mkdir(exist_ok=True)
    delivery = OUT / "entrega"
    delivery.mkdir(exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32618)

    # Boundary: 2000 m x 1000 m = 200 ha.
    write_layer(OUT / "limite.gpkg", "limite", [(None, rect(0, 0, 2000, 1000))], srs)

    # Strata. A: 100 ha. B: 90 ha inside plus 3 ha outside. C: 10 ha over A and B.
    strata = [
        ("A", rect(0, 0, 1000, 1000)),
        ("B", rect(1000, 0, 1900, 1000)),
        ("B", rect(2000, 0, 2100, 300)),
        ("C", rect(900, 0, 1100, 500)),
    ]
    write_layer(OUT / "estratos.gpkg", "estratos", strata, srs, field="estrato")

    # Declared areas, as a project document would report them. D has no polygon.
    (OUT / "declaradas.csv").write_text(
        "grupo,hectareas\nA,100\nB,92.5\nC,10\nD,5\n", encoding="utf-8")

    # Land cover maps on a 10 m grid over the boundary (200 x 100 pixels).
    # Codes: 1 forest, 2 grassland, 3 pasture, 9 clouds, 255 NoData.
    rows, cols = 100, 200
    cover_2020 = np.ones((rows, cols), dtype=np.uint8)
    cover_2020[:, 150:] = 2  # x 1500-2000 m is grassland in both years
    cover_2025 = cover_2020.copy()
    # Row 0 is the top of the map (y = 1000 m). Loss block: x 400-700, y 200-500.
    cover_2025[50:80, 40:70] = 3
    # Cloud block: x 100-200, y 800-900.
    cover_2025[10:20, 10:20] = 9
    write_raster(OUT / "cobertura_2020.tif", cover_2020, srs)
    write_raster(OUT / "cobertura_2025.tif", cover_2025, srs)

    # Delivery folder for the inventory: same layers plus two common defects.
    for name in ("limite.gpkg", "estratos.gpkg", "cobertura_2020.tif", "cobertura_2025.tif"):
        (delivery / name).write_bytes((OUT / name).read_bytes())
    # A 20 m version of the 2020 map: a different grid from the reference.
    write_raster(delivery / "cobertura_2020_20m.tif", cover_2020[::2, ::2].copy(), srs, pixel=20.0)
    # A shapefile with no .prj, so it has no CRS.
    write_layer(delivery / "parcelas_sin_crs.shp", "parcelas_sin_crs",
                [("P1", rect(100, 100, 150, 150))], None, field="parcela")

    print(f"Sample written to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
