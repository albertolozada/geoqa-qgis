"""Smoke test of the transition panel: build it, run a comparison and
highlight one cell, with a minimal stand-in for the QGIS interface."""

from pathlib import Path

from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

import geoqa.panel as panel_module
from geoqa.panel import Panel


class FakeIface:
    def __init__(self):
        self.window = QMainWindow()

    def mainWindow(self):
        return self.window


def test_panel_runs_and_highlights(sample, tmp_path, monkeypatch):
    project = QgsProject.instance()
    before = QgsRasterLayer(str(sample / "cobertura_2020.tif"), "2020")
    after = QgsRasterLayer(str(sample / "cobertura_2025.tif"), "2025")
    zones = QgsVectorLayer(str(sample / "estratos.gpkg"), "estratos", "ogr")
    project.addMapLayers([before, after, zones])

    panel = Panel(FakeIface())
    panel.anterior.setLayer(before)
    panel.posterior.setLayer(after)
    panel.zonas.setLayer(zones)
    panel.campo.setField("estrato")
    panel.excluir_b.setText("9")
    monkeypatch.setattr(panel_module.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *args, **kwargs: str(tmp_path)))
    panel.run()

    assert panel.output is not None and Path(panel.output, "transiciones.tif").exists()
    panel.grupo.setCurrentText("A")
    assert panel.table.rowCount() == 1 and panel.table.columnCount() == 2
    assert panel.table.item(0, 1).text() == "9.00"

    panel.resaltar(0, 1)
    preview = project.mapLayer(panel.preview)
    assert preview is not None and preview.isValid()
    project.removeAllMapLayers()


def test_panel_reports_grid_mismatch_in_a_dialog(sample, tmp_path, monkeypatch):
    project = QgsProject.instance()
    before = QgsRasterLayer(str(sample / "cobertura_2020.tif"), "2020")
    coarse = QgsRasterLayer(str(sample / "entrega" / "cobertura_2020_20m.tif"), "2020 20 m")
    zones = QgsVectorLayer(str(sample / "estratos.gpkg"), "estratos", "ogr")
    project.addMapLayers([before, coarse, zones])

    panel = Panel(FakeIface())
    panel.anterior.setLayer(before)
    panel.posterior.setLayer(coarse)
    panel.zonas.setLayer(zones)
    panel.campo.setField("estrato")
    messages = []
    monkeypatch.setattr(panel_module.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *args, **kwargs: str(tmp_path)))
    monkeypatch.setattr(panel_module.QMessageBox, "critical",
                        staticmethod(lambda parent, title, text: messages.append(text)))
    panel.run()

    assert messages and "cuadrícula" in messages[0]
    assert panel.isEnabled()
    project.removeAllMapLayers()
