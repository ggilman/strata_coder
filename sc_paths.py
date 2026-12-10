# filesystem locations shared by every strata-coder module.
#
# The generic half lives in localcode_lib.paths - every name is derived from
# BRAND_STRATA, so the entry script configures the brand and sets
# SCRIPT_PATH/MENU_PATH/STATUS_PATH before importing anything else. This shim
# re-exports the library names and adds the two strata-specific locations.
import os

from localcode_lib.paths import (  # noqa: F401
    IS_WINDOWS, PROJECT_DIR, APP_DIR,
    OPENCODE_DIR, OPENCODE_EXE, OPENCODE_CFG,
    API_KEY_PATH, API_KEY_SETTING_PATH, MODEL_INTEGRITY_PATH,
    STATE_PATH, SETUP_PATH, DOWNLOAD_DIR, LOG_DIR, UNPACK_DIR,
    RG_DIR, RG_EXE, SANDBOX_DIR, WSL_DIR, RG_ASSET_FILTER,
    PROJECT_SCRIPTS_DIR, SCRIPT_PATH, MENU_PATH, STATUS_PATH,
)
from localcode_lib.paths import _resolve_env_dir

# the folder holding this shim: the entry, setup.py, status.py and the sc_*
# modules all sit next to each other (they always have), so SC_DIR identifies
# the project folder too.
SC_DIR = os.path.dirname(os.path.abspath(__file__))

# the Strata engine's own settings json (its last data_dir, install list, ...)
if IS_WINDOWS:
    STRATA_SETTINGS_PATH = os.path.join(
        _resolve_env_dir("APPDATA", "~\\AppData\\Roaming"), "Strata", "settings.json")
else:
    STRATA_SETTINGS_PATH = os.path.join(
        _resolve_env_dir("XDG_CONFIG_HOME", "~/.config"), "strata", "settings.json")
