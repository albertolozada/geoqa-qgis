"""Cruce de clases sobre una cuadrícula compartida."""
import csv
import json
import tempfile
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, gdal_array
from qgis.core import QgsProcessingException

from .superficies_raster import check_cancelled, summarize
from .version import VERSION


def comparar(anterior, posterior, zonas, campo, excluidos, carpeta, contexto, feedback):
    datasets = [gdal.OpenEx(layer.source(), gdal.OF_RASTER) for layer in (anterior, posterior)]
    if any(ds is None or ds.RasterCount < 1 for ds in datasets):
        raise QgsProcessingException('Selecciona dos rásteres legibles por GDAL.')
    a, b = datasets
    grid = a.GetGeoTransform(can_return_null=True)
    srs = a.GetSpatialRef()
    other_srs = b.GetSpatialRef()
    width, height = a.RasterXSize, a.RasterYSize
    if (not grid or not srs or not other_srs or not srs.IsSame(other_srs)
            or grid != b.GetGeoTransform(can_return_null=True)
            or (width, height) != (b.RasterXSize, b.RasterYSize)):
        raise QgsProcessingException('Los mapas deben compartir CRS, extensión y cuadrícula.')
    if width * height > 25_000_000:
        raise QgsProcessingException('Recorta los mapas a un máximo de 25 millones de píxeles.')
    bands = [ds.GetRasterBand(1) for ds in datasets]
    if any(not np.issubdtype(gdal_array.GDALTypeCodeToNumericTypeCode(band.DataType), np.integer)
           for band in bands):
        raise QgsProcessingException('Las dos primeras bandas deben contener clases enteras.')
    root = Path(carpeta)
    root.mkdir(parents=True, exist_ok=True)
    run = 'GeoQA_transiciones_' + uuid4().hex[:12]
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        stage = Path(temporary) / run
        stage.mkdir()
        path = stage / 'transiciones.tif'
        result = gdal.GetDriverByName('GTiff').Create(
            str(path), width, height, 1, gdal.GDT_Int32, ['TILED=YES', 'COMPRESS=DEFLATE'])
        if result is None:
            raise QgsProcessingException('No se pudo crear el mapa de transiciones.')
        result.SetProjection(srs.ExportToWkt())
        result.SetGeoTransform(grid)
        out = result.GetRasterBand(1)
        out.SetNoDataValue(0)
        ids = {}
        observed = [set(), set()]
        for y in range(0, height, 128):
            for x in range(0, width, 2048):
                check_cancelled(feedback)
                window = (x, y, min(2048, width-x), min(128, height-y))
                values = [band.ReadAsArray(*window) for band in bands]
                valid = np.ones(values[0].shape, dtype=bool)
                for i, (band, array) in enumerate(zip(bands, values)):
                    mask = band.GetMaskBand().ReadAsArray(*window) != 0
                    nodata = band.GetNoDataValue()
                    if nodata is not None:
                        mask &= array != nodata
                    observed[i].update(map(int, np.unique(array[mask])))
                    valid &= mask & ~np.isin(array, excluidos[i])
                pairs = np.empty(int(valid.sum()), dtype=[('a', values[0].dtype), ('b', values[1].dtype)])
                pairs['a'], pairs['b'] = values[0][valid], values[1][valid]
                unique, inverse = np.unique(pairs, return_inverse=True)
                codes = [ids.setdefault((int(pair['a']), int(pair['b'])), len(ids)+1) for pair in unique]
                block = np.zeros(valid.shape, dtype=np.int32)
                block[valid] = np.asarray(codes, dtype=np.int32)[inverse]
                if out.WriteArray(block, x, y) != 0:
                    raise QgsProcessingException('No se pudo escribir el mapa de transiciones.')
        out = None
        result.FlushCache()
        metadata, rows = summarize(result, zonas, campo, [], contexto, feedback)
        result = None
        pairs_by_id = {code: pair for pair, code in ids.items()}
        for row in rows:
            row['origen'], row['destino'] = pairs_by_id.get(row['codigo'], ('', ''))
        with (stage / 'matriz.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            fields = ['grupo','origen','destino','hectareas','pixeles','tipo','codigo',
                      'zona_vectorial_ha','zona_rasterizada_ha','sin_datos_pct']
            writer = csv.DictWriter(stream, fields, delimiter=';')
            writer.writeheader()
            writer.writerows(rows)
        manifest = dict(metadata, version=VERSION, anterior=anterior.source(), posterior=posterior.source(),
                        zonas=zonas.sourceName(), campo=campo, excluidos=excluidos,
                        borde='centro del pixel', codigos_por_mapa=[sorted(s) for s in observed],
                        transiciones=pairs_by_id)
        (stage / 'ejecucion.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        check_cancelled(feedback)
        stage.rename(root / run)
    return root / run, rows, manifest
