#!/usr/bin/env python3
"""strata-coder - OpenCode launch and setup utility (cross-platform port of strata-coder.ps1).

Runs identically on Windows (cmd, PowerShell, Git Bash) and Linux. Installs per-user.

Modes:
    strata-coder.py [-CheckOnly] [-Family qwen|swift|coder|unsloth|qwen4] [-Model NAME] [-Context N]
        [-Kv int8|k8v4|q4_0] [-DataDir PATH] [-Port N] [-NoLaunch] [-Update]
        [-Stop] [-Status] [-Setup] [-Isolation none|local|docker|podman|wsl]
        [-StrataIsolation none|docker|podman|wsl] [-Alias] [-NoAlias] [-NoGui]
        [-AliasShell auto|cmd|powershell|bash|zsh] [-StartOpencode|-NoOpencode]
        [-MakeOffline [-Dest PATH]] [-Tune quick|thorough] [-RotateApiKey] [-Help]
"""

import argparse
import atexit
import base64
import ctypes
import fnmatch
import glob
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

# The big data tables and embedded script texts live in this folder's
# sc_data.py; make sure it is importable even when this file itself was
# loaded by path (setup.py, status.py, and the offline reconstruct do that).
_SC_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
if _SC_SELF_DIR not in sys.path:
    sys.path.insert(0, _SC_SELF_DIR)

from sc_data import (
    VARIANTS,
    TRAINED_CONTEXT_BY_FAMILY,
    DEFAULT_TRAINED_CONTEXT,
    variant_trained_context,
    OFFLINE_RECONSTRUCT_TEXT,
    OFFLINE_DENY_COMMANDS,
    SANDBOX_APT_PACKAGES,
    SANDBOX_DOCKERFILE,
    WSL_RELAY_PY,
    WSL_NSPAWN_WRAPPER,
    WSL_LAUNCHER_SH,
    WSL_PROBE_SH,
    STRATA_SANDBOX_DOCKERFILE,
    WSL_STRATA_REVERSE_RELAY_PY,
    WSL_STRATA_LAUNCHER_SH,
)
from sc_paths import (  # noqa: E402
    IS_WINDOWS, PROJECT_DIR, APP_DIR, STRATA_SETTINGS_PATH, OPENCODE_DIR, OPENCODE_EXE, OPENCODE_CFG, STATE_PATH, SETUP_PATH, DOWNLOAD_DIR, LOG_DIR, UNPACK_DIR, RG_DIR, RG_EXE, SANDBOX_DIR, WSL_DIR, RG_ASSET_FILTER, SCRIPT_PATH, MENU_PATH,
    STATUS_PATH, API_KEY_PATH, MODEL_INTEGRITY_PATH,
)
from sc_util import (  # noqa: E402
    read_json,
    write_text_file,
    update_profile_block,
    get_int_setting,
    saved_isolation,
    saved_strata_isolation,
    default_model_folder,
    saved_setup_port,
    default_bundle_folder,
    save_state,
    run_native,
    existing_ancestor,
    http_head_size,
    sha256_of,
    asset_digest_sha256,
    _verify_sha256,
    download_file,
    _is_within_directory,
    extract_archive,
    get_downloaded_file,
    find_matching_file,
    get_latest_release,
    get_release_by_tag,
    check_repo_update,
    self_update_code,
    is_safe_version,
    sanitize_version_tag,
    install_tool_from_release,
    show_log_tail,
    SAFE_VERSION_RE,
)

from sc_server import (  # noqa: E402
    strata_health,
    strata_models,
    strata_ready,
    strata_chat_completion,
    port_in_use,
    strata_server_processes,
    _looks_like_strata_server,
    _process_command,
    _process_exists_win,
    server_port,
    wait_strata_ready,
    load_api_key,
    generate_api_key,
    save_api_key,
    api_key_headers,
    load_api_key_settings,
    save_api_key_settings,
    rotate_api_key,
    protect_private_file,
    API_KEY_ROTATE_DEFAULT_DAYS,
)

from sc_system import (  # noqa: E402
    grade_variant,
    pick_best_variant,
    spec_vram_mib,
    variants_for,
    pick_variant_default,
    get_free_gb,
    get_folder_gb,
    get_candidates,
    resolve_strata_root,
    find_strata_roots,
    variant_tag,
    variant_present,
    find_local_models,
    get_smart_app_control_state,
    get_smart_app_control_blocks,
    assert_not_blocked_by_smart_app_control,
    _ram_gb,
    _cpu_spec,
    get_system_spec,
    venv_python,
    test_strata_model_files,
    test_strata_config,
    test_strata_engine_missing,
    _read_exact,
    read_gguf_string,
    read_gguf_value,
    read_gguf_meta,
    get_gguf_arch,
    get_kv_weights_per_token,
    get_gguf_trained_context,
    get_kv_bytes,
    get_kv_cache_gb,
    get_config_arg_value,
    get_configured_context,
    model_shard_filter,
    variant_shard_prefix,
    count_matching,
    find_model_shard,
    show_ram_stability,
    path_is_under,
    SMART_APP_CONTROL_HINT,
)

from sc_sandbox import (  # noqa: E402
    stop_strata_servers,
    stop_strata_containers,
    cleanup_sandbox_containers,
    cleanup_stale_scratch,
    stop_strata_wsl,
    isolated_strata_ports,
    without_sinkhole_proxy,
    offline_permission_block,
    set_offline_proxy_sinkhole,
    clear_offline_proxy_sinkhole,
    container_ready,
    fail_no_container,
    sandbox_mount_path,
    host_gateway_arguments,
    sandbox_host_bind_args,
    sandbox_network_is_internal,
    ensure_sandbox_network,
    sandbox_image_tag,
    sandbox_opencode_version,
    stage_sandbox_binaries,
    try_load_cached_image,
    prune_old_sandbox_images,
    ensure_sandbox_image,
    sandbox_models_reachable,
    start_sandbox_relay,
    sandbox_config_content,
    run_opencode_sandbox,
    wsl_exe,
    wsl_wslpath,
    wsl_sh_escape,
    wsl_wslpath_quoted,
    wsl_admin_lines,
    wsl_run_script,
    wsl_tail,
    wsl_ready,
    fail_no_wsl,
    wsl_is_mirrored,
    ensure_wsl_packages,
    wsl_rootfs_stamp,
    ensure_wsl_rootfs,
    wsl_push_runtime_files,
    wsl_stop_relay,
    wsl_relay_active,
    wsl_start_relay,
    wsl_nspawn_base,
    wsl_models_reachable,
    wsl_write_extras,
    run_opencode_wsl,
    strata_sandbox_image_tag,
    prune_old_strata_sandbox_images,
    ensure_strata_sandbox_image,
    find_linux_strata_engine_dir,
    ensure_linux_strata_engine,
    _norm_host_path,
    _is_under_dir,
    _rel_posix_path,
    prepare_isolated_strata_config,
    start_strata_host_relay,
    start_strata_container_server,
    ensure_wsl_strata_rootfs,
    wsl_push_strata_runtime_files,
    wsl_stop_strata_relay,
    wsl_start_strata_relay,
    start_strata_wsl_server,
    CONTAINER_BACKENDS,
    SANDBOX_RESERVED_MOUNTS,
    WSL_HOST_PACKAGES,
    STRATA_CONFIG_PATH_FLAGS,
    OFFLINE_PROXY_URL,
    OFFLINE_NO_PROXY,
    SINKHOLE_PROXY_NAMES,
)

from sc_cli import (  # noqa: E402
    get_calling_shell,
    _bash_block,
    _ps_quote,
    _strip_legacy_block,
    install_scode_alias,
    _oem_encoding,
    show_help,
    load_companion,
    load_setup,
    load_status,
    _enable_dpi_awareness,
    is_available,
    spawn_detached_gui,
    session_hold_gui,
    _interactive_available,
    _encodable,
    _read_key,
    _interactive_choice,
    _legend_lines,
    prompt_choice,
    select_ordered_default,
    prompt_text,
    prompt_port,
    prompt_yes_no,
    prompt_setup_params,
    _COMPANION_MODS,
    SESSION_HOLD_ENV,
)

from sc_install import (  # noqa: E402
    install_ripgrep,
    delete_strata_engine,
    test_setup_drift,
    strata_install_dir,
    strata_setup_script,
    get_strata_version,
    install_strata_code,
    invoke_strata_setup,
    get_setup_args,
    invoke_model_tuning,
    invoke_model_setup,
)

from sc_offline import (  # noqa: E402
    stage_release_asset,
    ask_offline_selection,
    make_offline_bundle,
    build_offline_bundle,
    OFFLINE_SELECTION_ENV,
    OFFLINE_GUI_CHILD_ENV,
    BUNDLE_ZIP_NAME,
)
from sc_data import (  # noqa: E402  (constants moved in the split; re-exported)
    SANDBOX_NETWORK,
    SANDBOX_IMAGE,
    SANDBOX_IMAGE_REVISION,
    SANDBOX_CONTAINER,
    SANDBOX_HOME_VOLUME,
    SANDBOX_RELAY,
    SANDBOX_RELAY_IMAGE,
    SANDBOX_RELAY_PORT,
    STRATA_SANDBOX_IMAGE,
    STRATA_SANDBOX_IMAGE_REVISION,
    STRATA_SANDBOX_CONTAINER,
    STRATA_SANDBOX_HOST_RELAY,
    WSL_ROOTFS,
    WSL_HOME,
    WSL_RELAY_DIR,
    WSL_RELAY_UNIT,
    WSL_STRATA_UNIT,
    WSL_STRATA_RELAY_UNIT,
    WSL_STRATA_MACHINE,
    WSL_SANDBOX_USER,
    WSL_SCRIPT_DIR,
    WSL_LAUNCHER_PATH,
    WSL_STRATA_LAUNCHER_PATH,
    WSL_PROBE_PATH,
    WSL_NSPAWN_SCRIPT,
    WSL_EXTRAS_PATH,
    WSL_STRATA_NSPAWN_SCRIPT,
    WSL_STRATA_EXTRAS_PATH,
    WSL_DEBIAN_SUITE,
    WSL_DEBIAN_MIRROR,
    WSL_DISTRO_ENV,
    PINNED_STRATA,
    STRATA_REPO,
    CODER_REPO,
    CODER_VERSION,
    MIN_VRAM_MIB,
    MIN_DRIVER,
    MIN_COMPUTE_CAP,
    MTP_GB,
    MARGIN,
    LOAD_MINUTES,
    SLACK_GB,
    SETUP_MINUTES,
    KV_BYTES_PER_WEIGHT,
    COMFORTABLE_HEADROOM_GB,
    TIGHT_HEADROOM_GB,
    SSD_BUDGET_RAM_GB,
    ISOLATION_CHOICES,
    STRATA_ISOLATION_CHOICES,
    CONTAINER_ISOLATIONS,
    LOG_KEEP,
    DEFAULT_PORT,
    PORT_MIN,
    PORT_MAX,
    DEFAULT_CONTEXT_LIMIT,
    MAX_OUTPUT_LIMIT,
    MIN_OUTPUT_LIMIT,
)


