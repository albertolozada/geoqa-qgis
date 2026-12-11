"""Build docs/demo.gif: GeoQA run on the synthetic sample, rendered by QGIS.

Needs a Python with QGIS (3.44 or 4.x) and Pillow. Run from the repository
root after scripts/make_sample_data.py:
    QT_QPA_PLATFORM=offscreen python scripts/make_demo.py

Genera la animacion de la demo con los resultados reales del complemento.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample"
OUT = ROOT / "docs"
sys.path.insert(0, str(ROOT))

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from osgeo import ogr  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
import processing  # noqa: E402
from qgis.PyQt.QtCore import QBuffer, QIODevice, QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPainter  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsMapRendererCustomPainterJob,
    QgsMapSettings, QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer,
    QgsRectangle, QgsRendererCategory, QgsSingleSymbolRenderer, QgsVectorLayer,
)

Processing.initialize()
from geoqa.plugin import GeoQAPlugin  # noqa: E402
from geoqa.panel import Panel  # noqa: E402
import geoqa.panel as panel_module  # noqa: E402

plugin = GeoQAPlugin(None)
plugin.initGui()

W, H = 960, 540
BG, INK, MUTED, LINE = "#f6f7f4", "#1f2a24", "#5b6660", "#dfe2dc"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size, bold=False):
    try:
        return ImageFont.truetype(FONT_B if bold else FONT, size)
    except OSError:
        return ImageFont.load_default()


def qimage_to_pil(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    tmp = Path(tempfile.mkstemp(suffix=".png")[1])
    tmp.write_bytes(bytes(buffer.data()))
    return Image.open(tmp).convert("RGB")


def fills(layer, field, colours, opacity=1.0, outline="#ffffff"):
    cats = []
    for value, colour in colours.items():
        symbol = QgsFillSymbol.createSimple({"color": colour, "outline_color": outline, "outline_width": "0.3"})
        cats.append(QgsRendererCategory(value, symbol, str(value)))
    layer.setRenderer(QgsCategorizedSymbolRenderer(field, cats))
    layer.setOpacity(opacity)


def render(layers, size, extent):
    settings = QgsMapSettings()
    settings.setLayers(layers)
    settings.setOutputSize(QSize(*size))
    settings.setBackgroundColor(QColor(BG))
    settings.setDestinationCrs(layers[0].crs())
    settings.setExtent(extent)
    image = QImage(QSize(*size), QImage.Format.Format_ARGB32)
    image.fill(QColor(BG))
    painter = QPainter(image)
    job = QgsMapRendererCustomPainterJob(settings, painter)
    job.renderSynchronously()
    painter.end()
    return qimage_to_pil(image)


def frame(step, title):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 54], fill="#2f5d50")
    d.text((22, 15), f"{step}", font=font(20, True), fill="#cfe8dc")
    d.text((50, 16), title, font=font(18, True), fill="#ffffff")
    d.text((W - 22, H - 22), "GeoQA for QGIS · synthetic sample data", font=font(12), fill=MUTED, anchor="rs")
    return img, d


def legend(d, x, y, items):
    for colour, label in items:
        d.rectangle([x, y, x + 18, y + 18], fill=colour, outline="#ffffff")
        d.text((x + 28, y + 1), label, font=font(15), fill=INK)
        y += 30
    return y


def main():
    OUT.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="geoqa_demo_"))

    boundary = QgsVectorLayer(str(SAMPLE / "limite.gpkg"), "limite", "ogr")
    boundary.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
        {"color": "0,0,0,0", "outline_color": "#1f2a24", "outline_width": "0.9"})))
    strata = QgsVectorLayer(str(SAMPLE / "estratos.gpkg"), "estratos", "ogr")
    strata_colours = {"A": "#74c476", "B": "#fdae6b", "C": "#9e9ac8"}
    fills(strata, "estrato", strata_colours, opacity=0.8)
    extent = QgsRectangle(500_000 - 120, 400_000 - 80, 502_220, 401_080)

    result = processing.run("geoqa:geoqa_superficies", {
        "BOUNDARY": str(SAMPLE / "limite.gpkg"), "ZONES": str(SAMPLE / "estratos.gpkg"),
        "GROUP": "estrato", "CRS": "EPSG:32618", "REFERENCE": str(SAMPLE / "declaradas.csv"),
        "TOLERANCE": 0.005, "OUTPUT": str(work)})
    run = Path(result["OUTPUT"])
    manifest = json.loads((run / "ejecucion.json").read_text(encoding="utf-8"))
    issues = QgsVectorLayer(str(run / "incidencias.gpkg"), "incidencias", "ogr")
    issue_colours = {"hueco": "#2b8cbe", "solape": "#e31a1c", "fuera": "#ff7f00"}
    fills(issues, "tipo", issue_colours, outline="#1f2a24")

    frames = []

    # 1. Inputs
    img, d = frame(1, "Inputs: a 200 ha project boundary and three strata")
    img.paste(render([boundary, strata], (700, 366), extent), (22, 80))
    y = legend(d, 750, 110, [(strata_colours[k], f"Stratum {k}") for k in "ABC"])
    d.text((750, y + 14), "Black line:", font=font(15, True), fill=INK)
    d.text((750, y + 36), "project boundary", font=font(15), fill=INK)
    d.text((750, y + 80), "Declared areas come", font=font(14), fill=MUTED)
    d.text((750, y + 100), "from a CSV, as in the", font=font(14), fill=MUTED)
    d.text((750, y + 120), "project documents.", font=font(14), fill=MUTED)
    frames.append(img)

    # 2. Gap, overlap, outside
    strata.setOpacity(0.25)
    ha = manifest["issues_ha"]
    img, d = frame(2, "Conciliar superficies finds the gap, the overlap and the area outside")
    img.paste(render([boundary, issues, strata], (700, 366), extent), (22, 80))
    legend(d, 750, 110, [
        (issue_colours["hueco"], f"Gap  {ha['hueco']:.2f} ha"),
        (issue_colours["solape"], f"Overlap  {ha['solape']:.2f} ha"),
        (issue_colours["fuera"], f"Outside  {ha['fuera']:.2f} ha"),
    ])
    d.text((750, 220), "Saved as incidencias.gpkg", font=font(14), fill=MUTED)
    d.text((750, 240), "to open in QGIS.", font=font(14), fill=MUTED)
    frames.append(img)

    # 3. Declared vs mapped
    ds = ogr.Open(str(run / "conciliacion.xlsx"))
    rows = [(f.GetField("grupo"), f.GetField("dentro_ha"), f.GetField("declarada_ha"),
             f.GetField("diferencia_ha"), f.GetField("estado")) for f in ds.GetLayer(0)]
    img, d = frame(3, "Declared vs. mapped area inside the boundary, by stratum")
    cols = [60, 200, 400, 590, 760]
    heads = ["Stratum", "Mapped (ha)", "Declared (ha)", "Difference", "Status"]
    d.rectangle([40, 96, 920, 140], fill="#e6ece8")
    for x, h in zip(cols, heads):
        d.text((x, 108), h, font=font(17, True), fill=INK)
    status_colour = {"COINCIDE": "#2f7d4f", "REVISAR": "#c1121f", "SIN_GEOMETRIA": "#b07d00"}
    y = 150
    for grupo, inside, declared, delta, status in rows:
        values = [grupo, "-" if inside is None else f"{inside:.2f}",
                  "-" if declared is None else f"{declared:.2f}",
                  "-" if delta is None else f"{delta:+.2f}", status]
        for x, v in zip(cols, values):
            colour = status_colour.get(v, INK) if v == status else INK
            d.text((x, y + 10), v, font=font(17, v == status), fill=colour)
        d.line([40, y + 46, 920, y + 46], fill=LINE, width=1)
        y += 56
    d.text((60, y + 20), "B: 92.5 ha declared, 90 ha mapped inside; 3 ha of B lie outside the boundary.",
           font=font(15), fill=MUTED)
    d.text((60, y + 44), "D: declared in the CSV but not drawn in the strata layer.", font=font(15), fill=MUTED)
    frames.append(img)

    # 4. Transition panel
    project = QgsProject.instance()
    before = QgsRasterLayer(str(SAMPLE / "cobertura_2020.tif"), "2020")
    after = QgsRasterLayer(str(SAMPLE / "cobertura_2025.tif"), "2025")
    cover = {1: ("#2d6a4f", "Forest"), 2: ("#d9ed92", "Grassland"), 3: ("#e9c46a", "Pasture"), 9: ("#ffffff", "Clouds")}
    after.setRenderer(QgsPalettedRasterRenderer(after.dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(k, QColor(c), n) for k, (c, n) in cover.items()]))
    zones = QgsVectorLayer(str(SAMPLE / "estratos.gpkg"), "estratos", "ogr")
    project.addMapLayers([before, after, zones])

    class Iface:
        window = QMainWindow()

        def mainWindow(self):
            return self.window

    panel = Panel(Iface())
    panel.anterior.setLayer(before)
    panel.posterior.setLayer(after)
    panel.zonas.setLayer(zones)
    panel.campo.setField("estrato")
    panel.excluir_b.setText("9")
    panel_module.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(work))
    panel.run()
    panel.grupo.setCurrentText("A")
    panel.resaltar(0, 1)  # forest to pasture
    highlight = project.mapLayer(panel.preview)
    panel.table.setMinimumHeight(80)
    panel.resize(350, 600)
    panel.widget().resize(350, 600)
    panel.widget().layout().activate()
    panel.ajustar_estado()
    panel.widget().layout().activate()
    app.processEvents()
    grab = panel.widget().grab()
    shot = qimage_to_pil(grab.toImage())
    shot.thumbnail((350, 462), Image.LANCZOS)

    img, d = frame(4, "Transition panel: 9 ha of forest became pasture in stratum A")
    img.paste(shot, (22, 66))
    d.rectangle([21, 65, 22 + shot.width, 66 + shot.height], outline=LINE)
    map_img = render([highlight, boundary, after], (560, 292), extent)
    img.paste(map_img, (380, 80))
    legend(d, 390, 392, [("#2d6a4f", "Forest"), ("#d9ed92", "Grassland")])
    legend(d, 560, 392, [("#ff7900", "Selected cell: 1 to 3"), ("#ffffff", "Clouds, excluded (code 9)")])
    frames.append(img)

    frames[0].save(OUT / "demo.gif", save_all=True, append_images=frames[1:],
                   duration=[2600, 2600, 2600, 3200], loop=0, optimize=True)
    frames[1].save(OUT / "preview.png")
    for i, f in enumerate(frames, 1):
        f.save(work / f"frame{i}.png")
    print(f"Saved docs/demo.gif ({(OUT / 'demo.gif').stat().st_size / 1e6:.2f} MB); frames in {work}")


if __name__ == "__main__":
    main()
    app.exitQgis()
