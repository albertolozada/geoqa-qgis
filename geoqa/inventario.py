"""Inventario de entregas vectoriales y ráster para QGIS."""
import csv
import json
from pathlib import Path
from uuid import uuid4

from osgeo import gdal, ogr
from qgis.core import (
    Qgis, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingParameterFile,
    QgsProcessingParameterFileDestination,
)


class Inventario(QgsProcessingAlgorithm):
    def name(self):
        return 'geoqa_inventario'

    def displayName(self):
        return 'GeoQA · Inventariar entrega cartográfica'

    def group(self):
        return 'GeoQA'

    def groupId(self):
        return 'geoqa'

    def createInstance(self):
        return Inventario()

    def shortHelpString(self):
        return ('Busca recursivamente SHP, GPKG, GeoJSON, KML, GDB, TIFF, VRT e IMG. '
                'Compara cada cuadrícula ráster con el primer ráster legible y georreferenciado '
                'en orden de ruta. Exporta CSV UTF-8 separado por punto y coma.')

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            'INPUT', 'Carpeta de la entrega', behavior=Qgis.ProcessingFileParameterBehavior.Folder))
        self.addParameter(QgsProcessingParameterFileDestination('OUTPUT', 'Inventario', 'CSV (*.csv)'))

    def processAlgorithm(self, parameters, context, feedback):
        root = Path(self.parameterAsFile(parameters, 'INPUT', context))
        output = Path(self.parameterAsFileOutput(parameters, 'OUTPUT', context))
        fields = ('ruta', 'capa', 'tipo', 'crs', 'extension', 'entidades', 'geometria',
                  'columnas', 'filas', 'bandas', 'tipo_pixel_por_banda', 'nodata_por_banda',
                  'transformacion', 'resolucion_x', 'resolucion_y',
                  'referencia_cuadricula', 'cuadricula_identica', 'estado')
        reference = None
        temporary = output.with_name(f'.{output.name}.{uuid4().hex}.tmp')
        rasters = {'.tif', '.tiff', '.vrt', '.img'}
        vectors = {'.shp', '.gpkg', '.geojson', '.kml', '.gdb'}
        try:
            with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fields, delimiter=';')
                writer.writeheader()
                for path in sorted(root.rglob('*')):
                    if feedback.isCanceled():
                        raise QgsProcessingException('Ejecución cancelada.')
                    suffix = path.suffix.lower()
                    if suffix not in rasters | vectors:
                        continue
                    row = {'ruta': str(path.relative_to(root)), 'estado': 'OK'}
                    try:
                        if suffix in rasters:
                            row['tipo'] = 'raster'
                            ds = gdal.OpenEx(str(path), gdal.OF_RASTER)
                            if ds is None:
                                raise ValueError('GDAL no pudo abrir el ráster.')
                            srs = ds.GetSpatialRef()
                            transform = ds.GetGeoTransform(can_return_null=True)
                            size = (ds.RasterXSize, ds.RasterYSize)
                            bands = [ds.GetRasterBand(i) for i in range(1, ds.RasterCount + 1)]
                            row.update(crs=crs_name(srs), columnas=size[0], filas=size[1],
                                       bandas=len(bands), transformacion=json.dumps(transform),
                                       tipo_pixel_por_banda=json.dumps([gdal.GetDataTypeName(b.DataType) for b in bands]),
                                       nodata_por_banda=json.dumps([str(b.GetNoDataValue()) if b.GetNoDataValue() is not None else None for b in bands]))
                            if transform:
                                x, a, b, y, d, e = transform
                                corners = [(x + a*i + b*j, y + d*i + e*j)
                                           for i, j in ((0, 0), (size[0], 0), (0, size[1]), size)]
                                xs, ys = zip(*corners)
                                row.update(resolucion_x=(a*a+d*d)**0.5, resolucion_y=(b*b+e*e)**0.5,
                                           extension=json.dumps([min(xs), min(ys), max(xs), max(ys)]))
                            if srs and transform:
                                if reference is None:
                                    reference = (row['ruta'], srs.Clone(), size, transform)
                                name, ref_srs, ref_size, ref_transform = reference
                                row.update(referencia_cuadricula=name, cuadricula_identica=
                                           'SI' if srs.IsSame(ref_srs) and size == ref_size and transform == ref_transform else 'NO')
                            else:
                                row['estado'] = 'GEORREFERENCIACION_INCOMPLETA'
                            writer.writerow(row)
                        else:
                            row['tipo'] = 'vector'
                            ds = ogr.Open(str(path))
                            if ds is None or ds.GetLayerCount() == 0:
                                raise ValueError('OGR no encontró capas.')
                            for layer in ds:
                                srs = layer.GetSpatialRef()
                                extent = layer.GetExtent() if layer.GetGeomType() != ogr.wkbNone else None
                                writer.writerow(dict(row, capa=layer.GetName(), crs=crs_name(srs),
                                                     extension=json.dumps([extent[0], extent[2], extent[1], extent[3]]) if extent else '',
                                                     entidades=layer.GetFeatureCount(), geometria=ogr.GeometryTypeToName(layer.GetGeomType()),
                                                     estado='SIN_CRS' if srs is None and layer.GetGeomType() != ogr.wkbNone else 'OK'))
                    except (RuntimeError, ValueError) as exc:
                        writer.writerow(dict(row, estado=f'ERROR: {exc}'))
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        return {'OUTPUT': str(output)}


def crs_name(srs):
    if srs is None:
        return ''
    code = srs.GetAuthorityCode(None)
    authority = srs.GetAuthorityName(None)
    return f'{authority}:{code}' if authority and code else srs.GetName()
