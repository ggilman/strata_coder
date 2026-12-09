# filesystem locations shared by every strata-coder module.
# sc_*.py, strata-coder.py, setup.py, and status.py must sit next to
# each other (they always have), so SC_DIR identifies the entry script too.
import os
import sys

IS_WINDOWS = os.name == "nt"
SC_DIR = os.path.dirname(os.path.abspath(__file__))

def _resolve_project_dir():
    try:
        return os.getcwd()
    except OSError:
        return SC_DIR


def _resolve_env_dir(env_name, fallback_tilde):
    value = (os.environ.get(env_name) or "").strip()
    if value and os.path.isabs(value):
        return os.path.normpath(value)
    try:
        expanded = os.path.expanduser(fallback_tilde)
        return os.path.abspath(expanded)
    except OSError:
        return SC_DIR


PROJECT_DIR = _resolve_project_dir()
if IS_WINDOWS:
    APP_DIR = os.path.join(_resolve_env_dir("LOCALAPPDATA", "~\\AppData\\Local"), "strata-coder")
    STRATA_SETTINGS_PATH = os.path.join(_resolve_env_dir("APPDATA", "~\\AppData\\Roaming"), "Strata", "settings.json")
else:
    APP_DIR = os.path.join(_resolve_env_dir("XDG_DATA_HOME", "~/.local/share"), "strata-coder")
    STRATA_SETTINGS_PATH = os.path.join(_resolve_env_dir("XDG_CONFIG_HOME", "~/.config"), "strata", "settings.json")
OPENCODE_DIR = os.path.join(APP_DIR, "opencode")
OPENCODE_EXE = os.path.join(OPENCODE_DIR, "opencode.exe" if IS_WINDOWS else "opencode")
OPENCODE_CFG = os.path.join(APP_DIR, "opencode.json")
# the Strata server API key: stored in APP_DIR (never in the repository, so it can never
# be committed); OpenCode and every probe send it as a Bearer key. The recorded yes/no
# choice from the first-run prompt sits next to it in a small JSON setting.
API_KEY_PATH = os.path.join(APP_DIR, "api_key")
API_KEY_SETTING_PATH = os.path.join(APP_DIR, "api_key_setting.json")
# sha256 fingerprints of the configured model's GGUF shards, recorded once after setup and
# re-checked on later runs (size+mtime unchanged means no re-hash needed)
MODEL_INTEGRITY_PATH = os.path.join(APP_DIR, "model_integrity.json")
STATE_PATH = os.path.join(APP_DIR, "state.json")
SETUP_PATH = os.path.join(APP_DIR, "setup.json")
DOWNLOAD_DIR = os.path.join(APP_DIR, "downloads")
LOG_DIR = os.path.join(APP_DIR, "logs")
UNPACK_DIR = os.path.join(APP_DIR, "strata-unpack")
RG_DIR = os.path.join(APP_DIR, "ripgrep")
RG_EXE = os.path.join(RG_DIR, "rg.exe" if IS_WINDOWS else "rg")
SANDBOX_DIR = os.path.join(APP_DIR, "sandbox")
WSL_DIR = os.path.join(APP_DIR, "wsl")
RG_ASSET_FILTER = "ripgrep-*x86_64-pc-windows-msvc.zip" if IS_WINDOWS else "ripgrep-*-x86_64-unknown-linux-musl.tar.gz"

SCRIPT_PATH = os.path.join(SC_DIR, "strata-coder.py")
MENU_PATH = os.path.join(SC_DIR, "setup.py")
STATUS_PATH = os.path.join(SC_DIR, "status.py")