import sc_console  # noqa: E402  (its helpers are re-exported below for setup.py/status.py)
from sc_console import (  # noqa: E402
    COLOR_ON, RESET, CYAN, GREEN, GRAY, YELLOW, RED, DARKGRAY, BOLD,
    GRADE_COLORS,
    _enable_virt_terminal, _console_safe, _clean_server_text, sanitize_text, _emit,
    write_step, write_ok, write_info, write_skip, write_warn, fail,
    close_session_resources, lock_file, lock_file_blocking, unlock_file,
    mouse_off_sequences, reset_terminal_mouse,
    BOX_UNI, BOX_ASC, box_glyphs, box_width, _pad, _wrap, _hrule, _vrow,
    build_box, _default_rows,
)


if IS_WINDOWS:
    import msvcrt
    import winreg
else:
    import fcntl
    import select
    import termios
    import tty

# ----------------------------------------------------------------------------------------------------
# Paths, version pins, and model definitions
# ----------------------------------------------------------------------------------------------------







SCRIPT_PATH = os.path.abspath(__file__)
MENU_PATH = os.path.join(os.path.dirname(SCRIPT_PATH), "setup.py")
STATUS_PATH = os.path.join(os.path.dirname(SCRIPT_PATH), "status.py")








# ----------------------------------------------------------------------------------------------------
# Output and error helpers
# ----------------------------------------------------------------------------------------------------
























# ----------------------------------------------------------------------------------------------------
# Generic helpers
# ----------------------------------------------------------------------------------------------------





















































































# ----------------------------------------------------------------------------------------------------
# Strata server helpers
# ----------------------------------------------------------------------------------------------------































# ----------------------------------------------------------------------------------------------------
# Setup, candidates, and system discovery
# ----------------------------------------------------------------------------------------------------























































def run_setup_menu(state):
    menu = load_setup()

    if state["no_gui"] or not is_available():
        return False

    overrides = {}

    if state["family"] or state["model"]:
        overrides["variant"] = (state["family"], state["model"])

    if state["data_dir_specified"]:
        overrides["dataDir"] = state["data_dir"]

    if state["context_specified"]:
        overrides["context"] = state["context"]

    if state["kv_specified"]:
        overrides["kv"] = state["kv"]

    if state["port_specified"]:
        overrides["port"] = state["port"]

    if state["isolation_specified"]:
        overrides["isolation"] = state["isolation"]

    if state.get("strata_isolation_specified"):
        overrides["strataIsolation"] = state["strata_isolation"]

    if state["opencode_specified"]:
        overrides["startOpencode"] = not state["no_opencode"]

    if state.get("tune"):
        overrides["tune"] = state["tune"]

    spawn_detached_gui(MENU_PATH, {menu.CHILD_ENV: json.dumps(overrides)})

    write_step("Setup window opened in the background - this command finished; press OK in the window "
               "and the install runs in its own console window")
    return True


# ----------------------------------------------------------------------------------------------------
# Offline installer bundle
# ----------------------------------------------------------------------------------------------------























































# ----------------------------------------------------------------------------------------------------
# Installation detection and setup helpers
# ----------------------------------------------------------------------------------------------------



























































# ----------------------------------------------------------------------------------------------------
# Local (host-side) isolation policies
# ----------------------------------------------------------------------------------------------------













# ----------------------------------------------------------------------------------------------------
# Container sandbox (linux image used by both the docker and the podman engine)
# ----------------------------------------------------------------------------------------------------




# ----------------------------------------------------------------------------------------------------
# Container sandbox: docker and podman speak the same CLI, so one code path drives both engines;
# a backend entry carries the exe name, a display label, how to reach host.docker.internal, and
# the startup hint shown when the engine is not up.
# ----------------------------------------------------------------------------------------------------







































# ----------------------------------------------------------------------------------------------------
# WSL sandbox: the same wall without any container engine. systemd-nspawn (a systemd component)
# runs the same Debian rootfs inside a systemd-enabled WSL 2 distro. The container is started with
# --private-network, so it has only the loopback interface: no routes, no DNS, nothing to configure
# or firewall. Its single path to the model is a unix socket directory bind-mounted into it; inside
# the container socat bridges the model port to that socket, and a python relay on the WSL host
# forwards it to the Windows Strata endpoint (WSL mirrored networking shares the Windows loopback).
# Two quirks of systemd 255 on the WSL kernel are handled here: its unified-cgroup mount probe fails
# on this kernel, so nspawn is started through a wrapper that exports
# SYSTEMD_NSPAWN_UNIFIED_HIERARCHY=1, and its short -b option swallows the container command, so
# only the long --bind= form is ever passed.
# ----------------------------------------------------------------------------------------------------

















































# ----------------------------------------------------------------------------------------------------
# Strata server isolation (Docker/Podman container and WSL systemd-nspawn sandbox)
# ----------------------------------------------------------------------------------------------------







































# ----------------------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-CheckOnly", dest="check_only", action="store_true")
    parser.add_argument("-Family", dest="family",
                       choices=["qwen", "swift", "coder", "unsloth",
                                "qwen4", "qwen4-35b-a3b"])
    parser.add_argument("-Model", dest="model")
    parser.add_argument("-Context", dest="context", type=int)
    parser.add_argument("-Kv", dest="kv", choices=["int8", "k8v4", "q4_0"])
    parser.add_argument("-DataDir", dest="data_dir")
    parser.add_argument("-Port", dest="port", type=int)
    parser.add_argument("-NoLaunch", dest="no_launch", action="store_true")
    parser.add_argument("-MakeOffline", dest="make_offline", action="store_true")
    parser.add_argument("-Dest", dest="dest")
    parser.add_argument("-StartOpencode", dest="start_opencode", action="store_true")
    parser.add_argument("-NoOpencode", dest="no_opencode", action="store_true")
    parser.add_argument("-NoAlias", dest="no_alias", action="store_true")
    parser.add_argument("-NoGui", dest="no_gui", action="store_true")
    parser.add_argument("-Tune", dest="tune", nargs="?", const="thorough",
                        choices=["quick", "thorough"])
    parser.add_argument("-Update", dest="update", action="store_true")
    parser.add_argument("-Stop", dest="stop", action="store_true")
    parser.add_argument("-Status", dest="status", action="store_true")
    parser.add_argument("-Setup", dest="setup", action="store_true")
    parser.add_argument("-RotateApiKey", dest="rotate_api_key", action="store_true")
    parser.add_argument("-Isolation", dest="isolation", choices=ISOLATION_CHOICES)
    parser.add_argument("-StrataIsolation", dest="strata_isolation", choices=STRATA_ISOLATION_CHOICES)
    parser.add_argument("-Alias", dest="alias", action="store_true")
    parser.add_argument("-AliasShell", dest="alias_shell")
    parser.add_argument("-Help", "--help", "-h", dest="help", action="store_true")

    args, unknown = parser.parse_known_args()

    if args.port is not None and not PORT_MIN <= args.port <= PORT_MAX:
        parser.error("-Port must be between %d and %d" % (PORT_MIN, PORT_MAX))

    if args.context is not None and args.context < 0:
        parser.error("-Context must be 0 (Strata's recommendation) or a positive token count")

    if args.no_opencode and args.start_opencode:
        parser.error("-StartOpencode and -NoOpencode contradict each other")

    if unknown:
        parser.error("unrecognized arguments: %s" % " ".join(unknown))

    return args


def platform_machine():
    import platform
    return platform.machine()


def _safe_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def _unescape_mount_path(raw):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw)


def first_mount_with_space(need_gb, exclude):
    if IS_WINDOWS:
        try:
            excluded_drive = os.path.splitdrive(os.path.abspath(exclude))[0].lower() if exclude else ""
            buf = ctypes.create_unicode_buffer(256)
            n = ctypes.windll.kernel32.GetLogicalDriveStringsW(255, buf)
            roots = [r for r in buf[:max(0, int(n))].split("\0") if r]
            candidates = []
            for root in roots:
                if excluded_drive and os.path.splitdrive(root)[0].lower() == excluded_drive:
                    continue
                try:
                    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 3:
                        if shutil.disk_usage(root).free >= need_gb * (1024 ** 3):
                            candidates.append(root)
                except OSError:
                    pass
            return candidates[0] if candidates else None
        except Exception:
            return None

    best = None
    excl_abs = os.path.abspath(exclude) if exclude else ""
    excl_dev = None
    if excl_abs:
        try:
            excl_dev = os.stat(existing_ancestor(excl_abs)).st_dev
        except OSError:
            excl_dev = None
    try:
        with open("/proc/mounts") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 2 or not parts[0].startswith("/dev/"):
                    continue
                if parts[0].startswith("/dev/loop"):
                    continue
                if len(parts) >= 4 and "ro" in parts[3].split(","):
                    continue
                mount = _unescape_mount_path(parts[1])
                if mount in ("/boot", "/proc", "/sys", "/dev", "/run") or mount.startswith(
                    ("/boot/", "/proc/", "/sys/", "/dev/", "/run/", "/snap/")
                ):
                    continue
                try:
                    if excl_dev is not None and os.stat(mount).st_dev == excl_dev:
                        continue
                except OSError:
                    if excl_abs and (mount == excl_abs or excl_abs.startswith(mount.rstrip("/") + "/")):
                        continue
                try:
                    if shutil.disk_usage(mount).free >= need_gb * (1024 ** 3):
                        best = mount
                        break
                except OSError:
                    pass
    except OSError:
        pass
    return best


# ----------------------------------------------------------------------------------------------------
# Model file integrity: record sha256 fingerprints of the model's GGUF shards once, then
# re-check them on later runs. A file whose size and mtime are unchanged is trusted without
# a re-hash (a multi-GB model costs nothing per run); a changed file is re-hashed and a
# mismatch stops the run before the server ever loads it.
# ----------------------------------------------------------------------------------------------------

def _model_shard_paths(variant, data_dir):
    """the GGUF shard files of the configured model found under data_dir (any depth,
    skipping symlinks and reparse points)"""
    pattern = model_shard_filter(variant["model"], False, variant_shard_prefix(variant))
    found = []

    for root_dir, dir_names, file_names in os.walk(data_dir):
        dir_names[:] = [d for d in dir_names
                        if not sc_console._is_symlink_or_reparse(os.path.join(root_dir, d))]

        for name in file_names:
            if fnmatch.fnmatch(name, pattern):
                path = os.path.join(root_dir, name)

                if os.path.isfile(path) and not sc_console._is_symlink_or_reparse(path):
                    found.append(path)

    return sorted(found)


