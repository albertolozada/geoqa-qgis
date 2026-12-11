"""Conciliación de superficies vectoriales dentro de un límite."""
import csv
import json
import math
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    NULL, Qgis, QgsCoordinateTransform, QgsFeature, QgsFeatureRequest, QgsField, QgsGeometry,
    QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingParameterCrs, QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField, QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination, QgsProcessingParameterNumber,
    QgsVectorFileWriter, QgsVectorLayer,
)

from .version import VERSION


class GeoQA(QgsProcessingAlgorithm):
    def name(self):
        return 'geoqa_superficies'

    def displayName(self):
        return 'GeoQA · Conciliar superficies'

    def group(self):
        return 'GeoQA'

    def groupId(self):
        return 'geoqa'

    def createInstance(self):
        return GeoQA()

    def shortHelpString(self):
        return (
            'Calcula superficies planas en un CRS proyectado en metros. '
            'El CSV opcional debe tener encabezados grupo,hectareas, usar coma '
            'como separador y punto decimal. Se compara con el área única dentro '
            'del límite. Para perturbaciones, un hueco representa territorio sin '
            'eventos. Los insumos con geometrías inválidas deben revisarse antes.'
        )

    def initAlgorithm(self, config=None):
        for key, label in [('BOUNDARY', 'Límite del proyecto'), ('ZONES', 'Polígonos a revisar')]:
            self.addParameter(QgsProcessingParameterFeatureSource(
                key, label, [Qgis.ProcessingSourceType.VectorPolygon]))
        self.addParameter(QgsProcessingParameterField(
            'GROUP', 'Campo de agrupación (estrato o año)', parentLayerParameterName='ZONES'))
        self.addParameter(QgsProcessingParameterCrs('CRS', 'CRS proyectado en metros'))
        self.addParameter(QgsProcessingParameterFile(
            'REFERENCE', 'CSV de hectáreas declaradas', extension='csv', optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            'TOLERANCE', 'Tolerancia de conciliación (ha)',
            type=Qgis.ProcessingNumberParameterType.Double, defaultValue=0.005, minValue=0))
        self.addParameter(QgsProcessingParameterFolderDestination('OUTPUT', 'Carpeta de resultados'))

    def processAlgorithm(self, parameters, context, feedback):
        crs = self.parameterAsCrs(parameters, 'CRS', context)
        if not crs.isValid() or crs.isGeographic() or crs.mapUnits() != Qgis.DistanceUnit.Meters:
            raise QgsProcessingException('Selecciona un CRS proyectado en metros.')
        boundary = self.parameterAsSource(parameters, 'BOUNDARY', context)
        zones = self.parameterAsSource(parameters, 'ZONES', context)
        field = self.parameterAsString(parameters, 'GROUP', context)
        tolerance = self.parameterAsDouble(parameters, 'TOLERANCE', context)
        ref_path = self.parameterAsFile(parameters, 'REFERENCE', context)
        references = {}
        if ref_path:
            try:
                with open(ref_path, encoding='utf-8-sig', newline='') as stream:
                    for row in csv.DictReader(stream):
                        key = row['grupo'].strip()
                        value = float(row['hectareas'])
                        if not key or key in references or not math.isfinite(value) or value < 0:
                            raise ValueError(f'Grupo o superficie inválida: {key}')
                        references[key] = value
                if not references:
                    raise ValueError('El CSV no contiene registros.')
            except (KeyError, ValueError, OSError) as exc:
                raise QgsProcessingException(f'CSV de referencia: {exc}') from exc

        def check_cancelled():
            if feedback.isCanceled():
                raise QgsProcessingException('Ejecución cancelada.')

        def geometries(source):
            if not source or not source.sourceCrs().isValid():
                raise QgsProcessingException('El insumo no tiene un CRS válido.')
            transform = QgsCoordinateTransform(source.sourceCrs(), crs, context.transformContext())
            for feature in source.getFeatures(QgsFeatureRequest(), Qgis.ProcessingFeatureSourceFlag.SkipGeometryValidityChecks):
                check_cancelled()
                geom = feature.geometry()
                if geom.isEmpty() or not geom.isGeosValid():
                    raise QgsProcessingException(
                        f'{source.sourceName()}: geometría vacía o inválida en FID {feature.id()}.')
                if geom.transform(transform) != Qgis.GeometryOperationResult.Success or not geom.isGeosValid():
                    raise QgsProcessingException(f'Error de transformación en FID {feature.id()}.')
                yield feature, geom

        def checked(geometry):
            if geometry.lastError():
                raise QgsProcessingException(geometry.lastError())
            return geometry

        def union(items):
            return checked(QgsGeometry.unaryUnion(items)) if items else QgsGeometry()

        limit = union([geom for _, geom in geometries(boundary)])
        if limit.isEmpty() or limit.area() <= 0:
            raise QgsProcessingException('El límite carece de superficie.')
        grouped = defaultdict(list)
        covered = QgsGeometry()
        overlaps = []
        for feature, geom in geometries(zones):
            value = feature[field]
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            key = str(value).strip()
            if value == NULL or not key:
                raise QgsProcessingException(f'Grupo vacío en FID {feature.id()}.')
            grouped[key].append(geom)
            if covered.isEmpty():
                covered = geom
            else:
                intersection = checked(covered.intersection(geom))
                if intersection.area() > 0:
                    overlaps.append(intersection)
                covered = checked(covered.combine(geom))
        if not grouped:
            raise QgsProcessingException('La capa de polígonos está vacía.')

        report = QgsVectorLayer('None', 'conciliacion', 'memory')
        provider = report.dataProvider()
        provider.addAttributes([QgsField('grupo', QMetaType.Type.QString)] + [
            QgsField(label, QMetaType.Type.Double) for label in (
                'suma_entidades_ha', 'area_unica_ha', 'dentro_ha', 'fuera_ha',
                'declarada_ha', 'diferencia_ha')] + [QgsField('estado', QMetaType.Type.QString)])
        report.updateFields()
        for key in sorted(grouped.keys() | references.keys()):
            check_cancelled()
            items = grouped.get(key, [])
            dissolved = union(items)
            inside = checked(dissolved.intersection(limit)).area() / 10000 if items else None
            declared = references.get(key)
            delta = inside - declared if inside is not None and declared is not None else None
            if not items:
                status = 'SIN_GEOMETRIA'
            elif delta is None:
                status = 'SIN_REFERENCIA'
            else:
                status = 'COINCIDE' if abs(delta) <= tolerance else 'REVISAR'
            row = QgsFeature(report.fields())
            row.setAttributes([
                key, sum(g.area() for g in items) / 10000 if items else None,
                dissolved.area() / 10000 if items else None, inside,
                max(0, checked(dissolved.difference(limit)).area()) / 10000 if items else None,
                declared, delta, status])
            if not provider.addFeatures([row])[0]:
                raise QgsProcessingException('No se pudo registrar una fila de conciliación.')

        issues = QgsVectorLayer('MultiPolygon', 'incidencias', 'memory')
        issues.setCrs(crs)
        provider = issues.dataProvider()
        provider.addAttributes([QgsField('tipo', QMetaType.Type.QString), QgsField('hectareas', QMetaType.Type.Double)])
        issues.updateFields()
        summary = {}
        for label, geometry in (
            ('hueco', checked(limit.difference(covered))),
            ('solape', union(overlaps)),
            ('fuera', checked(covered.difference(limit))),
        ):
            summary[label] = max(0, geometry.area()) / 10000
            if summary[label] > 0:
                polygons = geometry.coerceToType(Qgis.WkbType.Polygon)
                for polygon in polygons:
                    if polygon.area() <= 0:
                        continue
                    feature = QgsFeature(issues.fields())
                    polygon.convertToMultiType()
                    feature.setGeometry(polygon)
                    feature.setAttributes([label, polygon.area() / 10000])
                    if not provider.addFeatures([feature])[0]:
                        raise QgsProcessingException(f'No se pudo registrar la geometría de {label}.')

        root = Path(self.parameterAsString(parameters, 'OUTPUT', context))
        root.mkdir(parents=True, exist_ok=True)
        run_id = 'GeoQA_' + uuid4().hex[:12]
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            stage = Path(temporary) / run_id
            stage.mkdir()
            for layer, filename, driver in (
                (report, 'conciliacion.xlsx', 'XLSX'),
                (issues, 'incidencias.gpkg', 'GPKG'),
            ):
                check_cancelled()
                options = QgsVectorFileWriter.SaveVectorOptions()
                options.driverName = driver
                options.layerName = layer.name()
                result = QgsVectorFileWriter.writeAsVectorFormatV3(
                    layer, str(stage / filename), context.transformContext(), options)
                if result[0] != QgsVectorFileWriter.WriterError.NoError:
                    raise QgsProcessingException(str(result))
            manifest = {
                'version': VERSION, 'qgis': Qgis.QGIS_VERSION,
                'utc': datetime.now(timezone.utc).isoformat(),
                'inputs': {key: str(parameters.get(key, '')) for key in ('BOUNDARY', 'ZONES', 'REFERENCE')},
                'crs': crs.authid(), 'crs_wkt': crs.toWkt(), 'method': 'planar',
                'group_field': field, 'tolerance_ha': tolerance,
                'reference_ha': references, 'boundary_ha': limit.area() / 10000,
                'issues_ha': summary,
            }
            (stage / 'ejecucion.json').write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            check_cancelled()
            stage.rename(root / run_id)
        return {'OUTPUT': str(root / run_id)}

