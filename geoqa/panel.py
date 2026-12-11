from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QComboBox, QDockWidget, QFileDialog, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QWidget,
)
from qgis.core import (
    Qgis, QgsPalettedRasterRenderer, QgsProcessingContext,
    QgsProcessingFeedback, QgsProject, QgsRasterLayer, QgsProcessingParameters,
    QgsProcessingParameterFeatureSource, QgsProcessingException,
)
from qgis.gui import QgsFieldComboBox, QgsMapLayerComboBox

from .transiciones import comparar


class Panel(QDockWidget):
    def __init__(self, iface):
        super().__init__('GeoQA · Análisis geoespacial', iface.mainWindow())
        self.iface = iface
        self.output = None
        self.preview = None
        self.rows = []
        widget = QWidget()
        form = QFormLayout(widget)
        self.setWidget(widget)
        for name, label, mask in (
            ('anterior', 'Mapa inicial', Qgis.LayerFilter.RasterLayer),
            ('posterior', 'Mapa final', Qgis.LayerFilter.RasterLayer),
            ('zonas', 'Zonas', Qgis.LayerFilter.PolygonLayer),
        ):
            selector = QgsMapLayerComboBox()
            selector.setFilters(mask)
            setattr(self, name, selector)
            form.addRow(label, selector)
        self.campo = QgsFieldComboBox()
        self.zonas.layerChanged.connect(self.campo.setLayer)
        self.campo.setLayer(self.zonas.currentLayer())
        form.addRow('Campo de zona', self.campo)
        self.excluir_a = QLineEdit()
        self.excluir_b = QLineEdit()
        form.addRow('Excluir códigos iniciales', self.excluir_a)
        form.addRow('Excluir códigos finales', self.excluir_b)
        self.status = QLabel('Los códigos se muestran tal como están almacenados. '
                             'Confirma su significado con la leyenda original.')
        self.status.setWordWrap(True)
        run = QPushButton('Calcular y exportar…')
        run.clicked.connect(self.run)
        form.addRow(run)
        form.addRow(self.status)
        self.grupo = QComboBox()
        self.grupo.currentIndexChanged.connect(self.mostrar_matriz)
        form.addRow('Zona de la matriz', self.grupo)
        self.table = QTableWidget()
        self.table.cellClicked.connect(self.resaltar)
        form.addRow(self.table)
        for label, identifier in (
            ('Inventariar entrega', 'geoqa_inventario'),
            ('Conciliar superficies vectoriales', 'geoqa_superficies'),
            ('Calcular superficies ráster por zona', 'geoqa_superficies_raster'),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, key=identifier: self.abrir(key))
            form.addRow(button)

    def ajustar_estado(self):
        # QFormLayout does not grow a word-wrapped label by itself.
        self.status.setMinimumHeight(self.status.heightForWidth(max(self.status.width(), 200)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.ajustar_estado()

    def abrir(self, key):
        import processing
        processing.execAlgorithmDialog('geoqa:' + key)

    def run(self):
        a, b, zone = (selector.currentLayer() for selector in (self.anterior, self.posterior, self.zonas))
        field = self.campo.currentField()
        if not a or not b or a == b or not zone or not field:
            QMessageBox.warning(self, 'GeoQA', 'Selecciona dos mapas distintos, una zona y su campo.')
            return
        try:
            excluded = [sorted({int(value) for value in box.text().split(',') if value.strip()})
                        for box in (self.excluir_a, self.excluir_b)]
        except ValueError:
            QMessageBox.warning(self, 'GeoQA', 'Separa con comas los códigos enteros que deseas excluir.')
            return
        output = QFileDialog.getExistingDirectory(self, 'Carpeta para los resultados')
        if not output:
            return
        context = QgsProcessingContext()
        context.setProject(QgsProject.instance())
        source = QgsProcessingParameters.parameterAsSource(
            QgsProcessingParameterFeatureSource('ZONES', 'Zonas', [Qgis.ProcessingSourceType.VectorPolygon]),
            {'ZONES': zone}, context)
        self.setEnabled(False)
        try:
            self.output, self.rows, metadata = comparar(
                a, b, source, field, excluded, output, context, QgsProcessingFeedback())
        except (QgsProcessingException, RuntimeError, ValueError, OSError) as exc:
            QMessageBox.critical(self, 'GeoQA', str(exc))
            return
        finally:
            self.setEnabled(True)
        self.preview = None
        self.grupo.blockSignals(True)
        self.grupo.clear()
        self.grupo.addItems(sorted({row['grupo'] for row in self.rows}))
        self.grupo.blockSignals(False)
        first, second = metadata['codigos_por_mapa']
        self.status.setText(f'Códigos observados en los mapas: {first} → {second}. '
                            'La matriz muestra hectáreas por zona. Pulsa una celda para ver '
                            'la transición en toda la extensión del ráster.\n'
                            f'Resultados: {self.output}')
        self.ajustar_estado()
        self.mostrar_matriz()

    def mostrar_matriz(self):
        group = self.grupo.currentText()
        items = [row for row in self.rows if row['grupo'] == group and row['tipo'] == 'CLASE']
        origins = sorted({row['origen'] for row in items})
        destinations = sorted({row['destino'] for row in items})
        self.table.clear()
        self.table.setRowCount(len(origins))
        self.table.setColumnCount(len(destinations))
        self.table.setVerticalHeaderLabels([f'De {code}' for code in origins])
        self.table.setHorizontalHeaderLabels([f'A {code}' for code in destinations])
        by_pair = {(row['origen'], row['destino']): row for row in items}
        for i, origin in enumerate(origins):
            for j, destination in enumerate(destinations):
                entry = by_pair.get((origin, destination))
                item = QTableWidgetItem(f"{entry['hectareas']:,.2f}" if entry else '0')
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if entry:
                    item.setData(Qt.ItemDataRole.UserRole, entry['codigo'])
                    item.setToolTip(f"{entry['pixeles']} píxeles")
                    if origin != destination:
                        item.setBackground(QColor('#ffe2a9'))
                self.table.setItem(i, j, item)

    def resaltar(self, row, column):
        item = self.table.item(row, column)
        code = item.data(Qt.ItemDataRole.UserRole) if item else None
        if code is None:
            return
        project = QgsProject.instance()
        layer = project.mapLayer(self.preview) if self.preview else None
        if layer is None:
            layer = QgsRasterLayer(str(self.output / 'transiciones.tif'), 'GeoQA · transición', 'gdal')
            if not layer.isValid():
                QMessageBox.warning(self, 'GeoQA', 'No se pudo abrir el mapa de transiciones.')
                return
        palette = [QgsPalettedRasterRenderer.Class(code, QColor('#ff7900'), 'Transición seleccionada')]
        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, palette))
        layer.triggerRepaint()
        if not project.mapLayer(layer.id()):
            project.addMapLayer(layer)
        self.preview = layer.id()