def check_model_integrity(variant, data_dir):
    manifest = read_json(MODEL_INTEGRITY_PATH)
    recorded = manifest.get("files") if isinstance(manifest, dict) else None

    if not isinstance(recorded, dict):
        recorded = {}

    shards = _model_shard_paths(variant, data_dir)

    if not shards:
        # every file of this model is gone: drop their fingerprints (only those whose
        # paths no longer exist) so a fresh download re-baselines from a clean slate
        # instead of failing a hash comparison against the old files
        gone = [key for key in recorded if not os.path.exists(key)]
        if gone:
            for key in gone:
                recorded.pop(key, None)
            try:
                os.makedirs(APP_DIR, exist_ok=True)
                write_text_file(MODEL_INTEGRITY_PATH, json.dumps({"files": recorded}, indent=2))
            except OSError:
                pass
        return

    current = {os.path.abspath(path): path for path in shards}
    had_entries = bool(recorded)
    pruned = False

    # drop fingerprints only of files that are gone from disk. Records of files that
    # still exist but are not part of the current model (another model's shards) are
    # kept: pruning them would re-baseline them without comparison, accepting files
    # altered while their model was inactive the next time that model is selected.
    for stale in [key for key in recorded if key not in current]:
        if os.path.exists(stale):
            continue
        recorded.pop(stale, None)
        pruned = True

    to_hash = []
    trusted = 0

    for key, path in sorted(current.items()):
        entry = recorded.get(key)

        try:
            st = os.stat(path)
        except OSError:
            st = None

        if (isinstance(entry, dict) and st is not None
                and entry.get("size") == st.st_size
                and abs(float(entry.get("mtime") or 0) - st.st_mtime) < 1e-6):
            trusted += 1
            continue

        to_hash.append((key, path, entry))

    changed = False

    if to_hash:
        write_info("fingerprinting %d model file%s with sha256%s"
                   % (len(to_hash), "" if len(to_hash) == 1 else "s",
                      " (first run only; large models can take several minutes)" if not had_entries
                      else " (changed files are re-checked)"))

    last_beat = 0.0

    for count, (key, path, entry) in enumerate(to_hash, 1):
        now = time.time()
        if now - last_beat >= 5:
            last_beat = now
            write_info("  hashed %d of %d files" % (count - 1, len(to_hash)))

        try:
            digest = sha256_of(path)
        except OSError as exc:
            write_warn("could not fingerprint the model file %s (%s)" % (path, exc))
            continue

        if isinstance(entry, dict) and entry.get("sha256") and entry["sha256"] != digest:
            fail("the model file %s does not match the sha256 fingerprint recorded when it "
                 "was downloaded; it may be corrupted or altered." % path,
                 "Delete the file and run again to download it afresh.")

        try:
            st = os.stat(path)
        except OSError:
            st = None

        recorded[key] = {"size": st.st_size if st else 0,
                         "mtime": st.st_mtime if st else 0,
                         "sha256": digest}
        changed = True

    if not had_entries:
        write_ok("recorded sha256 fingerprints of %d model files in %s"
                 % (len(recorded), MODEL_INTEGRITY_PATH))
    elif not to_hash:
        write_ok("model files match their recorded sha256 fingerprints (%d files)" % trusted)
    else:
        write_ok("model files re-verified: sha256 fingerprints match (%d files)" % len(shards))

    if changed or pruned or len(recorded) != len(current):
        try:
            os.makedirs(APP_DIR, exist_ok=True)
            write_text_file(MODEL_INTEGRITY_PATH, json.dumps({"files": recorded}, indent=2))
        except OSError as exc:
            write_warn("could not save the model fingerprints (%s)" % exc)


# ----------------------------------------------------------------------------------------------------
# Incident bundle: on an unexpected failure, save the context needed to investigate what
# ran, with the API key redacted so the bundle itself never carries the secret
# ----------------------------------------------------------------------------------------------------

def write_incident_bundle(reason):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)

        path = os.path.join(LOG_DIR, "incident-%s.log" % time.strftime("%Y%m%d-%H%M%S"))
        api_key = load_api_key()

        lines = ["strata-coder incident bundle",
                 "reason: %s" % reason,
                 "time: %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                 "version: %s" % CODER_VERSION,
                 "project: %s" % PROJECT_DIR,
                 ""]

        state_json = read_json(STATE_PATH)

        if isinstance(state_json, dict):
            lines.append("state:")

            for key in sorted(state_json):
                lines.append("  %s: %s" % (key, state_json[key]))

            lines.append("")

        transcript = getattr(sc_console, "TRANSCRIPT_PATH", None)

        if transcript:
            lines.append("run log: %s" % transcript)
            lines.append("")

        for name in ("server.log", "server.prev.log"):
            log_path = os.path.join(LOG_DIR, name)

            if not os.path.isfile(log_path):
                continue

            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                    tail = handle.readlines()[-200:]
            except OSError:
                continue

            lines.append("--- %s (last %d lines) ---" % (name, len(tail)))

            for line in tail:
                if api_key and api_key in line:
                    line = line.replace(api_key, "[redacted]")

                line = re.sub(r"STRATA_API_KEY=[0-9a-fA-F]+", "STRATA_API_KEY=[redacted]", line)
                lines.append(line.rstrip("\n"))

            lines.append("")

        write_text_file(path, "\n".join(lines) + "\n")

        return path
    except Exception:
        return None


