"""Each test runs one GeoQA tool on the synthetic sample and checks that the
planted problem comes out with the exact area (see scripts/make_sample_data.py)."""

import csv
import json
from pathlib import Path

import pytest
from osgeo import gdal, ogr
import processing
from qgis.core import (
    QgsApplication, QgsProcessingContext, QgsProcessingException, QgsProcessingFeatureSource,
    QgsProcessingFeedback, QgsProject, QgsRasterLayer, QgsVectorLayer,
)

from geoqa.transiciones import comparar
from geoqa.version import VERSION

TOL = 1e-6


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=";"))


def read_table(path):
    """conciliacion.xlsx as a dict keyed by group."""
    ds = ogr.Open(str(path))
    layer = ds.GetLayer(0)
    names = [layer.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(layer.GetLayerDefn().GetFieldCount())]
    return {f.GetField("grupo"): {n: f.GetField(n) for n in names} for f in layer}


def test_provider_loads_three_algorithms(plugin):
    provider = QgsApplication.processingRegistry().providerById("geoqa")
    assert provider is not None
    assert sorted(a.id() for a in provider.algorithms()) == [
        "geoqa:geoqa_inventario", "geoqa:geoqa_superficies", "geoqa:geoqa_superficies_raster"]


def test_metadata_version_matches_code():
    meta = (Path(__file__).resolve().parents[1] / "geoqa" / "metadata.txt").read_text(encoding="utf-8")
    assert f"version={VERSION}" in meta


def test_inventory_flags_grid_and_missing_crs(sample, tmp_path):
    out = tmp_path / "inventario.csv"
    processing.run("geoqa:geoqa_inventario", {"INPUT": str(sample / "entrega"), "OUTPUT": str(out)})
    rows = {(r["ruta"], r["capa"]): r for r in read_csv(out)}
    assert rows[("cobertura_2020.tif", "")]["cuadricula_identica"] == "SI"
    assert rows[("cobertura_2025.tif", "")]["cuadricula_identica"] == "SI"
    assert rows[("cobertura_2020_20m.tif", "")]["cuadricula_identica"] == "NO"
    assert rows[("parcelas_sin_crs.shp", "parcelas_sin_crs")]["estado"] == "SIN_CRS"
    assert rows[("estratos.gpkg", "estratos")]["entidades"] == "4"
    assert rows[("estratos.gpkg", "estratos")]["crs"] == "EPSG:32618"


@pytest.fixture(scope="module")
def vector_run(sample, tmp_path_factory):
    out = tmp_path_factory.mktemp("superficies")
    result = processing.run("geoqa:geoqa_superficies", {
        "BOUNDARY": str(sample / "limite.gpkg"), "ZONES": str(sample / "estratos.gpkg"),
        "GROUP": "estrato", "CRS": "EPSG:32618", "REFERENCE": str(sample / "declaradas.csv"),
        "TOLERANCE": 0.005, "OUTPUT": str(out)})
    return Path(result["OUTPUT"])


def test_vector_reconciliation_by_stratum(vector_run):
    table = read_table(vector_run / "conciliacion.xlsx")
    assert table["A"]["dentro_ha"] == pytest.approx(100, abs=TOL)
    assert table["A"]["estado"] == "COINCIDE"
    assert table["B"]["suma_entidades_ha"] == pytest.approx(93, abs=TOL)
    assert table["B"]["dentro_ha"] == pytest.approx(90, abs=TOL)
    assert table["B"]["fuera_ha"] == pytest.approx(3, abs=TOL)
    assert table["B"]["diferencia_ha"] == pytest.approx(-2.5, abs=TOL)
    assert table["B"]["estado"] == "REVISAR"
    assert table["C"]["estado"] == "COINCIDE"
    assert table["D"]["estado"] == "SIN_GEOMETRIA"


def test_vector_gap_overlap_outside(vector_run):
    manifest = json.loads((vector_run / "ejecucion.json").read_text(encoding="utf-8"))
    assert manifest["version"] == VERSION
    assert manifest["boundary_ha"] == pytest.approx(200, abs=TOL)
    assert manifest["issues_ha"]["hueco"] == pytest.approx(10, abs=TOL)
    assert manifest["issues_ha"]["solape"] == pytest.approx(10, abs=TOL)
    assert manifest["issues_ha"]["fuera"] == pytest.approx(3, abs=TOL)
    layer = QgsVectorLayer(str(vector_run / "incidencias.gpkg"), "i", "ogr")
    kinds = sorted({f["tipo"] for f in layer.getFeatures()})
    assert kinds == ["fuera", "hueco", "solape"]


def test_vector_rejects_geographic_crs(sample, tmp_path):
    with pytest.raises(QgsProcessingException):
        processing.run("geoqa:geoqa_superficies", {
            "BOUNDARY": str(sample / "limite.gpkg"), "ZONES": str(sample / "estratos.gpkg"),
            "GROUP": "estrato", "CRS": "EPSG:4326", "OUTPUT": str(tmp_path)})


def test_raster_areas_by_stratum(sample, tmp_path):
    result = processing.run("geoqa:geoqa_superficies_raster", {
        "RASTERS": [str(sample / "cobertura_2025.tif")], "ZONES": str(sample / "estratos.gpkg"),
        "GROUP": "estrato", "NODATA": "9", "OUTPUT": str(tmp_path)})
    rows = read_csv(Path(result["OUTPUT"]) / "superficies.csv")
    a = {(r["tipo"], r["codigo"]): float(r["hectareas"]) for r in rows if r["grupo"] == "A"}
    assert a[("CLASE", "1")] == pytest.approx(90, abs=TOL)
    assert a[("CLASE", "3")] == pytest.approx(9, abs=TOL)
    assert a[("SIN_DATOS", "")] == pytest.approx(1, abs=TOL)
    b = [r for r in rows if r["grupo"] == "B" and r["tipo"] == "SIN_DATOS"][0]
    # B has 3 ha outside the raster extent: the vector zone is 93 ha, the raster sees 90.
    assert float(b["zona_vectorial_ha"]) == pytest.approx(93, abs=TOL)
    assert float(b["zona_rasterizada_ha"]) == pytest.approx(90, abs=TOL)


def test_transition_matrix(sample, tmp_path):
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    before = QgsRasterLayer(str(sample / "cobertura_2020.tif"), "2020")
    after = QgsRasterLayer(str(sample / "cobertura_2025.tif"), "2025")
    zones = QgsVectorLayer(str(sample / "estratos.gpkg"), "estratos", "ogr")
    source = QgsProcessingFeatureSource(zones, context)
    folder, rows, manifest = comparar(
        before, after, source, "estrato", [[], [9]], str(tmp_path), context, QgsProcessingFeedback())
    a = {(r["origen"], r["destino"]): r["hectareas"] for r in rows if r["grupo"] == "A" and r["tipo"] == "CLASE"}
    assert a == {(1, 1): pytest.approx(90, abs=TOL), (1, 3): pytest.approx(9, abs=TOL)}
    assert manifest["codigos_por_mapa"] == [[1, 2], [1, 2, 3, 9]]
    ds = gdal.Open(str(folder / "transiciones.tif"))
    assert ds.RasterXSize == 200 and ds.RasterYSize == 100
    assert (folder / "matriz.csv").exists()
