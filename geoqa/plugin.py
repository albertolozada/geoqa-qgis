from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QAction
from qgis.core import QgsApplication, QgsProcessingProvider

from .inventario import Inventario
from .superficies import GeoQA
from .superficies_raster import SuperficiesRaster


class GeoQAProvider(QgsProcessingProvider):
    def id(self):
        return 'geoqa'

    def name(self):
        return 'GeoQA'

    def loadAlgorithms(self):
        self.addAlgorithm(Inventario())
        self.addAlgorithm(GeoQA())
        self.addAlgorithm(SuperficiesRaster())


class GeoQAPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.panel = None
        self.action = None
        self.provider = None

    def initGui(self):
        provider = GeoQAProvider()
        if not QgsApplication.processingRegistry().addProvider(provider):
            raise RuntimeError('No se pudo registrar el proveedor GeoQA.')
        self.provider = provider
        if self.iface is not None:
            self.action = QAction('Abrir panel GeoQA', self.iface.mainWindow())
            self.action.triggered.connect(self.abrir_panel)
            self.iface.addPluginToMenu('GeoQA', self.action)

    def abrir_panel(self):
        if self.panel is None:
            from .panel import Panel
            self.panel = Panel(self.iface)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.panel)
        self.panel.show()
        self.panel.raise_()

    def unload(self):
        if self.panel is not None:
            self.iface.removeDockWidget(self.panel)
            self.panel.deleteLater()
            self.panel = None
        if self.action is not None:
            self.iface.removePluginMenu('GeoQA', self.action)
            self.action.deleteLater()
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
