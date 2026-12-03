"""Project resources and writable data, independent of source package locations."""

import os
import sys
from pathlib import Path

IS_FROZEN = getattr(sys, "frozen", False)
if IS_FROZEN:
    PROJECT_ROOT = Path(sys._MEIPASS)
    if sys.platform == "darwin":
        DATA_DIRECTORY = Path.home() / "Library" / "Application Support" / "Pypeople"
    else:
        local_app_data = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        DATA_DIRECTORY = Path(local_app_data) / "Pypeople"
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[1]
    DATA_DIRECTORY = PROJECT_ROOT

ASSET_DIRECTORY = PROJECT_ROOT / "assets"
BUILTIN_CHARACTER_DIRECTORY = PROJECT_ROOT / "characters"
CHARACTER_DIRECTORY = DATA_DIRECTORY / "characters"
SAVE_DIRECTORY = DATA_DIRECTORY / "saves"
LOG_DIRECTORY = DATA_DIRECTORY / "logs"
MODEL_LOG_DIRECTORY = LOG_DIRECTORY / "model_requests"
APP_SETTINGS_PATH = DATA_DIRECTORY / "app_settings.json"
ENV_PATH = DATA_DIRECTORY / ".env"
