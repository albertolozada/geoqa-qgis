"""Superficie por clase y estrato sobre la cuadrícula original."""
import csv
import json
import math
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, gdal_array, ogr, osr
from qgis.core import (
    NULL, Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsFeatureRequest, QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
    QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterString,
)

from .version import VERSION

# GDAL 3.11 merged the vector 'Memory' driver into 'MEM'.
VECTOR_MEMORY_DRIVER = 'MEM' if int(gdal.VersionInfo()) >= 3110000 else 'Memory'


class SuperficiesRaster(QgsProcessingAlgorithm):
    def name(self):
        return 'geoqa_superficies_raster'

    def displayName(self):
        return 'GeoQA · Conciliar superficies ráster por zona'

    def group(self):
        return 'GeoQA'

    def groupId(self):
        return 'geoqa'

    def createInstance(self):
        return SuperficiesRaster()

    def shortHelpString(self):
        return ('Cuenta centros de píxel por grupo en la banda 1 de rásteres categóricos '
                'enteros en un CRS proyectado en metros. Conserva la cuadrícula original. '
                'Los códigos extra NoData se separan por comas. La tabla incluye el área '
                'rasterizada, el área vectorial del grupo disuelto y los píxeles sin datos. '
                'Los grupos se miden independientemente y sus solapes pueden contarse dos veces. '
                'CSV UTF-8 separado por punto y coma.')

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterMultipleLayers(
            'RASTERS', 'Rásteres categóricos (banda 1)', Qgis.ProcessingSourceType.Raster))
        self.addParameter(QgsProcessingParameterFeatureSource(
            'ZONES', 'Zonas de análisis', [Qgis.ProcessingSourceType.VectorPolygon]))
        self.addParameter(QgsProcessingParameterField(
            'GROUP', 'Campo de agrupación', parentLayerParameterName='ZONES'))
        self.addParameter(QgsProcessingParameterString(
            'NODATA', 'Códigos adicionales sin datos (separados por comas)', optional=True))
        self.addParameter(QgsProcessingParameterFolderDestination('OUTPUT', 'Carpeta de resultados'))

    def processAlgorithm(self, parameters, context, feedback):
        layers = self.parameterAsLayerList(parameters, 'RASTERS', context)
        zones = self.parameterAsSource(parameters, 'ZONES', context)
        field = self.parameterAsString(parameters, 'GROUP', context)
        try:
            extra = sorted({int(code.strip()) for code in
                            self.parameterAsString(parameters, 'NODATA', context).split(',') if code.strip()})
        except ValueError as exc:
            raise QgsProcessingException('Los códigos NoData deben ser enteros.') from exc
        if not layers or not zones or not zones.sourceCrs().isValid() or field not in zones.fields().names():
            raise QgsProcessingException('Selecciona rásteres, zonas con CRS válido y un campo de agrupación.')
        root = Path(self.parameterAsString(parameters, 'OUTPUT', context))
        root.mkdir(parents=True, exist_ok=True)
        run_id = 'GeoQA_raster_' + uuid4().hex[:12]
        fields = ('raster', 'grupo', 'tipo', 'codigo', 'pixeles', 'hectareas',
                  'zona_vectorial_ha', 'zona_rasterizada_ha', 'sin_datos_pct')
        manifest = {
            'version': VERSION, 'qgis': Qgis.QGIS_VERSION, 'gdal': gdal.VersionInfo('RELEASE_NAME'),
            'utc': datetime.now(timezone.utc).isoformat(),
            'zonas': str(parameters['ZONES']), 'campo': field, 'banda': 1,
            'borde': 'centro del pixel', 'superficie': 'planar en la cuadricula original',
            'codigos_nodata_adicionales': extra, 'rasters': [],
        }
        with tempfile.TemporaryDirectory(dir=root) as temp:
            stage = Path(temp) / run_id
            stage.mkdir()
            with (stage / 'superficies.csv').open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fields, delimiter=';')
                writer.writeheader()
                for layer in layers:
                    check_cancelled(feedback)
                    dataset = gdal.OpenEx(layer.source(), gdal.OF_RASTER)
                    if dataset is None or dataset.RasterCount == 0:
                        raise QgsProcessingException(f'GDAL no pudo abrir {layer.source()}.')
                    metadata, rows = summarize(dataset, zones, field, extra, context, feedback)
                    manifest['rasters'].append(dict(metadata, fuente=layer.source(), nombre=layer.name()))
                    for row in rows:
                        writer.writerow(dict(row, raster=layer.source()))
            (stage / 'ejecucion.json').write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            check_cancelled(feedback)
            stage.rename(root / run_id)
        return {'OUTPUT': str(root / run_id)}


def check_cancelled(feedback):
    if feedback.isCanceled():
        raise QgsProcessingException('Ejecución cancelada.')


