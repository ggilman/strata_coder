#!/usr/bin/env python3
"""strata-coder - OpenCode launch and setup utility (cross-platform port of strata-coder.ps1).

Runs identically on Windows (cmd, PowerShell, Git Bash) and Linux. Installs per-user.

Modes:
    strata-coder.py [-CheckOnly] [-Family qwen|swift|coder|unsloth] [-Model NAME] [-Context N]
        [-Kv int8|k8v4|q4_0] [-DataDir PATH] [-Port N] [-NoLaunch] [-Update]
        [-Stop] [-Status] [-Setup] [-Isolation none|local|docker|podman|wsl]
        [-StrataIsolation none|docker|podman|wsl] [-Alias] [-NoAlias] [-NoGui]
        [-AliasShell auto|cmd|powershell|bash|zsh] [-StartOpencode|-NoOpencode]
        [-MakeOffline [-Dest PATH]] [-Help]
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
    STATUS_PATH, REQUEST_LOG_PATH,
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
    is_safe_version,
    sanitize_version_tag,
    install_tool_from_release,
    show_log_tail,
    SAFE_VERSION_RE,
    load_integrity,
    update_setup,
    network_disabled,
    require_network,
    show_pin_hash,
    clear_conversation_spill,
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
    api_key_file,
    client_api_key,
    add_api_key,
    prepare_api_key,
)

from sc_compliance import (  # noqa: E402
    record_model_hashes,
    verify_model_at_start,
    start_request_log,
    run_request_log_worker,
    warn_prompt_retention,
)

from sc_system import (  # noqa: E402
    grade_variant,
    pick_best_variant,
    variants_for,
    pick_variant_default,
    get_free_gb,
    get_folder_gb,
    get_candidates,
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
    count_matching,
    find_model_shard,
    show_ram_stability,
    path_is_under,
    SMART_APP_CONTROL_HINT,
)

from sc_sandbox import (  # noqa: E402
    stop_strata_servers,
    stop_strata_containers,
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
    get_strata_version,
    install_strata_code,
    invoke_strata_setup,
    get_setup_args,
    invoke_model_tuning,
    invoke_model_setup,
    model_source,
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
    _enable_virt_terminal, _console_safe, _clean_server_text, _emit,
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
    parser.add_argument("-Family", dest="family", choices=["qwen", "swift", "coder", "unsloth"])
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
    parser.add_argument("-Verify", dest="verify", action="store_true")
    parser.add_argument("-ApiKey", dest="api_key", choices=["on", "off"])
    parser.add_argument("-SandboxBind", dest="sandbox_bind")
    parser.add_argument("-PinHash", dest="pin_hash")
    parser.add_argument("-NoNetwork", dest="no_network", choices=["on", "off"])
    parser.add_argument("-RequestLog", dest="request_log", choices=["on", "off"])
    parser.add_argument("-KeepConversationSpill", dest="keep_spill", choices=["on", "off"])
    parser.add_argument("-RequestLogWorker", dest="request_log_worker", type=int)
    parser.add_argument("-RequestLogClient", dest="request_log_client", default="127.0.0.1")
    parser.add_argument("-ModelSource", dest="model_source")
    parser.add_argument("-Stop", dest="stop", action="store_true")
    parser.add_argument("-Status", dest="status", action="store_true")
    parser.add_argument("-Setup", dest="setup", action="store_true")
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


def first_mount_with_space(need_gb, exclude):
    if IS_WINDOWS:
        try:
            excluded_drive = os.path.splitdrive(os.path.abspath(exclude))[0].lower() if exclude else ""
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.kernel32.GetLogicalDriveStringsW(255, buf)
            roots = [r for r in buf.value.split("\0") if r]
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
    try:
        with open("/proc/mounts") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 2 or not parts[0].startswith("/dev/"):
                    continue
                mount = parts[1]
                if mount == os.path.abspath(exclude) or os.path.abspath(exclude).startswith(mount + "/"):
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


def main():
    if os.environ.get(SESSION_HOLD_ENV):
        session_hold_gui()
        sys.exit(0)

    args = parse_args()

    if args.request_log_worker:
        run_request_log_worker(args.request_log_worker, args.request_log_client)
        sys.exit(0)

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
    }

    if state["isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: scode -Setup -Isolation docker")

    if state["strata_isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL Strata isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: scode -Setup -StrataIsolation docker")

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

            install_scode_alias(shell)
            sys.exit(0)

        if args.pin_hash:
            show_pin_hash(args.pin_hash)
            sys.exit(0)

        if args.stop:
            write_step("Stopping the Strata server")

            if stop_strata_servers() == 0:
                write_skip("no Strata server process was found")

            clear_conversation_spill((read_json(STATE_PATH) or {}).get("DataDir"))

            # best effort: a WSL relay left behind by an interrupted sandbox session
            stop_wsl = wsl_exe()
            stop_distro = (os.environ.get(WSL_DISTRO_ENV) or "").strip()

            if stop_wsl:
                subprocess.run([stop_wsl] + (["-d", stop_distro] if stop_distro else []) +
                               ["-u", "root", "--", "systemctl", "stop",
                                WSL_RELAY_UNIT, WSL_STRATA_RELAY_UNIT, WSL_STRATA_UNIT],
                               capture_output=True, text=True, errors="replace")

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
                glob.glob(os.path.join(LOG_DIR, "run-*.log")),
                key=lambda p: os.path.getmtime(p),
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

        if args.api_key:
            saved_setup = update_setup({"requireApiKey": args.api_key == "on"})

            if args.api_key == "on":
                prepare_api_key(saved_setup)
                write_ok("API key on: the server requires it from the next start (Wingman and scode read "
                         "it from %s)" % api_key_file(saved_setup))
            else:
                write_ok("API key off: the server answers loopback requests without a key "
                         "(still required when it listens beyond this PC)")

        if state["opencode_specified"] and not state["setup"] and not state["check_only"]:
            # -NoOpencode / -StartOpencode stay in effect for later runs, as the setup menu's box does
            saved_setup = update_setup({"startOpencode": not state["no_opencode"]})

        if args.request_log:
            saved_setup = update_setup({"requestLog": None if args.request_log == "on" else False})
            write_ok("request log %s: %s" % (args.request_log, REQUEST_LOG_PATH))

        if args.keep_spill:
            saved_setup = update_setup({"keepConversationSpill": True if args.keep_spill == "on" else None})
            write_ok("parked conversations are %s when the server starts and stops"
                     % ("kept" if args.keep_spill == "on" else "removed"))

        if args.no_network:
            saved_setup = update_setup({"noNetwork": True if args.no_network == "on" else None})
            write_ok("no-network switch %s: %s" % (
                args.no_network,
                "no GitHub, feed, Hugging Face or container-registry calls; everything must already be "
                "here or come from an offline bundle" if args.no_network == "on"
                else "downloads are allowed again (still only pinned ones)"))

        if args.model_source is not None:
            value = args.model_source.strip()

            if value.lower() in ("", "none", "default"):
                saved_setup = update_setup({"modelSource": None})
                write_ok("model source: Hugging Face (Strata's default)")
            else:
                if not re.match(r"^https?://", value, re.IGNORECASE):
                    value = os.path.abspath(os.path.expanduser(value))
                    if not os.path.isdir(value):
                        fail("-ModelSource: no such folder: %s" % value,
                             "Give a folder of approved GGUF files or an https:// mirror URL.")
                saved_setup = update_setup({"modelSource": value})
                write_ok("model source: %s" % value)

        if network_disabled() and (os.environ.get("STRATA_ALLOW_UNPINNED") or "").strip() == "1":
            fail("STRATA_ALLOW_UNPINNED=1 is refused while the no-network switch is on.",
                 "Unset STRATA_ALLOW_UNPINNED, or turn the switch off with: scode -NoNetwork off")

        if network_disabled() and state["update"]:
            fail("-Update needs network access, and the no-network switch is on.",
                 "Bring updates in with an offline bundle (-MakeOffline on a networked PC).")

        if args.sandbox_bind is not None:
            address = args.sandbox_bind.strip()

            if address and address.lower() not in ("default", "none"):
                try:
                    socket.inet_aton(address)
                except OSError:
                    fail("-SandboxBind needs an IPv4 address, e.g. the Docker bridge's 172.17.0.1.")

            saved_setup = update_setup({"sandboxBind": address if address.lower() not in ("", "default", "none")
                                        else None})
            write_ok("with OpenCode in a container, the server listens on %s"
                     % (saved_setup.get("sandboxBind") or "0.0.0.0 (the default)"))

        if state["setup"] and not state["check_only"]:
            if run_setup_menu(state):
                close_session_resources()
                sys.exit(0)

            saved_setup = prompt_setup_params(spec, state)
        elif state["setup"]:
            write_warn("the -Setup menu was skipped because -CheckOnly changes nothing")

        family_filter = state["family"]
        model_filter = state["model"]

        if saved_setup:
            if not family_filter and saved_setup.get("family"):
                family_filter = saved_setup["family"]

            if not model_filter and saved_setup.get("model"):
                model_filter = saved_setup["model"]

            if not state["context_specified"]:
                state["context"] = get_int_setting(saved_setup.get("context"), state["context"])

            if not state["kv_specified"] and saved_setup.get("kv"):
                state["kv"] = str(saved_setup["kv"])

            if not state["data_dir_specified"] and saved_setup.get("dataDir"):
                state["data_dir"] = saved_setup["dataDir"]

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

        variant = pick_best_variant(candidates, spec["ram_gb"])

        family_specified = args.family is not None
        model_specified = args.model is not None

        if not variant and not (family_specified or model_specified):
            variant = pick_best_variant(VARIANTS, spec["ram_gb"])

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

        grade, note = grade_variant(variant, spec["ram_gb"])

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
        state_json = read_json(STATE_PATH)

        roots = []

        if state_json and state_json.get("StrataRoot"):
            roots.append(state_json["StrataRoot"])

        if os.path.isdir(APP_DIR):
            strata_dirs = [d for d in glob.glob(os.path.join(APP_DIR, "strata*"))
                           if os.path.isdir(d) and d != UNPACK_DIR]
            strata_dirs.sort(key=lambda d: os.path.getmtime(d), reverse=True)
            roots.extend(strata_dirs)

        if strata_settings and strata_settings.get("installs"):
            roots.extend(strata_settings["installs"])

        seen = set()
        roots = [r for r in roots
                 if r and os.path.isfile(os.path.join(r, "setup.py"))
                 and not (r in seen or seen.add(r))]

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
            latest_release = get_latest_release("Niko1221/Strata")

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

        open_code_present = False
        open_code_version = None

        if not opencode_off and os.path.isfile(OPENCODE_EXE):
            rc, version_output = run_native(OPENCODE_EXE, ["--version"])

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

        if (strata_settings and strata_settings.get("data_dir")
                and os.path.exists(strata_settings["data_dir"])):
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
            shard_filter = model_shard_filter(variant["model"], True)
            any_shard_filter = model_shard_filter(variant["model"], False)

            if os.environ.get("HF_HUB_CACHE"):
                hf_hub = os.environ["HF_HUB_CACHE"]
            elif os.environ.get("HF_HOME"):
                hf_hub = os.path.join(os.environ["HF_HOME"], "hub")
            else:
                hf_hub = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")

            repo_dir = os.path.join(hf_hub, "models--" + variant["repo"].replace("/", "--"))

            if os.path.isdir(os.path.join(repo_dir, "snapshots")):
                for snap in sorted(glob.glob(os.path.join(repo_dir, "snapshots", "*"))):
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

            source = model_source()

            if source and source[0] == "folder":
                # the site's approved weights win over any copy found elsewhere; Strata checks each file's
                # size and SHA-256 against its pins when it takes them (--gguf-dir)
                folder = source[1]
                candidates = [folder, os.path.join(folder, variant["model"])]
                gguf_dir = next((c for c in candidates
                                 if count_matching(c, shard_filter) >= 1
                                 and count_matching(c, any_shard_filter) >= 2), None)

                if not gguf_dir:
                    fail("the model source folder %s has no %s shards." % (folder, variant["model"]),
                         "Put the model's GGUF files there, or choose another source with -ModelSource.")

            if gguf_dir:
                write_ok("model files already downloaded: %s" % gguf_dir)
            elif network_disabled() and not (source and source[0] == "url"):
                fail("the model %s is not on this PC and the no-network switch is on." % variant["model"],
                     "Bring the GGUF files in (offline bundle or -ModelSource <folder>), or turn the switch off.")

        need_gb = 0

        if not model_ready:
            download_gb = 0 if gguf_dir else variant["download_gb"]

            full_requirement = (download_gb + MTP_GB + variant["arena_gb"] + SLACK_GB) * MARGIN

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
                if server_running:
                    write_info("stopping the running server so the updated version can take over")
                    stop_strata_servers(port)
                    server_running = False

                # a runner version update re-baselines the same way a fresh install
                # does, so it only needs the quick pass
                exit_code, configured = invoke_model_setup(
                    new_root, variant, data_dir, port, state["context"], state["kv"], gguf_dir, tag,
                    state["tune"] or "quick")

                if not configured:
                    shutil.rmtree(new_root, ignore_errors=True)

                    assert_not_blocked_by_smart_app_control(run_started)

                    fail("Strata %s setup did not finish successfully (exit code %d)."
                         % (strata_target, exit_code),
                         "The previous version remains installed. Run without -Update to use it.")

                strata_root = new_root
                model_ready = True

                save_state({
                    "StrataRoot": strata_root,
                    "StrataVersion": strata_target,
                    "Model": tag,
                    "DataDir": data_dir,
                })

                record_model_hashes(strata_root, tag)

                if (old_root and _is_under_dir(old_root, APP_DIR)
                        and _norm_host_path(old_root) != _norm_host_path(APP_DIR)
                        and _norm_host_path(old_root) != _norm_host_path(new_root)):
                    try:
                        shutil.rmtree(old_root)
                        write_ok("removed prior Strata version: %s" % old_root)
                    except OSError as exc:
                        write_warn("could not remove old Strata folder %s (%s)" % (old_root, exc))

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
                download_estimate = SETUP_MINUTES if gguf_dir \
                    else round(variant["download_gb"] + SETUP_MINUTES)

                write_info("this may download about %d GB and can take a long time" % download_estimate)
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

            record_model_hashes(strata_root, tag)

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

        # --------------------------------------------------------------------------------------------
        # OpenCode installation
        # --------------------------------------------------------------------------------------------

        if opencode_off:
            write_skip("OpenCode not installed (Start OpenCode is off)")
        elif not open_code_present or open_code_release:
            write_step("Updating OpenCode" if open_code_release else "Installing OpenCode")

            release = open_code_release or get_latest_release("anomalyco/opencode")

            if not release:
                fail("no pinned OpenCode release could be fetched from GitHub.",
                     "Check that pins.json pins an OpenCode version (opencode.versions) and that this PC "
                     "has network access, then run the script again.")

            if spec["avx2"] is False:
                asset_name = "opencode-windows-x64-baseline.zip" if IS_WINDOWS \
                    else "opencode-linux-x64-baseline.tar.gz"
            else:
                asset_name = "opencode-windows-x64.zip" if IS_WINDOWS \
                    else "opencode-linux-x64.tar.gz"

            asset = next((a for a in release.get("assets", []) if a.get("name") == asset_name), None)

            if not asset:
                fail("OpenCode release %s does not contain %s."
                     % (release.get("tag_name"), asset_name))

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

            old_exe = OPENCODE_EXE + ".old"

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
            ensure_linux_strata_engine(strata_root)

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
            ensure_linux_strata_engine(strata_root)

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

        # --------------------------------------------------------------------------------------------
        # Start Strata
        # --------------------------------------------------------------------------------------------

        server_log = os.path.join(LOG_DIR, "server.log")

        server_bind_host = None
        server_started_now = not server_running

        if not server_running or args.verify:
            write_step("Checking the model files against their recorded SHA-256")
            verify_model_at_start(strata_root, tag, force=args.verify)

        if not server_running:
            write_step("Starting the Strata server" + (
                " in the %s sandbox" % strata_sandbox_backend["label"] if strata_sandbox_backend
                else (" in the WSL sandbox" if strata_wsl_handle else "")
            ))

            strata_config_path = os.path.join(strata_root, "strata-%s.json" % tag)
            strata_config = read_json(strata_config_path)
            python = venv_python(strata_root)

            if not os.path.isfile(python):
                fail("Strata Python environment was not found: %s" % python)

            if not os.path.isfile(strata_config_path):
                fail("Strata model configuration was not found: %s" % strata_config_path)

            warn_prompt_retention(strata_config)
            clear_conversation_spill(data_dir)

            os.makedirs(LOG_DIR, exist_ok=True)

            if os.path.isfile(server_log):
                try:
                    shutil.move(server_log, os.path.join(LOG_DIR, "server.prev.log"))
                except OSError:
                    pass

            # OpenCode in a container with Strata on the host: the server must listen where the container can
            # reach it. The site's address when set (-SandboxBind), else the sandbox bridge's gateway on plain
            # Linux Docker, else 0.0.0.0. The key is optional on loopback but always required beyond it
            bind_host = None

            if sandbox_backend and not (strata_sandbox_backend or strata_wsl_handle):
                bind_host = str((read_json(SETUP_PATH) or {}).get("sandboxBind") or "").strip() or \
                    sandbox_host_bind_args(sandbox_backend, sandbox_tool)[-1]

            server_bind_host = bind_host
            binds_beyond_loopback = bool(bind_host) and bind_host not in ("127.0.0.1", "localhost", "::1")
            server_key = prepare_api_key(
                read_json(SETUP_PATH), must=binds_beyond_loopback,
                why="it listens on %s so the OpenCode container can reach it" % bind_host
                if binds_beyond_loopback else "")

            if strata_sandbox_backend:
                write_info("Strata runs in container '%s' on internal network '%s' "
                           "(host relay '%s' forwards 127.0.0.1:%d)"
                           % (STRATA_SANDBOX_CONTAINER, SANDBOX_NETWORK,
                              STRATA_SANDBOX_HOST_RELAY, port))
                server_process = start_strata_container_server(
                    strata_container_backend, strata_sandbox_tag,
                    strata_root, tag, strata_config, port, server_log, server_key
                )
            elif strata_wsl_handle:
                write_info("Strata runs in a systemd-nspawn container in WSL distro '%s' "
                           "with --private-network (reverse relay forwards 127.0.0.1:%d)"
                           % (strata_wsl_handle["distro"], port))
                server_process = start_strata_wsl_server(
                    strata_wsl_handle, strata_root, tag, strata_config, port, server_log, server_key
                )
            else:
                env = dict(os.environ)
                env["PYTHONUNBUFFERED"] = "1"
                env["PYTHONIOENCODING"] = "utf-8"
                env["HF_HUB_DISABLE_TELEMETRY"] = "1"

                if server_key:
                    # the environment, never the command line: other users can read command lines
                    env["STRATA_API_KEY"] = server_key

                if bind_host:
                    env["STRATA_ALLOWED_HOSTS"] = "%s,host.docker.internal" % SANDBOX_RELAY
                    write_info("the server will listen on %s so the container can reach it; "
                               "every /v1 request must carry the API key" % bind_host)

                    if bind_host == "0.0.0.0":
                        write_info("the machine's firewall must block other devices; to keep the port off the "
                                   "network entirely, set the container bridge's address: "
                                   "scode -SandboxBind <address> (see README, API key)")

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
                        (["--host", bind_host] if bind_host else []),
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
                elif strata_config and strata_config.get("log"):
                    show_log_tail(strata_config["log"], 15)

                if server_process.poll() is None or strata_sandbox_backend or strata_wsl_handle:
                    stop_strata_servers(port)

                assert_not_blocked_by_smart_app_control(run_started)

                fail("the Strata server did not come up: %s." % reason,
                     "Review the logs above and %s."
                     % os.path.join(strata_root, "START-HERE.bat" if IS_WINDOWS else "setup.sh"))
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

        # a loopback server's clients are all 127.0.0.1; the server does not report a wider client's address
        if server_started_now:
            log_client = ("127.0.0.1" if not server_bind_host or server_bind_host == "127.0.0.1"
                          else "unknown (listening on %s)" % server_bind_host)
        else:
            log_client = "unknown (server started earlier)"

        start_request_log(port, log_client)

        # --------------------------------------------------------------------------------------------
        # Verify Strata API and build OpenCode config
        # --------------------------------------------------------------------------------------------

        write_step("Verifying the Strata API for OpenCode")

        served_models = strata_models(port)

        if len(served_models) == 0:
            fail("Strata is healthy on port %d, but /v1/models returned no usable model IDs." % port,
                 "Review %s and check http://127.0.0.1:%d/v1/models." % (server_log, port))

        model_info = next(
            (m for m in served_models if str(m.get("id")) == str(health.get("model"))), None)

        if not model_info and len(served_models) == 1:
            model_info = served_models[0]

        if not model_info:
            available_ids = ", ".join(str(m.get("id")) for m in served_models)
            fail("could not match Strata health model '%s' to a /v1/models model ID."
                 % health.get("model"),
                 "Available model IDs: %s" % available_ids)

        model_id = _clean_server_text(model_info["id"]).strip()

        write_info("Strata health model: %s" % _clean_server_text(health.get("model")))
        write_info("OpenAI API model ID: %s" % model_id)

        recorded_state = read_json(STATE_PATH) or {}

        if recorded_state.get("shards") and recorded_state.get("model_id") != model_id:
            recorded_state["model_id"] = model_id
            write_text_file(STATE_PATH, json.dumps(recorded_state, indent=2))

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
                        "apiKey": "local",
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

        # OpenCode gets the key in OPENCODE_CONFIG_CONTENT (the environment); the config file on disk names the
        # key file instead ({file:...}), so the key itself is only ever in the owner-only key file
        open_code_key = client_api_key()
        open_code_file_config = open_code_config

        if open_code_key:
            open_code_config = json.loads(json.dumps(open_code_config))
            open_code_config["provider"]["strata"]["options"]["apiKey"] = open_code_key
            open_code_file_config["provider"]["strata"]["options"]["apiKey"] = \
                "{file:%s}" % api_key_file().replace("\\", "/")

        open_code_json = json.dumps(open_code_config, indent=2)
        open_code_file_json = json.dumps(open_code_file_config, indent=2)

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

            if old_open_code_json.strip() != open_code_file_json.strip():
                write_text_file(OPENCODE_CFG, open_code_file_json)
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
                [OPENCODE_EXE, "debug", "config"],
                capture_output=True, text=True, errors="replace", cwd=PROJECT_DIR)
            debug_text = (debug_proc.stdout or "") + (debug_proc.stderr or "")
            write_text_file(debug_config_path, debug_text)

            if '"strata"' not in debug_text:
                write_warn("OpenCode resolved configuration did not show the Strata provider.")
                write_warn("resolved config log: " + debug_config_path)
            elif "strata/%s" % model_id not in debug_text:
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
                subprocess.run([OPENCODE_EXE, PROJECT_DIR], cwd=PROJECT_DIR)
        finally:
            reset_terminal_mouse()
            os.environ.pop("OPENCODE_CONFIG_CONTENT", None)
            os.environ.pop("OPENCODE_CONFIG", None)
            clear_offline_proxy_sinkhole(offline_proxy_saved)

        write_step("Stopping the Strata server")

        if stop_strata_servers(port) == 0:
            write_skip("no Strata server process was found")

        clear_conversation_spill(data_dir)
    except SystemExit:
        close_session_resources()
        raise
    except KeyboardInterrupt:
        close_session_resources()
        fail("interrupted by user")
    except Exception as exc:
        line = ""
        tb = exc.__traceback__
        while tb:
            line = " (line %d)" % tb.tb_lineno
            tb = tb.tb_next
        fail("unexpected error: %s%s" % (exc, line),
             "Run the script again. If the issue repeats, inspect the run log.")


if __name__ == "__main__":
    main()
