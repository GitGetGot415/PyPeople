"""Source paths for the standalone conversation review tools."""

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def configure_imports():
    for directory in (ROOT, ROOT / "src"):
        if str(directory) not in sys.path:
            sys.path.insert(0, str(directory))