def summarize(dataset, zones, field, extra, context, feedback):
    srs = dataset.GetSpatialRef()
    grid = dataset.GetGeoTransform(can_return_null=True)
    if not srs or not srs.IsProjected() or not math.isclose(srs.GetLinearUnits(), 1) or not grid:
        raise QgsProcessingException('Se requiere un ráster georreferenciado en un CRS proyectado en metros.')
    pixel_ha = abs(grid[1]*grid[5] - grid[2]*grid[4]) / 10000
    if pixel_ha <= 0:
        raise QgsProcessingException('Cuadrícula sin superficie de píxel válida.')
    wkt = srs.ExportToWkt()
    crs = QgsCoordinateReferenceSystem()
    if not crs.createFromWkt(wkt):
        raise QgsProcessingException('QGIS no pudo interpretar el CRS ráster.')
    transform = QgsCoordinateTransform(zones.sourceCrs(), crs, context.transformContext())
    groups = defaultdict(list)
    for feature in zones.getFeatures(QgsFeatureRequest(), Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks):
        check_cancelled(feedback)
        geometry = feature.geometry()
        value = feature[field]
        if value == NULL or not str(value).strip() or geometry.isEmpty() or not geometry.isGeosValid():
            raise QgsProcessingException(f'Geometría inválida, vacía o grupo vacío en FID {feature.id()}.')
        if geometry.transform(transform) != Qgis.GeometryOperationResult.Success or not geometry.isGeosValid():
            raise QgsProcessingException(f'Error al transformar FID {feature.id()}.')
        groups[str(value).strip()].append(geometry)
    if not groups:
        raise QgsProcessingException('La capa de zonas está vacía.')

    width, height = dataset.RasterXSize, dataset.RasterYSize
    band = dataset.GetRasterBand(1)
    if not np.issubdtype(gdal_array.GDALTypeCodeToNumericTypeCode(band.DataType), np.integer):
        raise QgsProcessingException('La banda 1 debe contener clases enteras.')
    if width * height > 100_000_000:
        raise QgsProcessingException('El ráster supera 100 millones de píxeles. Recórtalo al área de interés.')
    mask = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    mask.SetGeoTransform(grid)
    mask.SetProjection(wkt)
    mask_band = mask.GetRasterBand(1)
    valid_band = band.GetMaskBand()
    # Las máscaras GDAL explícitas pueden coexistir con un valor NoData.
    nodata = band.GetNoDataValue()
    metadata = dict(crs=crs.authid(), crs_wkt=wkt, transformacion=grid, columnas=width,
                    filas=height, hectareas_por_pixel=pixel_ha,
                    nodata=str(nodata) if nodata is not None else None,
                    mascara_gdal=band.GetMaskFlags(), codigos_observados=[])
    observed = set()
    rows = []
    for key, geometries in sorted(groups.items()):
        check_cancelled(feedback)
        merged = geometries[0].unaryUnion(geometries)
        if merged.isEmpty() or merged.lastError():
            raise QgsProcessingException(f'Error al disolver el grupo {key}.')
        vector = ogr.GetDriverByName(VECTOR_MEMORY_DRIVER).CreateDataSource('')
        layer = vector.CreateLayer('zona', srs=osr.SpatialReference(wkt))
        feature = ogr.Feature(layer.GetLayerDefn())
        geom = ogr.CreateGeometryFromWkb(bytes(merged.asWkb()))
        if geom is None or feature.SetGeometry(geom) != 0 or layer.CreateFeature(feature) != 0:
            raise QgsProcessingException(f'OGR no pudo leer el grupo {key}.')
        if mask_band.Fill(0) != 0 or gdal.RasterizeLayer(mask, [1], layer, burn_values=[1]) != 0:
            raise QgsProcessingException(f'No se pudo rasterizar el grupo {key}.')
        counts = defaultdict(int)
        missing = total = 0
        for y in range(0, height, 128):
            for x in range(0, width, 2048):
                check_cancelled(feedback)
                window = (x, y, min(2048, width-x), min(128, height-y))
                inside = mask_band.ReadAsArray(*window).astype(bool)
                if not inside.any():
                    continue
                values = band.ReadAsArray(*window)[inside]
                valid = valid_band.ReadAsArray(*window)[inside] != 0
                if nodata is not None:
                    valid &= values != nodata
                if extra:
                    valid &= ~np.isin(values, extra)
                total += len(values)
                missing += len(values) - int(valid.sum())
                codes, frequency = np.unique(values[valid], return_counts=True)
                for code, count in zip(codes, frequency):
                    counts[int(code)] += int(count)
        observed.update(counts)
        base = dict(grupo=key, zona_vectorial_ha=merged.area()/10000,
                    zona_rasterizada_ha=total*pixel_ha,
                    sin_datos_pct=100*missing/total if total else '')
        rows.extend(dict(base, tipo='CLASE', codigo=code, pixeles=count, hectareas=count*pixel_ha)
                    for code, count in sorted(counts.items()))
        rows.append(dict(base, tipo='SIN_DATOS' if total else 'SIN_PIXELES', codigo='',
                         pixeles=missing, hectareas=missing*pixel_ha))
    metadata['codigos_observados'] = sorted(observed)
    return metadata, rows
