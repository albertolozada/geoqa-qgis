"""Start a headless QGIS once for all tests and register the GeoQA provider."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample"
sys.path.insert(0, str(ROOT))

from qgis.core import QgsApplication  # noqa: E402

_app = QgsApplication([], True)
_app.initQgis()

from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()

from geoqa.plugin import GeoQAPlugin  # noqa: E402

_plugin = GeoQAPlugin(None)
_plugin.initGui()


@pytest.fixture(scope="session")
def sample():
    if not (SAMPLE / "estratos.gpkg").exists():
        raise RuntimeError("Run scripts/make_sample_data.py first.")
    return SAMPLE


@pytest.fixture(scope="session")
def plugin():
    return _plugin


def pytest_sessionfinish(session, exitstatus):
    """Unload the plugin and close QGIS before Python tears the bindings down."""
    from qgis.core import QgsProject

    _plugin.unload()
    QgsProject.instance().clear()
    _app.exitQgis()
