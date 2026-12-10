# StrataAdapter: the EngineAdapter implementation for the Strata engine.
# The protocol lives in localcode_lib.engine (bc_engine.py is the worked
# example, same method order); this skeleton covers the seams the swapped-in
# shared modules reach - the server probes, the setup prompts, the hold
# window, the engine settings fallback. The install/config/launch and
# sandbox/offline hooks land with the entry rewiring steps (migration doc
# sections 5-8, 13-14).

import re

import sc_data
import sc_paths
import sc_sandbox
import sc_system

from localcode_lib import engine as engine_base


def _looks_like_strata_server(command):
    """Is this command line our server: the engine's server.py run with
    --engine strata? (moved here from sc_server - migration doc section 8)"""
    if not isinstance(command, str) or not command:
        return False
    return (bool(re.search(r"(?:^|[\s\"'/\\])server\.py(?:$|[\s\"'])", command))
            and bool(re.search(r"--engine(?:=|\s+)[\"']?strata\b", command)))


class StrataAdapter(engine_base.EngineAdapter):
    engine_repo = sc_data.STRATA_REPO
    pinned_version = sc_data.PINNED_STRATA

    # --- identity ----------------------------------------------------------

    def latest_engine_version(self, util_mod):
        release = util_mod.get_latest_release(self.engine_repo, timeout=10, quiet=True)
        tag = (release or {}).get("tag_name") if isinstance(release, dict) else None
        return tag if util_mod.is_safe_version(tag) else None

    # --- model table -------------------------------------------------------

    def model_table(self):
        return sc_data.VARIANTS

    def variant_tag(self, variant):
        return sc_system.variant_tag(variant)

    def trained_context(self, variant):
        return sc_data.variant_trained_context(variant)

    def default_kv(self, variant):
        return "int8"

    def default_context(self):
        return 0  # Strata's default: the engine picks its recommendation

    def default_port(self):
        return sc_data.DEFAULT_PORT

    # --- model files -------------------------------------------------------

    def variant_present(self, variant, data_dir=None, saved=None):
        return sc_system.variant_present(variant, data_dir, saved)

    def engine_settings_reader(self):
        # the shared default_model_folder falls back to the engine's last
        # data_dir through this reader (Strata's settings.json)
        from localcode_lib import util

        return lambda: util.read_json(sc_paths.STRATA_SETTINGS_PATH)

    # --- server ------------------------------------------------------------

    def health_is_ours(self, health):
        return isinstance(health, dict) and health.get("service") == "strata"

    def health_ready(self, health):
        # no opinion: the generic heuristic (loaded, or models listed) is
        # exactly strata_ready's logic
        return None

    def server_process_names(self):
        return ["python.exe", "pythonw.exe", "python3.exe"]

    def server_process_matches(self, cmdline):
        return _looks_like_strata_server(cmdline)

    def stop_servers(self, port=None):
        return sc_sandbox.stop_strata_servers(port or 0)

    # --- hardware ----------------------------------------------------------

    def smart_app_control_hint(self):
        return sc_system.SMART_APP_CONTROL_HINT

    def extra_block_watch_dirs(self):
        return [sc_system.strata_components_dir()]
