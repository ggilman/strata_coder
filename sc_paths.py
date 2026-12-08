# filesystem locations shared by every strata-coder module.
# sc_*.py, strata-coder.py, setup.py, and status.py must sit next to
# each other (they always have), so SC_DIR identifies the entry script too.
import os
import sys

IS_WINDOWS = os.name == "nt"
SC_DIR = os.path.dirname(os.path.abspath(__file__))

PROJECT_DIR = os.getcwd()
if IS_WINDOWS:
    APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"), "strata-coder")
    STRATA_SETTINGS_PATH = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming"), "Strata", "settings.json")
else:
    APP_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "strata-coder")
    STRATA_SETTINGS_PATH = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "strata", "settings.json")
# STRATA_CODER_HOME moves everything strata-coder keeps (state.json, setup.json, the API key, logs, Strata
# itself) to another folder, e.g. C:\ProgramData\strata-coder for a server run by a service account
if (os.environ.get("STRATA_CODER_HOME") or "").strip():
    APP_DIR = os.path.abspath(os.path.expanduser(os.environ["STRATA_CODER_HOME"].strip()))

OPENCODE_DIR = os.path.join(APP_DIR, "opencode")
OPENCODE_EXE = os.path.join(OPENCODE_DIR, "opencode.exe" if IS_WINDOWS else "opencode")
OPENCODE_CFG = os.path.join(APP_DIR, "opencode.json")
STATE_PATH = os.path.join(APP_DIR, "state.json")
SETUP_PATH = os.path.join(APP_DIR, "setup.json")
API_KEY_PATH = os.path.join(APP_DIR, "api-key")

# setup.json keys set by their own switches (-ApiKey, -NoNetwork, -ModelSource, ...): a new -Setup keeps them
PRESERVED_SETUP_KEYS = ("requireApiKey", "api_key_file", "noNetwork", "modelSource", "keepConversationSpill",
                        "requestLog", "sandboxBind")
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
INTEGRITY_PATH = os.path.join(SC_DIR, "integrity.py")
PINS_PATH = os.path.join(SC_DIR, "pins.json")
REQUEST_LOG_PATH = os.path.join(LOG_DIR, "requests.jsonl")
