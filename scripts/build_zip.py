"""Package the plugin as dist/geoqa-<version>.zip for
QGIS > Plugins > Manage and Install Plugins > Install from ZIP.

Run from the repository root:
    python scripts/build_zip.py
"""

import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "geoqa"


def main():
    meta = (PLUGIN / "metadata.txt").read_text(encoding="utf-8")
    version = re.search(r"^version=(.+)$", meta, re.M).group(1).strip()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / f"geoqa-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PLUGIN.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                zf.write(path, Path("geoqa") / path.relative_to(PLUGIN))
        zf.write(ROOT / "LICENSE", "geoqa/LICENSE")
    print(f"Saved {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