def main():
    if os.environ.get(SESSION_HOLD_ENV):
        session_hold_gui()
        sys.exit(0)

    args = parse_args()

    state = {
        "family": args.family or "",
        "model": args.model or "",
        "context": args.context if args.context is not None else 0,
        "kv": args.kv or "",
        "data_dir": args.data_dir or "",
        "port": args.port if args.port is not None else DEFAULT_PORT,
        "isolation": args.isolation or "",
        "isolation_specified": args.isolation is not None,
        "strata_isolation": args.strata_isolation or "",
        "strata_isolation_specified": args.strata_isolation is not None,
        "context_specified": args.context is not None,
        "kv_specified": args.kv is not None,
        "data_dir_specified": args.data_dir is not None,
        "port_specified": args.port is not None,
        "no_launch": args.no_launch,
        "no_opencode": args.no_opencode,
        "opencode_specified": args.no_opencode or args.start_opencode,
        "make_offline": args.make_offline,
        "dest": args.dest or "",
        "no_alias": args.no_alias,
        "no_gui": args.no_gui,
        "tune": args.tune or "",
        "update": args.update,
        "check_only": args.check_only,
        "setup": args.setup,
        "rotate_api_key": args.rotate_api_key,
    }

    if state["isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: scode -Setup -Isolation docker")

    if state["strata_isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL Strata isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: scode -Setup -StrataIsolation docker")

    # True only when this run started the Strata server itself: an adopted server
    # (already running when scode launched) belongs to whoever started it and must
    # survive this run's exit; a self-started one must not leak when the run ends.
    server_started_by_this_run = False

    try:
        if args.help:
            show_help()
            sys.exit(0)

        if args.alias:
            target = (args.alias_shell or "").strip().lower() or "auto"

            shell = {
                "auto": None,
                "cmd": "cmd",
                "powershell": "powershell",
                "ps": "powershell",
                "pwsh": "powershell",
                "bash": "bash",
                "git-bash": "bash",
                "gitbash": "bash",
                "zsh": "zsh",
            }.get(target)

            if target == "auto":
                shell = get_calling_shell()
            elif shell is None:
                fail("unknown alias target '%s'" % args.alias_shell,
                     "Valid targets: cmd, powershell, bash, zsh.")

            if shell in ("cmd", "powershell") and not IS_WINDOWS:
                fail("the '%s' alias target is only available on Windows." % shell,
                     "Use bash or zsh on this system.")

            alias_ok, alias_reason = install_scode_alias(shell)
            if not alias_ok:
                fail("could not add the scode shortcut (%s)" % alias_reason)
            sys.exit(0)

        if args.stop:
            write_step("Stopping the Strata server")

            if stop_strata_servers() == 0:
                write_skip("no Strata server process was found")

            # best effort: a WSL relay left behind by an interrupted sandbox session
            stop_wsl = wsl_exe()
            stop_distro = (os.environ.get(WSL_DISTRO_ENV) or "").strip()
            if stop_distro and (
                stop_distro.startswith("-")
                or any(ch < " " or ch == "\x7f" for ch in stop_distro)
            ):
                stop_distro = ""

            if stop_wsl:
                try:
                    subprocess.run([stop_wsl] + (["-d", stop_distro] if stop_distro else []) +
                                   ["-u", "root", "--", "systemctl", "stop",
                                    WSL_RELAY_UNIT, WSL_STRATA_RELAY_UNIT, WSL_STRATA_UNIT],
                                   capture_output=True, text=True, errors="replace", timeout=60)
                except Exception:
                    pass

            # a sandboxed OpenCode container or relay orphaned by a crashed session
            # would otherwise block every later sandboxed run with no way out
            cleanup_sandbox_containers()

            sys.exit(0)

        if args.status:
            port = args.port if args.port is not None else saved_setup_port()
            load_status().run_status(sys.modules[__name__], port, args.no_gui)
            sys.exit(0)

        # --------------------------------------------------------------------------------------------
        # Transcript
        # --------------------------------------------------------------------------------------------

        try:
            os.makedirs(LOG_DIR, exist_ok=True)

            logs = sorted(
                glob.glob(os.path.join(glob.escape(LOG_DIR), "run-*.log")),
                key=_safe_mtime,
                reverse=True,
            )
            for stale in logs[LOG_KEEP - 1:]:
                try:
                    os.remove(stale)
                except OSError:
                    pass

            sc_console.open_transcript(os.path.join(
                LOG_DIR, "run-%s.log" % time.strftime("%Y%m%d-%H%M%S")))
        except Exception as exc:
            write_warn("run logging is off: could not create the log (%s)" % exc)

        # --------------------------------------------------------------------------------------------
        # Offline installer bundle
        # --------------------------------------------------------------------------------------------

        if args.make_offline:
            make_offline_bundle(state)
            close_session_resources()
            sys.exit(0)

        # --------------------------------------------------------------------------------------------
        # Hardware check
        # --------------------------------------------------------------------------------------------

        write_step("Checking this PC")

        spec = get_system_spec()

        write_info("OS:   %s" % spec["os"])

        avx2_text = ("unknown" if spec["avx2"] is None
                     else "yes" if spec["avx2"] else "no")
        write_info("CPU:  %s (%s cores, AVX2: %s)" % (spec["cpu"], spec["cores"], avx2_text))
        write_info("RAM:  %s GB" % spec["ram_gb"])

        if spec["gpu"]:
            write_info("GPU:  %s, %.1f GB VRAM, driver %s, compute %s"
                       % (spec["gpu"]["name"], spec["gpu"]["vram_mib"] / 1024,
                          spec["gpu"]["driver"], spec["gpu"]["compute_cap"]))
        else:
            write_info("GPU:  %s (no NVIDIA GPU found)" % ", ".join(spec["other_gpus"]))

        cannot_run = "this PC cannot run any configured Qwen3.8-Flash-Next variant properly"

        if IS_WINDOWS:
            if sys.getwindowsversion().major < 10:
                fail("%s: Windows 10 or Windows 11 is required." % cannot_run)
        elif platform_machine() != "x86_64":
            fail("%s: this script supports x86_64 Linux only." % cannot_run)

        if not spec["gpu"]:
            fail("%s: an NVIDIA GPU with at least 12 GB VRAM is required." % cannot_run,
                 "This script supports NVIDIA GPUs only.")

        if spec["gpu"]["vram_mib"] < MIN_VRAM_MIB:
            fail("%s: the GPU has %.1f GB VRAM; at least 12 GB is required."
                 % (cannot_run, spec["gpu"]["vram_mib"] / 1024))

        driver_major = get_int_setting(str(spec["gpu"]["driver"]).split(".")[0], 0)

        if driver_major < MIN_DRIVER:
            fail("NVIDIA driver %s is too old; Strata requires driver %d or newer."
                 % (spec["gpu"]["driver"], MIN_DRIVER),
                 "Update the NVIDIA driver and run this script again.")

        if spec["gpu"]["compute_cap"] < MIN_COMPUTE_CAP:
            fail("%s: the GPU is older than the supported RTX 20-series baseline." % cannot_run,
                 "This script requires compute capability 7.5 or newer.")

        if spec["avx2"] is False:
            write_warn("this CPU has no AVX2 support; Strata may run slowly")

        smart_app_control = get_smart_app_control_state()

        if smart_app_control == "on":
            fail("Windows Smart App Control is on and will stop the Strata server from starting.",
                 SMART_APP_CONTROL_HINT)

        if smart_app_control == "evaluation":
            write_warn("Smart App Control is in evaluation mode; if Windows switches it on, "
                       "it will block Strata's unsigned engine")

        run_started = time.time()

        # --------------------------------------------------------------------------------------------
        # Saved setup settings
        # --------------------------------------------------------------------------------------------

        saved_setup = read_json(SETUP_PATH)
        if not isinstance(saved_setup, dict):
            saved_setup = None

        if state["setup"] and not state["check_only"]:
            if run_setup_menu(state):
                close_session_resources()
                sys.exit(0)

            saved_setup = prompt_setup_params(spec, state)
            if not isinstance(saved_setup, dict):
                saved_setup = None
        elif state["setup"]:
            write_warn("the -Setup menu was skipped because -CheckOnly changes nothing")

        family_filter = state["family"]
        model_filter = state["model"]

        if saved_setup:
            if not family_filter and isinstance(saved_setup.get("family"), str) and saved_setup["family"].strip():
                family_filter = saved_setup["family"].strip()

            if not model_filter and isinstance(saved_setup.get("model"), str) and saved_setup["model"].strip():
                model_filter = saved_setup["model"].strip()

            if not state["context_specified"]:
                saved_ctx = get_int_setting(saved_setup.get("context"), state["context"])
                if saved_ctx >= 0:
                    state["context"] = saved_ctx

            if not state["kv_specified"] and saved_setup.get("kv"):
                saved_kv = str(saved_setup["kv"]).strip()
                if saved_kv in ("int8", "k8v4", "q4_0"):
                    state["kv"] = saved_kv

            if not state["data_dir_specified"] and isinstance(saved_setup.get("dataDir"), str) and saved_setup["dataDir"].strip():
                state["data_dir"] = saved_setup["dataDir"].strip()

            if not state["port_specified"]:
                saved_port = get_int_setting(saved_setup.get("port"), 0)

                if PORT_MIN <= saved_port <= PORT_MAX:
                    state["port"] = saved_port

            if not state["isolation_specified"]:
                state["isolation"] = saved_isolation(saved_setup)

            if not state["strata_isolation_specified"]:
                state["strata_isolation"] = saved_strata_isolation(saved_setup)

            if not state["opencode_specified"] and saved_setup.get("startOpencode") is False:
                state["no_opencode"] = True

        isolation = state["isolation"] or "none"
        strata_isolation = state["strata_isolation"] or "none"

        if isolation == "wsl" and not IS_WINDOWS:
            fail("the WSL isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
                 "For the same wall on this system use docker or podman: scode -Setup -Isolation docker")

        if strata_isolation == "wsl" and not IS_WINDOWS:
            fail("the WSL Strata isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
                 "For the same wall on this system use docker or podman: scode -Setup -StrataIsolation docker")

        local_guard = isolation == "local"
        container_backend = isolation if isolation in CONTAINER_ISOLATIONS else None
        wsl_active = isolation == "wsl"

        strata_container_backend = (
            strata_isolation if strata_isolation in CONTAINER_ISOLATIONS else None
        )
        strata_wsl_active = strata_isolation == "wsl"

        opencode_off = state["no_opencode"]

        if opencode_off:
            if isolation != "none":
                write_warn("OpenCode isolation is ignored while Start OpenCode is off: nothing OpenCode-related runs")

            isolation = "none"
            local_guard = False
            container_backend = None
            wsl_active = False

        candidates = get_candidates(family_filter, model_filter)

        variant = pick_best_variant(candidates, spec["ram_gb"], spec_vram_mib(spec))

        family_specified = args.family is not None
        model_specified = args.model is not None

        if not variant and not (family_specified or model_specified):
            variant = pick_best_variant(VARIANTS, spec["ram_gb"], spec_vram_mib(spec))

            if variant:
                write_warn("the saved variant no longer fits this PC's RAM; switching to %s"
                           % variant["title"])

        if not variant:
            smallest = min(candidates or VARIANTS, key=lambda v: v["min_ram_gb"]) \
                if (family_specified or model_specified) else min(VARIANTS, key=lambda v: v["min_ram_gb"])

            message = ("%s/%s needs about %d GB RAM; this PC has %s GB."
                       % (smallest["family"], smallest["model"], smallest["min_ram_gb"] + 2,
                          spec["ram_gb"]))

            if family_specified or model_specified:
                fail("the requested variant will not run properly here: %s" % message,
                     "Run without -Family or -Model to select a fitting variant automatically.")

            fail("%s: %s" % (cannot_run, message))

        tag = variant["model"] if variant["family"] == "qwen" else "%s-%s" % (variant["family"], variant["model"])
        tag = tag.lower()

        write_ok("chosen: %s" % variant["title"])

        grade, note = grade_variant(variant, spec["ram_gb"], spec_vram_mib(spec))

        if grade == "yellow":
            write_warn("%s on this PC: %s" % (variant["model"], note))

        # --------------------------------------------------------------------------------------------
        # Setup mutex
        # --------------------------------------------------------------------------------------------

        if not state["check_only"]:
            lock_path = os.path.join(APP_DIR, ".setup.lock")
            os.makedirs(APP_DIR, exist_ok=True)

            try:
                sc_console.SETUP_LOCK = sc_console.lock_file(lock_path)
            except OSError:
                write_step("Another strata-coder setup is running; waiting for it to finish")
                sc_console.SETUP_LOCK = sc_console.lock_file_blocking(lock_path)

        # --------------------------------------------------------------------------------------------
        # Existing Strata and OpenCode installations
        # --------------------------------------------------------------------------------------------

        write_step("Looking for existing installations")

        strata_settings = read_json(STRATA_SETTINGS_PATH)
        if not isinstance(strata_settings, dict):
            strata_settings = None
        state_json = read_json(STATE_PATH)
        if not isinstance(state_json, dict):
            state_json = None

        roots = []

        if state_json and isinstance(state_json.get("StrataRoot"), str) and state_json["StrataRoot"]:
            roots.append(state_json["StrataRoot"])

        if os.path.isdir(APP_DIR):
            strata_dirs = [d for d in glob.glob(os.path.join(glob.escape(APP_DIR), "strata*"))
                           if os.path.isdir(d) and d != UNPACK_DIR]
            strata_dirs.sort(key=_safe_mtime, reverse=True)
            roots.extend(strata_dirs)

        if strata_settings and isinstance(strata_settings.get("installs"), list):
            roots.extend(p for p in strata_settings["installs"] if isinstance(p, str) and p)

        seen = set()
        resolved_roots = []
        for raw_root in roots:
            resolved = resolve_strata_root(raw_root)
            if resolved and resolved not in seen:
                seen.add(resolved)
                resolved_roots.append(resolved)
        roots = resolved_roots

        strata_root = next((r for r in roots if test_strata_config(r, tag)), None)

        model_ready = bool(strata_root)

        if not strata_root and roots:
            strata_root = roots[0]

        strata_present = bool(strata_root)
        strata_version = get_strata_version(strata_root, state_json) if strata_present else None

        if strata_present:
            write_ok("Strata %s: %s" % (strata_version, strata_root))
        else:
            write_info("Strata: not installed")

        if model_ready:
            write_ok("model %s is configured" % tag)
        else:
            write_info("model %s is not configured" % tag)

        strata_target = None

        if not strata_present:
            strata_target = PINNED_STRATA
        elif state["update"]:
            latest_release = get_latest_release(STRATA_REPO)

            if not latest_release:
                write_warn("skipping the Strata update check; continuing with the installed version")
            elif not is_safe_version(latest_release.get("tag_name")):
                write_warn("skipping the Strata update check; the release tag '%s' is not a safe "
                           "version string" % latest_release.get("tag_name"))
            elif latest_release.get("tag_name") != strata_version:
                strata_target = latest_release["tag_name"]
                write_info("Strata update available: %s -> %s" % (strata_version, strata_target))
            else:
                write_ok("Strata is up to date (%s)" % latest_release["tag_name"])
        elif not state["check_only"]:
            newest_strata = check_repo_update(STRATA_REPO, strata_version, "strata")

            if newest_strata:
                write_info("Strata %s is available (%s installed); run strata-coder -Update "
                           "to upgrade" % (newest_strata, strata_version))

        if not state["check_only"]:
            newest_coder = check_repo_update(CODER_REPO, CODER_VERSION, "coder")

            if newest_coder:
                if state["update"] and not os.environ.get("STRATA_CODER_SELF_UPDATED"):
                    write_info("strata-coder update available: %s -> %s"
                               % (CODER_VERSION, newest_coder))
                    write_step("Updating strata-coder itself")

                    if self_update_code(newest_coder):
                        write_ok("strata-coder updated to %s; restarting the run on the new "
                                 "code" % newest_coder)
                        close_session_resources()
                        child_env = dict(os.environ)
                        child_env["STRATA_CODER_SELF_UPDATED"] = "1"
                        proc = subprocess.run([sys.executable, SCRIPT_PATH] + sys.argv[1:],
                                              env=child_env)
                        sys.exit(proc.returncode)
                elif not state["update"]:
                    write_info("strata-coder %s is available (%s installed); run strata-coder "
                               "-Update to upgrade" % (newest_coder, CODER_VERSION))

        open_code_present = False
        open_code_version = None

        if not opencode_off and os.path.isfile(OPENCODE_EXE):
            rc, version_output = run_native(OPENCODE_EXE, ["--version"], timeout=30)

            if rc == 0:
                open_code_present = True
                open_code_version = (version_output[0] if version_output else "").strip()

        if open_code_present:
            write_ok("OpenCode %s" % open_code_version)
        elif opencode_off:
            write_info("OpenCode: off (not checked or installed; tick Start OpenCode in the setup "
                       "menu to use it)")
        else:
            write_info("OpenCode: not installed (target: %s)" % OPENCODE_DIR)

        open_code_release = None

        if open_code_present and state["update"]:
            open_code_release = get_latest_release("anomalyco/opencode")

            if not open_code_release:
                write_warn("skipping the OpenCode update check; continuing with the installed version")
            elif not is_safe_version(open_code_release.get("tag_name")):
                write_warn("skipping the OpenCode update check; the release tag '%s' is not a safe "
                           "version string" % open_code_release.get("tag_name"))
                open_code_release = None
            elif str(open_code_release.get("tag_name", "")).lstrip("v") == \
                    (open_code_version or "").strip().lstrip("v"):
                write_ok("OpenCode is up to date")
                open_code_release = None
            else:
                write_info("OpenCode update available: %s -> %s"
                           % (open_code_version, open_code_release.get("tag_name")))

        rg_present = os.path.isfile(RG_EXE)
        rg_release = None

        if rg_present:
            write_ok("ripgrep installed (%s)" % RG_DIR)

            if state["update"]:
                rg_release = get_latest_release("BurntSushi/ripgrep")

                if not rg_release:
                    write_warn("skipping the ripgrep update check; continuing with the installed version")
                elif not is_safe_version(rg_release.get("tag_name")):
                    write_warn("skipping the ripgrep update check; the release tag '%s' is not a safe "
                               "version string" % rg_release.get("tag_name"))
                    rg_release = None
                elif str(rg_release.get("tag_name", "")).lstrip("v") == \
                        str((state_json or {}).get("RipgrepVersion") or "").strip().lstrip("v"):
                    write_ok("ripgrep is up to date")
                    rg_release = None
                else:
                    write_info("ripgrep update available: %s -> %s"
                               % ((state_json or {}).get("RipgrepVersion"), rg_release.get("tag_name")))
        else:
            write_info("ripgrep: not installed (target: %s)" % RG_DIR)

        server_running = False
        stopped_for_tune = False
        port = state["port"]
        health = strata_health(port)

        if health:
            server_running = True
            write_ok("a Strata server is running on port %d (%s)"
                     % (port, _clean_server_text(health.get("model"))))
        else:
            processes = strata_server_processes()
            existing_server = processes[0] if processes else None
            iso_ports = isolated_strata_ports() if not existing_server else []

            if existing_server or iso_ports:
                server_running = True
                other_port = server_port(existing_server) if existing_server else iso_ports[0]

                if other_port != port:
                    if state["port_specified"]:
                        fail("a Strata server is already running on port %d, but port %d was requested."
                             % (other_port, port),
                             "Stop it with -Stop first, or run without -Port to use the running server.")

                    write_warn("a Strata server is already running on port %d; using it" % other_port)
                    port = other_port
                else:
                    write_info("a Strata server is starting on port %d" % port)
            elif port_in_use(port):
                fail("port %d is already in use by a process other than Strata." % port,
                     "Stop that process or run this script again with -Port <another-port>.")

        # --------------------------------------------------------------------------------------------
        # Disk-space validation
        # --------------------------------------------------------------------------------------------

        write_step("Checking disk space")

        known_data_dir = None

        if (strata_settings and isinstance(strata_settings.get("data_dir"), str)
                and strata_settings["data_dir"] and os.path.exists(strata_settings["data_dir"])):
            known_data_dir = strata_settings["data_dir"]

        if state["data_dir"]:
            data_dir = os.path.abspath(os.path.expanduser(state["data_dir"]))
        elif known_data_dir:
            data_dir = known_data_dir
            write_info("using the model folder previously used by Strata")
        else:
            data_dir = os.path.join(os.path.expanduser("~"), "ai-models", "models")

        gguf_dir = None

        if not model_ready:
            shard_filter = model_shard_filter(variant["model"], True, variant_shard_prefix(variant))
            any_shard_filter = model_shard_filter(variant["model"], False, variant_shard_prefix(variant))

            if os.environ.get("HF_HUB_CACHE"):
                hf_hub = os.environ["HF_HUB_CACHE"]
            elif os.environ.get("HF_HOME"):
                hf_hub = os.path.join(os.environ["HF_HOME"], "hub")
            else:
                hf_hub = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")

            repo_dir = os.path.join(hf_hub, "models--" + variant["repo"].replace("/", "--"))
            snapshots_dir = os.path.join(repo_dir, "snapshots")

            if os.path.isdir(snapshots_dir):
                try:
                    snap_names = sorted(os.listdir(snapshots_dir))
                except OSError:
                    snap_names = []
                for snap_name in snap_names:
                    snap = os.path.join(snapshots_dir, snap_name)
                    for candidate in (snap, os.path.join(snap, variant["model"])):
                        if (count_matching(candidate, shard_filter) >= 1
                                and count_matching(candidate, any_shard_filter) >= 2):
                            gguf_dir = candidate
                            break
                    if gguf_dir:
                        break

            if not gguf_dir and os.path.isdir(data_dir):
                first_shard = find_model_shard(data_dir, shard_filter)

                if first_shard and count_matching(os.path.dirname(first_shard), any_shard_filter) >= 2:
                    gguf_dir = os.path.dirname(first_shard)

            if gguf_dir:
                write_ok("model files already downloaded: %s" % gguf_dir)

        need_gb = 0

        if not model_ready:
            download_gb = 0 if gguf_dir else variant["download_gb"]

            full_requirement = (download_gb + variant.get("mtp_gb", MTP_GB)
                                + variant["arena_gb"] + SLACK_GB) * MARGIN

            existing_gb = get_folder_gb(data_dir)

            need_gb = max(round(full_requirement - existing_gb, 1), 2)

            if existing_gb > 0:
                write_info("%s GB already exists in %s" % (existing_gb, data_dir))

        free_gb = get_free_gb(data_dir)

        tools_need_gb = 0

        if strata_target or not model_ready:
            tools_need_gb += 3

        if not opencode_off and (not open_code_present or open_code_release):
            tools_need_gb += 1

        if IS_WINDOWS:
            same_drive = (os.path.splitdrive(data_dir)[0].lower()
                          == os.path.splitdrive(APP_DIR)[0].lower())
        else:
            try:
                same_drive = (os.stat(existing_ancestor(data_dir)).st_dev
                              == os.stat(existing_ancestor(APP_DIR)).st_dev)
            except OSError:
                same_drive = True

        tools_free_gb = get_free_gb(APP_DIR)

        if same_drive:
            need_gb += tools_need_gb

        write_info("model folder: %s (%s GB free; %s GB required)" % (data_dir, free_gb, need_gb))

        if free_gb < need_gb:
            alternate = first_mount_with_space(need_gb, data_dir)

            if alternate:
                hint = "Run again with -DataDir %s" % os.path.join(alternate, "ai-models", "models")
            else:
                hint = "Free disk space. No fixed local drive has %s GB free." % need_gb

            fail("not enough free disk space: %s GB required in %s; %s GB available."
                 % (need_gb, data_dir, free_gb), hint)

        if not same_drive and tools_free_gb < tools_need_gb:
            fail("not enough disk space for tools in %s: %d GB required; %s GB available."
                 % (APP_DIR, tools_need_gb, tools_free_gb))

        write_ok("enough disk space")

        if state["check_only"]:
            write_step("Check only: no changes were made")

            if not strata_present:
                strata_line = "would be installed (%s)" % PINNED_STRATA
            elif strata_target:
                strata_line = "would be updated to %s" % strata_target
            else:
                strata_line = "installed (%s)" % strata_version

            if model_ready:
                model_line = ("ready (would be tuned: %s)" % state["tune"]) if state["tune"] else "ready"
            elif gguf_dir:
                model_line = "would be configured from existing GGUF files"
            else:
                model_line = "would be downloaded (about %s GB)" % variant["download_gb"]

            if opencode_off:
                opencode_line = "off (Start OpenCode unchecked; not checked or installed)"
            elif open_code_release:
                opencode_line = "would be updated to %s" % open_code_release["tag_name"]
            elif open_code_present:
                opencode_line = "installed"
            else:
                opencode_line = "would be installed"

            if rg_release:
                rg_line = "would be updated to %s" % rg_release["tag_name"]
            elif rg_present:
                rg_line = "installed"
            else:
                rg_line = "would be installed"

            server_line = ("running on port %d" % port) if server_running \
                else ("would be started on port %d" % port)

            write_info("Strata:   %s" % strata_line)
            write_info("Model:    %s" % model_line)
            write_info("OpenCode: %s" % opencode_line)
            write_info("ripgrep:  %s" % rg_line)
            write_info("Server:   %s" % server_line)
            write_info("Project:  %s" % PROJECT_DIR)

            close_session_resources()
            sys.exit(0)

        os.makedirs(APP_DIR, exist_ok=True)

        # key-bearing scratch files from a hard-killed session must not persist
        cleanup_stale_scratch()

        # --------------------------------------------------------------------------------------------
        # Strata installation
        # --------------------------------------------------------------------------------------------

        if strata_target:
            is_update = strata_present

            write_step("Updating Strata %s -> %s" % (strata_version, strata_target) if is_update
                       else "Installing Strata %s" % strata_target)

            old_root = strata_root
            new_root = install_strata_code(strata_target)

            write_ok("Strata %s unpacked in %s" % (strata_target, new_root))

            if is_update:
                stopped_server_for_update = False
                if server_running:
                    write_info("stopping the running server so the updated version can take over")
                    stop_strata_servers(port)
                    server_running = False
                    stopped_server_for_update = True

                # a runner version update re-baselines the same way a fresh install
                # does, so it only needs the quick pass
                exit_code, configured = invoke_model_setup(
                    new_root, variant, data_dir, port, state["context"], state["kv"], gguf_dir, tag,
                    state["tune"] or "quick")

                if not configured:
                    shutil.rmtree(strata_install_dir(new_root), ignore_errors=True)

                    assert_not_blocked_by_smart_app_control(run_started)

                    fail("Strata %s setup did not finish successfully (exit code %d)."
                         % (strata_target, exit_code),
                         "The previous version remains installed. Run without -Update to use it."
                         + (" The server that was running was stopped by the update; "
                            "run scode to start the previous version again."
                            if stopped_server_for_update else ""))

                strata_root = new_root
                model_ready = True

                save_state({
                    "StrataRoot": strata_root,
                    "StrataVersion": strata_target,
                    "Model": tag,
                    "DataDir": data_dir,
                })

                old_install_dir = strata_install_dir(old_root)
                new_install_dir = strata_install_dir(new_root)

                if (old_install_dir and _is_under_dir(old_install_dir, APP_DIR)
                        and _norm_host_path(old_install_dir) != _norm_host_path(APP_DIR)
                        and _norm_host_path(old_install_dir) != _norm_host_path(new_install_dir)):
                    try:
                        shutil.rmtree(old_install_dir)
                        write_ok("removed prior Strata version: %s" % old_install_dir)
                    except OSError as exc:
                        write_warn("could not remove old Strata folder %s (%s)" % (old_install_dir, exc))

                write_ok("Strata updated to %s" % strata_target)
            else:
                strata_root = new_root

                save_state({
                    "StrataRoot": strata_root,
                    "StrataVersion": strata_target,
                })
        else:
            write_skip("Strata already installed")

        # --------------------------------------------------------------------------------------------
        # Model configuration
        # --------------------------------------------------------------------------------------------

        config_drift = False

        if model_ready:
            config_drift = test_setup_drift(
                strata_root, tag, state["context"], state["kv"], data_dir)

            if config_drift:
                write_info("the setup settings differ from the configured model; reconfiguring")

        if not model_ready or config_drift:
            reconfigure = config_drift and model_ready

            if reconfigure:
                write_step("Reconfiguring %s with the new settings" % variant["title"])

                if server_running:
                    write_info("stopping the running server so the new settings take effect")
                    stop_strata_servers(port)
                    server_running = False
            else:
                write_step("Setting up %s" % variant["title"])

            if not reconfigure:
                if gguf_dir:
                    write_info("reusing the GGUF files already on disk in %s; no model download" % gguf_dir)
                else:
                    write_info("this may download about %d GB and can take a long time"
                               % round(variant["download_gb"]))
                write_info("If interrupted, run the script again; supported downloads resume.")

            if not model_ready and strata_root and test_strata_engine_missing(strata_root, tag):
                write_warn("the model is configured but its engine file is missing "
                           "(the setup window's Delete Strata engine button removed it)")
                write_info("Strata re-creates the engine during setup, so this run needs network access")

            # a model swap on an already-installed runner re-routes the new expert
            # counts, sizes and quants across the memory tiers and PCIe bus, so it
            # earns the thorough sweep; a fresh install or a settings-only change
            # just re-establishes the baseline and only needs the quick pass
            tune = state["tune"] or ("thorough" if (strata_present and not strata_target
                                                    and not model_ready and not config_drift)
                                     else "quick")

            exit_code, configured = invoke_model_setup(
                strata_root, variant, data_dir, port, state["context"], state["kv"], gguf_dir, tag,
                tune)

            if not configured:
                assert_not_blocked_by_smart_app_control(run_started)

                fail("Strata model setup did not finish successfully (exit code %d)." % exit_code,
                     "Review the setup output, correct the reported issue, and run the script again.")

            model_ready = True

            save_state({
                "StrataRoot": strata_root,
                "Model": tag,
                "DataDir": data_dir,
            })

            write_ok("model %s is configured" % tag)
        elif state["tune"]:
            write_step("Tuning %s (%s)" % (variant["title"], state["tune"]))

            if server_running:
                write_info("stopping the running server so tuning can use the GPU")
                stop_strata_servers(port)
                server_running = False
                stopped_for_tune = True

            if invoke_model_tuning(
                    strata_root, os.path.join(strata_root, "strata-%s.json" % tag), state["tune"]):
                write_ok("model %s tuned (%s)" % (tag, state["tune"]))
            else:
                write_warn("the tuning did not finish; the model runs with its standard settings")

            save_state({
                "StrataRoot": strata_root,
                "Model": tag,
                "DataDir": data_dir,
            })
        else:
            write_skip("model already configured")

            if server_running:
                target_cfg = read_json(os.path.join(strata_root, "strata-%s.json" % tag))
                if not isinstance(target_cfg, dict):
                    target_cfg = {}
                expected_model = str(target_cfg.get("model_name") or "").strip()
                running_health = health or strata_health(port)
                running_model = _clean_server_text((running_health or {}).get("model")).strip()

                if expected_model and running_model and running_model != expected_model:
                    write_info("stopping the running server (%s) so %s can start"
                               % (running_model, expected_model))
                    stop_strata_servers(port)
                    server_running = False

            if (state_json or {}).get("Model") != tag or (state_json or {}).get("StrataRoot") != strata_root:
                save_state({
                    "StrataRoot": strata_root,
                    "Model": tag,
                    "DataDir": data_dir,
                })

        # --------------------------------------------------------------------------------------------
        # OpenCode installation
        # --------------------------------------------------------------------------------------------

        if opencode_off:
            write_skip("OpenCode not installed (Start OpenCode is off)")
        elif not open_code_present or open_code_release:
            write_step("Updating OpenCode" if open_code_release else "Installing OpenCode")

            release = open_code_release or get_latest_release("anomalyco/opencode")

            if not isinstance(release, dict):
                fail("could not contact GitHub for the OpenCode release.",
                     "Check network access and run the script again.")

            release_tag = release.get("tag_name")
            if not is_safe_version(release_tag):
                fail("the OpenCode release tag '%s' is not a safe version string."
                     % _clean_server_text(release_tag))

            if spec["avx2"] is False:
                asset_name = "opencode-windows-x64-baseline.zip" if IS_WINDOWS \
                    else "opencode-linux-x64-baseline.tar.gz"
            else:
                asset_name = "opencode-windows-x64.zip" if IS_WINDOWS \
                    else "opencode-linux-x64.tar.gz"

            assets = release.get("assets") if isinstance(release.get("assets"), list) else []
            asset = next(
                (a for a in assets if isinstance(a, dict) and a.get("name") == asset_name
                 and isinstance(a.get("browser_download_url"), str)),
                None,
            )

            if not asset:
                fail("OpenCode release %s does not contain %s."
                     % (release_tag, asset_name))

            zip_path = os.path.join(DOWNLOAD_DIR, asset_name)
            stage = os.path.join(APP_DIR, "opencode-unpack")

            try:
                staged_exe = get_downloaded_file(
                    asset["browser_download_url"], zip_path, stage,
                    "opencode.exe" if IS_WINDOWS else "opencode",
                    asset_digest_sha256(asset))
            except Exception as exc:
                fail("the OpenCode archive could not be prepared (%s); it was removed." % exc,
                     "Run the script again to download a fresh copy.")

            os.makedirs(OPENCODE_DIR, exist_ok=True)
            if sc_console._is_symlink_or_reparse(OPENCODE_DIR) or sc_console._is_symlink_or_reparse(OPENCODE_EXE):
                shutil.rmtree(stage, ignore_errors=True)
                fail("refusing to install opencode into a symlink or reparse point: %s" % OPENCODE_EXE)

            old_exe = OPENCODE_EXE + ".old"
            if sc_console._is_symlink_or_reparse(old_exe):
                try:
                    os.remove(old_exe)
                except OSError:
                    pass

            if os.path.isfile(old_exe):
                try:
                    os.remove(old_exe)
                except OSError:
                    pass

            if os.path.isfile(OPENCODE_EXE):
                if os.path.isfile(old_exe):
                    old_exe = "%s.%s.old" % (OPENCODE_EXE, time.strftime("%Y%m%d%H%M%S"))

                try:
                    os.replace(OPENCODE_EXE, old_exe)
                except OSError:
                    pass

            try:
                shutil.move(staged_exe, OPENCODE_EXE)
            except Exception as exc:
                if os.path.isfile(old_exe):
                    try:
                        os.replace(old_exe, OPENCODE_EXE)
                    except OSError:
                        pass

                fail("could not install opencode (%s)." % exc)

            if not IS_WINDOWS:
                try:
                    os.chmod(OPENCODE_EXE, 0o755)
                except OSError:
                    pass

            shutil.rmtree(stage, ignore_errors=True)
            if os.path.isfile(zip_path):
                os.remove(zip_path)

            save_state({"OpenCodeVersion": release["tag_name"]})

            write_ok("OpenCode %s" % release["tag_name"])
        else:
            write_skip("OpenCode already installed")

        # --------------------------------------------------------------------------------------------
        # ripgrep installation
        # --------------------------------------------------------------------------------------------

        if not rg_present or rg_release:
            write_step("Updating ripgrep" if rg_release else "Installing ripgrep")

            install_ripgrep(rg_release)
        else:
            write_skip("ripgrep already installed")

        # --------------------------------------------------------------------------------------------
        # Container sandbox preparation (docker and podman engines)
        # --------------------------------------------------------------------------------------------

        sandbox_tag = None
        sandbox_backend = CONTAINER_BACKENDS.get(container_backend) if container_backend else None

        if sandbox_backend:
            write_step("Preparing the %s sandbox" % sandbox_backend["label"])

            sandbox_tool, sandbox_detail = container_ready(sandbox_backend)

            if not sandbox_tool:
                fail_no_container(sandbox_backend, sandbox_detail)

            write_info("%s version %s" % (sandbox_backend["label"], sandbox_detail))
            ensure_sandbox_network(sandbox_tool)
            sandbox_tag = ensure_sandbox_image(sandbox_backend, sandbox_tool, spec["avx2"])

        strata_sandbox_tag = None
        strata_sandbox_backend = (
            CONTAINER_BACKENDS.get(strata_container_backend) if strata_container_backend else None
        )

        if strata_sandbox_backend:
            write_step("Preparing the %s sandbox for Strata" % strata_sandbox_backend["label"])

            strata_tool, strata_detail = container_ready(strata_sandbox_backend)

            if not strata_tool:
                fail_no_container(strata_sandbox_backend, strata_detail)

            if strata_sandbox_backend != sandbox_backend:
                write_info("%s version %s" % (strata_sandbox_backend["label"], strata_detail))
                ensure_sandbox_network(strata_tool)

            strata_sandbox_tag = ensure_strata_sandbox_image(
                strata_sandbox_backend, strata_tool, strata_version
            )
            ensure_linux_strata_engine(
                strata_root, read_json(os.path.join(strata_root, "strata-%s.json" % tag))
            )

        # --------------------------------------------------------------------------------------------
        # WSL sandbox preparation (systemd-nspawn inside a WSL 2 distro; no container engine)
        # --------------------------------------------------------------------------------------------

        wsl_handle = None

        if wsl_active:
            write_step("Preparing the WSL sandbox")

            wsl_handle, wsl_detail = wsl_ready()

            if not wsl_handle:
                fail_no_wsl(wsl_detail)

            write_info("distro: %s" % wsl_detail)
            ensure_wsl_packages(wsl_handle["wsl"], wsl_handle["distro"])
            ensure_wsl_rootfs(wsl_handle["wsl"], wsl_handle["distro"], spec["avx2"])

            if not wsl_is_mirrored(wsl_handle["wsl"], wsl_handle["distro"]):
                write_warn("mirrored networking was not detected inside WSL (no 10.255.255.254 on lo)")
                write_warn("if the model connection fails, add [wsl2] and networkingMode=mirrored to "
                           "%UserProfile%\\.wslconfig, then run: wsl --shutdown")

        strata_wsl_handle = None

        if strata_wsl_active:
            write_step("Preparing the WSL sandbox for Strata")

            if wsl_handle:
                strata_wsl_handle = wsl_handle
            else:
                strata_wsl_handle, strata_wsl_detail = wsl_ready()

                if not strata_wsl_handle:
                    fail_no_wsl(strata_wsl_detail)

                write_info("distro: %s" % strata_wsl_detail)
                ensure_wsl_packages(strata_wsl_handle["wsl"], strata_wsl_handle["distro"])

                if not wsl_is_mirrored(strata_wsl_handle["wsl"], strata_wsl_handle["distro"]):
                    write_warn("mirrored networking was not detected inside WSL (no 10.255.255.254 on lo)")
                    write_warn("if the model connection fails, add [wsl2] and networkingMode=mirrored to "
                               "%UserProfile%\\.wslconfig, then run: wsl --shutdown")

            ensure_wsl_strata_rootfs(
                strata_wsl_handle["wsl"], strata_wsl_handle["distro"], spec["avx2"]
            )
            ensure_linux_strata_engine(
                strata_root, read_json(os.path.join(strata_root, "strata-%s.json" % tag))
            )

        # --------------------------------------------------------------------------------------------
        # -Setup stops here
        # --------------------------------------------------------------------------------------------

        if state["setup"]:
            write_step("Setup complete")
            if stopped_for_tune:
                write_info("the running server was stopped for tuning and was not restarted; "
                           "OpenCode was not opened")
            else:
                write_info("the server was not started and OpenCode was not opened")
            write_info("run scode (or strata-coder) in a project folder when you are ready to use it")

            show_ram_stability(spec, variant, state["context"], state["kv"],
                               strata_root, tag, data_dir, gguf_dir)

            close_session_resources()
            sys.exit(0)

        # the model is configured and about to be served: make sure the shards on disk
        # still match the sha256 fingerprints recorded when they were downloaded
        check_model_integrity(variant, data_dir)

        # --------------------------------------------------------------------------------------------
        # Start Strata
        # --------------------------------------------------------------------------------------------

        # Strata serves plain HTTP, so protecting its /v1 endpoints with an API key is the
        # safer choice. The first run suggests it and records the answer, so the question is
        # only ever asked once: with the setting on, the key is generated (if needed) and
        # handed to the server, OpenCode, and every probe; with it off, no key is used. The
        # key lives in APP_DIR (outside the repository, so it can never be committed). When
        # the key is on, rotation is suggested once too (best practice: every 90 days) and
        # recorded; -RotateApiKey regenerates the key on demand. When a rotation changes the
        # key while a server from an earlier session is still running, that server is
        # stopped and started again below so it enforces the new key (old key = 401s).
        settings = load_api_key_settings()
        use_api_key = settings.get("useApiKey")

        if not isinstance(use_api_key, bool):
            use_api_key = prompt_yes_no("For security purposes, it is best to protect the local "
                                        "Strata server with an API key, since it speaks plain "
                                        "HTTP. Would you like to generate a random API key and "
                                        "use it?", True)
            save_api_key_settings(useApiKey=use_api_key)
            settings["useApiKey"] = use_api_key

        rotate_days = settings.get("rotateDays")

        if not isinstance(rotate_days, int) or rotate_days < 0:
            rotate_days = None

        if use_api_key and rotate_days is None:
            rotate = prompt_yes_no("The API key lasts as long as the file it lives in, so the "
                                   "best practice is to rotate it every %d days: a key that "
                                   "leaks quietly stops working. Enable automatic rotation?"
                                   % API_KEY_ROTATE_DEFAULT_DAYS, True)
            rotate_days = API_KEY_ROTATE_DEFAULT_DAYS if rotate else 0
            save_api_key_settings(rotateDays=rotate_days)

        api_key = None

        if use_api_key:
            api_key = load_api_key()
            created = settings.get("createdAt")
            rotate_due = (isinstance(rotate_days, int) and rotate_days > 0
                          and isinstance(created, (int, float)) and not isinstance(created, bool)
                          and time.time() - float(created) >= rotate_days * 86400)

            if state["rotate_api_key"] and not api_key:
                write_warn("-RotateApiKey needs an API key, but none is configured; a new one "
                           "will be generated")

            if state["rotate_api_key"] or rotate_due or not api_key:
                fresh = rotate_api_key()

                if fresh:
                    api_key = fresh

                    if server_running:
                        # the running server still enforces the old key, so every client
                        # using the new one would get 401: stop it and let the startup
                        # below bring it back with the new key
                        write_info("stopping the running server so it picks up the new key")
                        stop_strata_servers(port)
                        server_running = False

                    if state["rotate_api_key"]:
                        write_ok("rotated the API key; the new key is stored in " + API_KEY_PATH)
                    elif rotate_due:
                        write_ok("the API key passed its %d-day rotation window; generated a "
                                 "new one, stored in %s" % (rotate_days, API_KEY_PATH))
                    else:
                        write_ok("generated an API key and stored it in " + API_KEY_PATH
                                 + " (it stays on this PC and is never committed to git)")
                else:
                    if not api_key:
                        write_warn("the API key could not be stored in %s" % API_KEY_PATH)
                    else:
                        write_warn("the API key could not be stored in %s; keeping the existing "
                                   "key" % API_KEY_PATH)
            elif api_key and (not isinstance(created, (int, float)) or isinstance(created, bool)):
                # a key that predates rotation tracking: start the window from now
                save_api_key_settings(createdAt=int(time.time()))
        else:
            if state["rotate_api_key"]:
                write_warn("-RotateApiKey was ignored: no API key is configured")

            write_ok("continuing without an API key: anyone who can reach the port can use "
                     "the model. your choice is recorded, so you will not be asked again")

        server_log = os.path.join(LOG_DIR, "server.log")

        if not server_running:
            server_started_by_this_run = True

            write_step("Starting the Strata server" + (
                " in the %s sandbox" % strata_sandbox_backend["label"] if strata_sandbox_backend
                else (" in the WSL sandbox" if strata_wsl_handle else "")
            ))

            strata_config_path = os.path.join(strata_root, "strata-%s.json" % tag)
            strata_config = read_json(strata_config_path)
            python = venv_python(strata_root)

            if not os.path.isfile(python):
                fail("Strata Python environment was not found: %s" % python)

            if not os.path.isfile(strata_config_path) or not isinstance(strata_config, dict):
                fail("Strata model configuration was not found or is invalid: %s" % strata_config_path)

            os.makedirs(LOG_DIR, exist_ok=True)
            prev_server_log = os.path.join(LOG_DIR, "server.prev.log")
            if (sc_console._is_symlink_or_reparse(LOG_DIR)
                    or sc_console._is_symlink_or_reparse(server_log)
                    or sc_console._is_symlink_or_reparse(prev_server_log)):
                fail("refusing to write server log through a symlink or reparse point in %s" % LOG_DIR)

            if os.path.isfile(server_log):
                try:
                    shutil.move(server_log, prev_server_log)
                except OSError:
                    pass

            if strata_sandbox_backend:
                write_info("Strata runs in container '%s' on internal network '%s' "
                           "(host relay '%s' forwards 127.0.0.1:%d)"
                           % (STRATA_SANDBOX_CONTAINER, SANDBOX_NETWORK,
                              STRATA_SANDBOX_HOST_RELAY, port))
                server_process = start_strata_container_server(
                    strata_container_backend, strata_sandbox_tag,
                    strata_root, tag, strata_config, port, server_log
                )
            elif strata_wsl_handle:
                write_info("Strata runs in a systemd-nspawn container in WSL distro '%s' "
                           "with --private-network (reverse relay forwards 127.0.0.1:%d)"
                           % (strata_wsl_handle["distro"], port))
                server_process = start_strata_wsl_server(
                    strata_wsl_handle, strata_root, tag, strata_config, port, server_log
                )
            else:
                env = dict(os.environ)
                env["PYTHONUNBUFFERED"] = "1"
                env["PYTHONIOENCODING"] = "utf-8"

                host_bind_args = (
                    sandbox_host_bind_args(sandbox_backend, sandbox_tool) if sandbox_backend else []
                )

                if sandbox_backend:
                    env["STRATA_ALLOWED_HOSTS"] = "%s,host.docker.internal" % SANDBOX_RELAY

                    if host_bind_args and host_bind_args[-1] == "0.0.0.0":
                        write_info("the server will listen on 0.0.0.0 so the container can reach it; "
                                   "the machine's firewall must block other devices")
                    elif host_bind_args:
                        write_info("the server will listen on %s (the sandbox bridge) so the "
                                   "container can reach it" % host_bind_args[-1])

                popen_kwargs = {}
                if IS_WINDOWS:
                    # CREATE_NO_WINDOW, not DETACHED_PROCESS: the server needs a
                    # windowless console so the engine processes it spawns inherit
                    # one. A fully detached server makes each console child create
                    # its own new visible console window.
                    flags = 0
                    if hasattr(subprocess, "CREATE_NO_WINDOW"):
                        flags |= subprocess.CREATE_NO_WINDOW
                    if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                        flags |= subprocess.CREATE_NEW_PROCESS_GROUP
                    popen_kwargs["creationflags"] = flags
                else:
                    popen_kwargs["start_new_session"] = True

                log_handle = open(server_log, "wb")
                try:
                    server_process = subprocess.Popen(
                        [python, os.path.join(strata_root, "serve", "server.py"),
                         "--engine", "strata", "--config", strata_config_path, "--port", str(port)] +
                        (["--api-key", api_key] if api_key else []) +
                        host_bind_args,
                        cwd=strata_root,
                        stdin=subprocess.DEVNULL,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        env=env,
                        **popen_kwargs
                    )
                finally:
                    log_handle.close()

            write_info("loading the model; the first start may take several minutes")
            write_info("server output: %s" % server_log)

            if not wait_strata_ready(server_process, port):
                reason = "it stopped" if server_process.poll() is not None \
                    else "it was not ready after %d minutes" % LOAD_MINUTES

                show_log_tail(server_log)

                if strata_sandbox_backend:
                    iso_log = os.path.join(SANDBOX_DIR, "strata-run", "engine.log")
                    if os.path.isfile(iso_log):
                        show_log_tail(iso_log, 15)
                elif strata_wsl_handle:
                    iso_log = os.path.join(WSL_DIR, "strata-run", "engine.log")
                    if os.path.isfile(iso_log):
                        show_log_tail(iso_log, 15)
                elif strata_config and isinstance(strata_config.get("log"), str) and strata_config["log"]:
                    show_log_tail(strata_config["log"], 15)

                if server_process.poll() is None or strata_sandbox_backend or strata_wsl_handle:
                    stop_strata_servers(port)

                assert_not_blocked_by_smart_app_control(run_started)

                fail("the Strata server did not come up: %s." % reason,
                     "Review the logs above and %s."
                     % strata_setup_script(strata_root))
        elif not strata_ready(port):
            write_step("Waiting for the running Strata server to finish loading")

            if not wait_strata_ready(None, port):
                show_log_tail(server_log)

                fail("the running Strata server did not become ready within %d minutes." % LOAD_MINUTES,
                     "Stop it with -Stop and run the script again.")
        else:
            write_skip("server already running")

        health = strata_health(port)

        if not health:
            fail("the Strata server stopped answering on port %d." % port, "See %s" % server_log)

        write_ok("Strata is serving %s on http://127.0.0.1:%d (context %s)"
                 % (_clean_server_text(health.get("model")), port,
                    _clean_server_text(health.get("max_context"))))

        # --------------------------------------------------------------------------------------------
        # Verify Strata API and build OpenCode config
        # --------------------------------------------------------------------------------------------

        write_step("Verifying the Strata API for OpenCode")

        served_models = [
            m for m in (strata_models(port) or [])
            if isinstance(m, dict) and m.get("id") is not None
        ]

        if len(served_models) == 0:
            fail("Strata is healthy on port %d, but /v1/models returned no usable model IDs." % port,
                 "Review %s and check http://127.0.0.1:%d/v1/models." % (server_log, port))

        model_info = next(
            (m for m in served_models if str(m.get("id")) == str(health.get("model"))), None)

        if not model_info and len(served_models) == 1:
            model_info = served_models[0]

        if not model_info:
            available_ids = ", ".join(_clean_server_text(m.get("id")) for m in served_models)
            fail("could not match Strata health model '%s' to a /v1/models model ID."
                 % _clean_server_text(health.get("model")),
                 "Available model IDs: %s" % available_ids)

        model_id = _clean_server_text(model_info["id"]).strip()
        if not model_id:
            fail("Strata /v1/models returned an empty model ID on port %d." % port,
                 "Review %s and check http://127.0.0.1:%d/v1/models." % (server_log, port))

        write_info("Strata health model: %s" % _clean_server_text(health.get("model")))
        write_info("OpenAI API model ID: %s" % model_id)

        ok, error, _reply = strata_chat_completion(port, model_id)

        if not ok:
            fail("Strata is healthy, but /v1/chat/completions rejected model '%s'." % model_id,
                 "Request error: %s" % error)

        write_ok("Strata accepted an OpenAI-compatible chat request for '%s'" % model_id)

        display_name = variant["title"].rsplit(" (", 1)[0] + " (local)"

        context_limit = DEFAULT_CONTEXT_LIMIT

        try:
            if health.get("max_context"):
                reported_context = int(health["max_context"])

                if reported_context > 0:
                    context_limit = reported_context
        except (TypeError, ValueError):
            pass

        output_limit = min(MAX_OUTPUT_LIMIT, max(MIN_OUTPUT_LIMIT, context_limit // 4))

        open_code_config = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                "strata": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "Strata (local)",
                    "options": {
                        "baseURL": "http://127.0.0.1:%d/v1" % port,
                        "apiKey": api_key or "local",
                    },
                    "models": {
                        model_id: {
                            "name": display_name,
                            "limit": {
                                "context": context_limit,
                                "output": output_limit,
                            },
                        }
                    },
                }
            },
            "model": "strata/%s" % model_id,
            "small_model": "strata/%s" % model_id,
            "enabled_providers": ["strata"],
            "share": "disabled",
            "autoupdate": False,
        }

        if isolation != "none":
            open_code_config["permission"] = offline_permission_block()

        open_code_json = json.dumps(open_code_config, indent=2)

        if opencode_off:
            write_skip("OpenCode config not written (Start OpenCode is off)")
        else:
            old_open_code_json = ""
            if os.path.isfile(OPENCODE_CFG):
                try:
                    with open(OPENCODE_CFG, "r", encoding="utf-8-sig") as handle:
                        old_open_code_json = handle.read()
                except OSError:
                    pass

            if old_open_code_json.strip() != open_code_json.strip():
                write_text_file(OPENCODE_CFG, open_code_json)
                # the config carries the API key, so it gets the same owner-only
                # protection as the key file itself
                protect_private_file(OPENCODE_CFG)
                write_ok("OpenCode config written: " + OPENCODE_CFG)
            else:
                write_skip("OpenCode config is already current")

        # --------------------------------------------------------------------------------------------
        # Launch OpenCode
        # --------------------------------------------------------------------------------------------

        close_session_resources()

        if state["no_launch"]:
            write_step("Ready")
            write_info("server: http://127.0.0.1:%d/v1" % port)
            write_info("OpenCode config: " + OPENCODE_CFG)
            write_info("OpenCode model: strata/%s" % model_id)

            if local_guard:
                write_info("OpenCode web access: blocked (web tools denied, network shell commands denied)")
                write_info("a dead proxy will be set for OpenCode and its child processes: " + OFFLINE_PROXY_URL)

            if wsl_active:
                write_info("OpenCode will run in a systemd-nspawn WSL container with no network "
                           "interfaces; the model is reached through a WSL-side relay")

            write_info("stop the Strata server with: strata-coder -Stop (or scode -Stop)")
            sys.exit(0)

        if opencode_off:
            if is_available():
                try:
                    spawn_detached_gui(SCRIPT_PATH, {SESSION_HOLD_ENV: json.dumps({"port": port})})

                    write_step("Ready - this command finished; the terminal is free")
                    write_info("Strata is running on http://127.0.0.1:%d/v1" % port)
                    write_info("a small window now holds the session instead of OpenCode: click its "
                               "Close button to stop the Strata server and end the process")

                    sys.exit(0)
                except OSError as exc:
                    write_warn("the hold window could not be opened (%s)" % exc)

            write_step("Ready")
            write_info("server: http://127.0.0.1:%d/v1" % port)
            write_info("OpenCode is off (Start OpenCode unchecked) and no hold window could be opened "
                       "for this display")
            write_info("the Strata server stays running and keeps RAM/VRAM in use - it must be "
                       "stopped manually: strata-coder -Stop (or scode -Stop)")
            sys.exit(0)

        write_step("Opening OpenCode in a %s sandbox from %s"
                   % ((sandbox_backend["label"] if sandbox_backend else "WSL"), PROJECT_DIR)
                   if (sandbox_backend or wsl_handle)
                   else "Opening OpenCode in " + PROJECT_DIR)

        os.environ["OPENCODE_CONFIG"] = OPENCODE_CFG
        os.environ["OPENCODE_CONFIG_DIR"] = APP_DIR

        if os.path.isfile(RG_EXE):
            path_entries = os.environ.get("PATH", "").split(os.pathsep)
            if RG_DIR not in path_entries:
                os.environ["PATH"] = RG_DIR + os.pathsep + os.environ.get("PATH", "")

        os.environ["OPENCODE_CONFIG_CONTENT"] = open_code_json

        write_info("OpenCode config: " + OPENCODE_CFG)
        write_info("OpenCode provider: strata")
        write_info("OpenCode model: strata/%s" % model_id)
        write_info("Strata endpoint: http://127.0.0.1:%d/v1" % port)

        if sandbox_backend:
            write_info("OpenCode runs in container '%s' on internal network '%s'"
                       % (SANDBOX_CONTAINER, SANDBOX_NETWORK))
            write_info("container egress is blocked by %s; only the local model endpoint is reachable"
                       % sandbox_backend["label"])
        elif wsl_handle:
            write_info("OpenCode runs in a systemd-nspawn container in WSL distro '%s'"
                       % wsl_handle["distro"])
            write_info("the container has no network interfaces at all; only the local model endpoint "
                       "is reachable through the WSL-side relay")
        elif local_guard:
            write_info("OpenCode web access: blocked (web tools denied, network shell commands denied)")
            write_info("dead proxy set for OpenCode and its child processes: " + OFFLINE_PROXY_URL)

        if not os.path.isfile(OPENCODE_CFG):
            fail("the generated OpenCode configuration file does not exist: " + OPENCODE_CFG)

        debug_config_path = os.path.join(LOG_DIR, "opencode-resolved-config.log")

        try:
            debug_proc = subprocess.run(
                [OPENCODE_EXE, "--standalone", "debug", "config"],
                capture_output=True, text=True, errors="replace", cwd=PROJECT_DIR, timeout=60)
            debug_text = (debug_proc.stdout or "") + (debug_proc.stderr or "")
            write_text_file(debug_config_path, debug_text)

            model_matched = (
                "strata/%s" % model_id in debug_text
                or ('"providerID": "strata"' in debug_text and '"%s"' % model_id in debug_text)
            )

            if '"strata"' not in debug_text:
                write_warn("OpenCode resolved configuration did not show the Strata provider.")
                write_warn("resolved config log: " + debug_config_path)
            elif not model_matched:
                write_warn("OpenCode resolved configuration did not show strata/%s." % model_id)
                write_warn("resolved config log: " + debug_config_path)
            else:
                write_ok("OpenCode resolved the Strata provider and selected model")
        except Exception as exc:
            write_warn("could not run 'opencode debug config' (%s)" % exc)

        # sinkhole: OpenCode and everything its bash tool spawns inherit a dead
        # proxy; NO_PROXY keeps the local Strata endpoint working. Any pre-existing
        # proxy settings are saved and restored as soon as OpenCode exits; atexit
        # is the fallback in case the run itself is interrupted before the finally.
        # The sandbox container gets its own copies via the engine's -e instead.
        offline_proxy_saved = {}
        if local_guard:
            offline_proxy_saved = set_offline_proxy_sinkhole()
            atexit.register(clear_offline_proxy_sinkhole, offline_proxy_saved)

        try:
            if sandbox_backend:
                run_opencode_sandbox(container_backend, sandbox_tag, port, open_code_json)
            elif wsl_handle:
                run_opencode_wsl(wsl_handle, port, open_code_json)
            else:
                subprocess.run([OPENCODE_EXE, "--standalone", PROJECT_DIR], cwd=PROJECT_DIR)
        finally:
            reset_terminal_mouse()
            os.environ.pop("OPENCODE_CONFIG_CONTENT", None)
            os.environ.pop("OPENCODE_CONFIG_DIR", None)
            os.environ.pop("OPENCODE_CONFIG", None)
            clear_offline_proxy_sinkhole(offline_proxy_saved)

        if server_started_by_this_run:
            write_step("Stopping the Strata server")

            if stop_strata_servers(port) == 0:
                write_skip("no Strata server process was found")
        else:
            write_skip("the Strata server was already running before this run; leaving it running "
                       "(stop it with: scode -Stop)")
    except SystemExit:
        close_session_resources()
        raise
    except KeyboardInterrupt:
        close_session_resources()
        # a server this run started must not survive the interrupt: it would keep
        # holding its RAM/VRAM with nothing attached to it
        if server_started_by_this_run:
            try:
                write_step("Stopping the Strata server")
                stop_strata_servers(port)
            except Exception:
                write_warn("the Strata server could not be stopped; run: scode -Stop")
        fail("interrupted by user")
    except Exception as exc:
        line = ""
        tb = exc.__traceback__
        while tb:
            line = " (line %d)" % tb.tb_lineno
            tb = tb.tb_next
        reason = "unexpected error: %s%s" % (exc, line)
        if server_started_by_this_run:
            try:
                stop_strata_servers(port)
            except Exception:
                pass
        bundle = write_incident_bundle(reason)
        hint = "Run the script again. If the issue repeats, inspect the run log."
        if bundle:
            hint += " Incident details were saved to %s" % bundle
        fail(reason, hint)


if __name__ == "__main__":
    main()
