# OpenCode and Strata isolation: the generic half - brand-derived names, the
# offline sinkhole, container backends, mounts + internal network, the sandbox
# image lifecycle, the relays, run_opencode_sandbox, the WSL runtime and the
# teardown - lives in localcode_lib.sandbox (ported from this file and verified
# name-for-name against sc_data, migration doc section 13.1) and is re-exported
# here so every strata module keeps reaching through the same names. What stays
# is the strata tail (section 13.2): the strata-named stop/discovery functions,
# the reserved mounts the engine adds, the engine sandbox image and the Linux
# engine staging, the isolated-config rewrite and the engine-in-isolation
# servers - project-side by design.

import base64
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time
from localcode_lib import console
from localcode_lib import util
from localcode_lib import server as server_mod
from localcode_lib import sandbox as _sandbox
from localcode_lib.sandbox import (  # noqa: F401  (the generic half, re-exported)
    SANDBOX_NETWORK, SANDBOX_IMAGE, SANDBOX_CONTAINER, SANDBOX_HOME_VOLUME,
    SANDBOX_RELAY, SANDBOX_RELAY_IMAGE, SANDBOX_RELAY_PORT,
    SANDBOX_HOSTNAME, SANDBOX_CONFIG_DIR, SANDBOX_IMAGE_REVISION,
    SANDBOX_OWNED_CONTAINERS, STALE_SCRATCH_NAMES,
    OFFLINE_PROXY_URL, OFFLINE_NO_PROXY, SINKHOLE_PROXY_NAMES, OFFLINE_DENY_COMMANDS,
    CONTAINER_BACKENDS, WSL_HOST_PACKAGES,
    without_sinkhole_proxy, offline_permission_block, set_offline_proxy_sinkhole,
    clear_offline_proxy_sinkhole, offline_proxy_pairs,
    container_ready, fail_no_container,
    validate_bind_host_path, nspawn_escape_bind_path,
    host_gateway_arguments, sandbox_host_bind_args, sandbox_network_is_internal,
    ensure_sandbox_network,
    sandbox_image_tag, sandbox_opencode_version, stage_sandbox_binaries,
    try_load_cached_image, prune_old_images, ensure_image, ensure_sandbox_image,
    sandbox_models_reachable, start_relay_container, start_sandbox_relay,
    sandbox_config_content, run_opencode_sandbox, run_opencode_wsl,
    extract_port,
    wsl_exe, wsl_wslpath, wsl_sh_escape, wsl_wslpath_quoted, wsl_distro_args,
    wsl_admin_lines, wsl_run_script, wsl_tail, wsl_ready, fail_no_wsl,
    wsl_is_mirrored, ensure_wsl_packages, wsl_rootfs_stamp, ensure_wsl_rootfs,
    wsl_push_runtime_files, wsl_stop_relay, wsl_relay_active, wsl_start_relay,
    wsl_nspawn_base, wsl_models_reachable, wsl_write_extras,
    cleanup_sandbox_containers, cleanup_stale_scratch,
)
import sc_system
import sc_paths
import sc_data


# --- the strata tail: stop/discovery -----------------------------------------

def _still_strata_server(pid):
    """The pid still belongs to a process that looks like our server: the
    command line is re-fetched and re-matched between enumeration and the kill
    attempt, so a pid reused by another process in between is not killed."""
    from localcode_lib import context

    adapter = context.adapter()
    command = server_mod._process_command(pid, adapter.server_process_names())
    return adapter.server_process_matches(command)

def stop_strata_servers(on_port=0):
    processes = server_mod.server_processes()

    if on_port > 0:
        processes = [p for p in processes if server_mod.server_port(p) == on_port]

    found = 0

    for process in processes:
        pid = process["pid"]

        if sc_paths.IS_WINDOWS:
            if not server_mod._process_exists_win(pid):
                continue
            if not _still_strata_server(pid):
                continue

            found += 1
            rc, _ = util.run_native("taskkill.exe", ["/T", "/F", "/PID", str(pid)])

            if rc == 0:
                console.write_ok("stopped the Strata server (PID %d)" % pid)
            elif rc != 128:
                console.write_warn("could not stop the Strata server (PID %d); taskkill exit code %d" % (pid, rc))
        else:
            try:
                os.kill(pid, 0)
            except OSError:
                continue
            if not _still_strata_server(pid):
                continue

            found += 1

            try:
                os.kill(pid, signal.SIGTERM)
                for _ in range(50):
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        break
                    time.sleep(0.1)
                else:
                    os.kill(pid, signal.SIGKILL)
                console.write_ok("stopped the Strata server (PID %d)" % pid)
            except OSError as exc:
                console.write_warn("could not stop the Strata server (PID %d); %s" % (pid, exc))

    found += stop_strata_containers(on_port)
    found += stop_strata_wsl(on_port)

    return found
def _detected_container_port(tool):
    rc_port, port_lines = util.run_native(
        tool, ["inspect", "-f", "{{range .Args}}{{.}} {{end}}", sc_data.STRATA_SANDBOX_CONTAINER])
    if rc_port == 0 and port_lines:
        port = extract_port(" ".join(port_lines),
                             patterns=(r"--port\s+(\d+)", r"strata-config\.json\s+(\d+)"))
        if port is not None:
            return port

    rc_rel, rel_lines = util.run_native(
        tool, ["inspect", "-f", "{{range .Args}}{{.}} {{end}}", sc_data.STRATA_SANDBOX_HOST_RELAY])
    if rc_rel == 0 and rel_lines:
        port = extract_port(" ".join(rel_lines), patterns=(r"tcp-listen:(\d+)",))
        if port is not None:
            return port

    return None
def _safe_wsl_distro_args():
    distro = (os.environ.get(sc_data.WSL_DISTRO_ENV) or "").strip()
    if not distro:
        return []
    if distro.startswith("-") or any(ord(ch) < 32 or ord(ch) == 127 for ch in distro):
        return None
    return ["-d", distro]
def _wsl_extract_strata_port(text):
    return extract_port(str(text or ""), patterns=(
        r"--port\s+(\d+)",
        r"launch-strata\.sh['\"\s]+(\d+)",
        r"strata-(?:wsl-strata-)?relay\.py['\"\s]+(?:\S+\s+)?(\d+)",
        r"\s(\d+)\s*;",
    ))
def stop_strata_containers(on_port=0):
    found = 0

    for backend in CONTAINER_BACKENDS.values():
        tool = shutil.which(backend["exe"])

        if not tool:
            continue

        if on_port > 0:
            detected_port = _detected_container_port(tool)
            if detected_port is not None and detected_port != on_port:
                continue

        removed_any = False

        for name in (sc_data.STRATA_SANDBOX_CONTAINER, sc_data.STRATA_SANDBOX_HOST_RELAY):
            rc, ids = util.run_native(tool, ["ps", "-aq", "--filter", "name=^%s$" % name])

            if rc == 0 and ids:
                rc_rm, _ = util.run_native(tool, ["rm", "-f", name])

                if rc_rm == 0:
                    removed_any = True

        if removed_any:
            found += 1
            console.write_ok("stopped the Strata %s container (%s)" % (backend["label"], sc_data.STRATA_SANDBOX_CONTAINER))

    return found
def stop_strata_wsl(on_port=0):
    if not sc_paths.IS_WINDOWS:
        return 0

    wsl = wsl_exe()

    if not wsl:
        return 0

    distro_args = _safe_wsl_distro_args()
    if distro_args is None:
        return 0
    found = 0

    try:
        was_active = False
        for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
            proc = subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "is-active", unit],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=util.no_window_flags(),
            )
            if (proc.stdout or "").strip() == "active":
                was_active = True

        if was_active and on_port > 0:
            proc_cat = subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_UNIT],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=util.no_window_flags(),
            )
            detected_port = _wsl_extract_strata_port(proc_cat.stdout)
            if detected_port is None:
                proc_rel = subprocess.run(
                    [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_RELAY_UNIT],
                    capture_output=True, text=True, errors="replace", timeout=15,
                    creationflags=util.no_window_flags(),
                )
                detected_port = _wsl_extract_strata_port(proc_rel.stdout)
            if detected_port is not None and detected_port != on_port:
                return 0

        for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
            subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "stop", unit],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=util.no_window_flags(),
            )

        subprocess.run(
            [wsl] + distro_args + ["-u", "root", "--", "machinectl", "terminate", sc_data.WSL_STRATA_MACHINE],
            capture_output=True, text=True, errors="replace", timeout=15,
            creationflags=util.no_window_flags(),
        )

        if was_active:
            found += 1
            console.write_ok("stopped the WSL Strata container (%s)" % sc_data.WSL_STRATA_UNIT)
    except Exception:
        pass

    return found
def isolated_strata_ports():
    ports = []

    for backend in CONTAINER_BACKENDS.values():
        tool = shutil.which(backend["exe"])
        if not tool:
            continue

        rc, ids = util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_CONTAINER])
        rc_rel, rel_ids = util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_HOST_RELAY])
        if (rc == 0 and ids) or (rc_rel == 0 and rel_ids):
            p = _detected_container_port(tool)
            if p is not None and p not in ports:
                ports.append(p)

    if sc_paths.IS_WINDOWS:
        wsl = wsl_exe()
        distro_args = _safe_wsl_distro_args()
        if wsl and distro_args is not None:
            try:
                is_active = False
                for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
                    proc = subprocess.run(
                        [wsl] + distro_args + ["-u", "root", "--", "systemctl", "is-active", unit],
                        capture_output=True, text=True, errors="replace", timeout=15,
                        creationflags=util.no_window_flags(),
                    )
                    if (proc.stdout or "").strip() == "active":
                        is_active = True
                        break
                if is_active:
                    proc_cat = subprocess.run(
                        [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_UNIT],
                        capture_output=True, text=True, errors="replace", timeout=15,
                        creationflags=util.no_window_flags(),
                    )
                    p = _wsl_extract_strata_port(proc_cat.stdout)
                    if p is None:
                        proc_rel = subprocess.run(
                            [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_RELAY_UNIT],
                            capture_output=True, text=True, errors="replace", timeout=15,
                            creationflags=util.no_window_flags(),
                        )
                        p = _wsl_extract_strata_port(proc_rel.stdout)
                    if p is not None and p not in ports:
                        ports.append(p)
            except Exception:
                pass

    return ports


# the engine's own container-internal paths join the library base set: a
# sanitized project-folder mount must never land on them (section 13.2); the
# entry passes this set through the reserved/reserved_mounts parameters
SANDBOX_RESERVED_MOUNTS = _sandbox.SANDBOX_RESERVED_MOUNTS | {
    "strata", "strata-engine", "strata-engine-bin", "strata-run",
}


def sandbox_mount_path(project_dir, reserved=None):
    """the container-internal mount path of a project folder; strata's reserved
    set is the default collision check (the library session runners take the
    set as a parameter instead)"""
    return _sandbox.sandbox_mount_path(project_dir,
                                       SANDBOX_RESERVED_MOUNTS if reserved is None else reserved)


def prune_old_sandbox_images(tool, keep_tag):
    prune_old_images(tool, keep_tag, SANDBOX_IMAGE)


def prune_old_strata_sandbox_images(tool, keep_tag):
    prune_old_images(tool, keep_tag, sc_data.STRATA_SANDBOX_IMAGE)


# --- the strata tail: the engine sandbox, the isolated config, the servers ---

def strata_sandbox_image_tag(strata_version):
    return "%s:%s-%s" % (sc_data.STRATA_SANDBOX_IMAGE, util.sanitize_version_tag(strata_version) or "latest",
                         sc_data.STRATA_SANDBOX_IMAGE_REVISION)

def ensure_strata_sandbox_image(backend, tool, strata_version):
    tag = strata_sandbox_image_tag(strata_version)

    def stage():
        build = os.path.join(sc_paths.SANDBOX_DIR, "strata-build")
        os.makedirs(build, exist_ok=True)
        util.write_text_file(os.path.join(build, "Dockerfile"), sc_data.STRATA_SANDBOX_DOCKERFILE)
        return build

    return ensure_image(
        backend, tool, tag, sc_data.STRATA_SANDBOX_IMAGE, "strata-sandbox.tar",
        "Strata sandbox image", stage,
        " (the first build downloads the debian base and Python runtime packages)")
def _parse_config_component_shape(strata_config):
    if not isinstance(strata_config, dict):
        return None, "strata"
    exe = str(strata_config.get("exe") or "").strip()
    if not exe.startswith("component:"):
        return None, "strata"
    spec = exe[len("component:"):].strip()
    comp_name, _, program = spec.partition("/")
    comp_name = comp_name.strip()
    program = program.strip()
    if program.lower().endswith(".exe"):
        program = program[:-4]
    req_bin = program if program else "strata"
    if comp_name in ("", "strata-engine"):
        return None, req_bin
    if comp_name == "strata-inkling":
        return "inkling2", (program or "strata-inkling")
    if comp_name.startswith("strata-"):
        shape = comp_name[len("strata-"):].replace("-", "_")
        if shape and re.match(r"^[a-z][a-z0-9_]{1,21}[a-z0-9]$", shape) and "__" not in shape:
            default_bin = {"hy4": "strata-hy4", "inkling2": "strata-inkling", "ling32": "strata-ling32"}.get(shape, "strata")
            return shape, (program or default_bin)
    return None, req_bin
def find_linux_strata_engine_dir(strata_root, strata_config=None):
    shape, req_bin = _parse_config_component_shape(strata_config)
    comp_dir = sc_system.strata_components_dir()

    if not sc_paths.IS_WINDOWS and not shape:
        native_dir = os.path.join(strata_root, "engine")
        if os.path.isfile(os.path.join(native_dir, req_bin)):
            return native_dir

    if not shape:
        linux_dir = os.path.join(strata_root, "engine-linux")
        if os.path.isfile(os.path.join(linux_dir, req_bin)):
            return linux_dir

    search_roots = []
    if shape:
        if strata_root:
            search_roots.append(os.path.join(strata_root, "engine-feed", "shapes", shape, "engine"))
        if not sc_paths.IS_WINDOWS and comp_dir:
            search_roots.append(os.path.join(comp_dir, "shapes", shape, "engine"))
    else:
        if strata_root:
            search_roots.append(os.path.join(strata_root, "engine-feed", "engine"))
        if not sc_paths.IS_WINDOWS and comp_dir:
            search_roots.append(os.path.join(comp_dir, "engine"))

    for feed_engine_dir in search_roots:
        if not os.path.isdir(feed_engine_dir):
            continue
        candidates = sorted(
            glob.glob(os.path.join(feed_engine_dir, "*-linux-x86_64-*")),
            key=lambda p: os.path.getmtime(p),
            reverse=True,
        )
        for cand in candidates:
            if (os.path.isfile(os.path.join(cand, req_bin))
                    and os.path.isfile(os.path.join(cand, "strata"))
                    and sc_system.is_component_package_intact(cand)):
                return cand

    return None
def ensure_linux_strata_engine(strata_root, strata_config=None):
    sc_system.prune_broken_strata_components(strata_root)
    existing = find_linux_strata_engine_dir(strata_root, strata_config)
    if existing:
        console.write_skip("Linux Strata engine is ready (%s)" % existing)
        return existing

    python = sc_system.venv_python(strata_root)
    if not os.path.isfile(python):
        console.fail("Strata Python environment was not found: %s" % python)

    shape, req_bin = _parse_config_component_shape(strata_config)
    console.write_info("fetching the Linux x86_64 Strata engine for container isolation from the signed feed")

    fetch_script = (
        "import os, shutil, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, %r)\n"
        "from strata_cli import update_cmd\n"
        "from strata_control import engine_component as ec, feed as feedmod, shape_engine, signing, updater\n"
        "root = Path(%r)\n"
        "shape = %r\n"
        "store = root / 'engine-feed'\n"
        "store.mkdir(parents=True, exist_ok=True)\n"
        "state = updater.State(store)\n"
        "hw = dict(updater.detect_hardware(os.environ))\n"
        "hw['platform'] = 'linux-x86_64'\n"
        "hw['backend'] = 'cuda'\n"
        "trusted = signing.load_trusted_keys()\n"
        "source = os.environ.get(update_cmd.ENV_FEED) or state.data.get('feed_source') or update_cmd.DEFAULT_FEED\n"
        "ctx = updater.Context(components=store, source=source, trusted=trusted, hardware=hw, environ=dict(os.environ))\n"
        "feed = updater.open_feed(ctx, state)\n"
        "pool = list(feed.shape_engine(shape)) if shape else list(feed.engine)\n"
        "pkg, reasons = feedmod.select_engine(pool, hw)\n"
        "if pkg is None:\n"
        "    raise SystemExit('no linux-x86_64 engine in feed: ' + '; '.join(reasons))\n"
        "if shape:\n"
        "    dest = store / 'shapes' / shape / 'engine' / updater.folder_name(pkg)\n"
        "else:\n"
        "    dest = store / 'engine' / updater.folder_name(pkg)\n"
        "if not (dest / 'strata').is_file():\n"
        "    dl_kind = ('shape:' + shape) if shape else 'engine'\n"
        "    archive = updater._download(ctx, dl_kind, pkg.url, pkg.size, pkg.sha256, pkg.label, feed)\n"
        "    if shape:\n"
        "        stage_root, comp = shape_engine.stage_shape(ctx, feed, shape, pkg, archive)\n"
        "    else:\n"
        "        stage_root, comp = updater.stage_engine(ctx, feed, pkg, archive)\n"
        "    dest.parent.mkdir(parents=True, exist_ok=True)\n"
        "    if dest.exists():\n"
        "        shutil.rmtree(dest, ignore_errors=True)\n"
        "    shutil.move(str(comp.root), str(dest))\n"
        "    shutil.rmtree(stage_root, ignore_errors=True)\n"
        "print(str(dest))\n"
    ) % (strata_root, strata_root, shape)

    proc = subprocess.run([python, "-c", fetch_script],
                          cwd=strata_root, capture_output=True, text=True, errors="replace")

    if proc.returncode != 0:
        detail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-3:]
        console.fail("could not acquire the Linux Strata engine for container isolation (%s)."
             % (" | ".join(detail) if detail else "unknown error"),
             "Check network access or switch Strata isolation to none with: scode -Setup -StrataIsolation none")

    engine_dir = find_linux_strata_engine_dir(strata_root, strata_config)
    if not engine_dir:
        console.fail("the Linux Strata engine download completed, but the %r binary was not found." % req_bin)

    console.write_ok("Linux Strata engine ready: %s" % engine_dir)
    return engine_dir
def _norm_host_path(path_value):
    return os.path.normcase(os.path.abspath(path_value))
def _is_under_dir(child, parent):
    norm_child = _norm_host_path(child)
    norm_parent = _norm_host_path(parent)
    if norm_child == norm_parent:
        return True
    prefix = norm_parent.rstrip("\\/") + os.sep
    return norm_child.startswith(prefix)
def _rel_posix_path(child, parent):
    try:
        rel = os.path.relpath(os.path.abspath(child), os.path.abspath(parent))
    except ValueError:
        return None
    posix_rel = rel.replace("\\", "/")
    if posix_rel == ".." or posix_rel.startswith("../"):
        return None
    return posix_rel
STRATA_CONFIG_PATH_FLAGS = frozenset((
    "--native", "--pack", "--ple-gguf", "--native-dense-gguf",
    "--embd-gguf", "--expert-profile", "--mtp", "--q4-mtp", "--model", "--tokenizer",
))
def prepare_isolated_strata_config(strata_root, tag, strata_config, engine_dir, runtime_dir, log_in_container):
    os.makedirs(runtime_dir, exist_ok=True)
    safe_tag = util.sanitize_version_tag(tag) or "default"

    cfg_cwd = strata_config.get("cwd") or strata_root
    extra_dirs = []

    def _resolve_candidate(candidate, is_known_path=False):
        if not candidate or not isinstance(candidate, str):
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
            return None
        expanded = os.path.expanduser(candidate)
        if os.path.isabs(expanded):
            return os.path.abspath(expanded) if os.path.exists(expanded) else None
        if not is_known_path:
            return None
        rel_resolved = os.path.abspath(os.path.join(cfg_cwd, expanded))
        return rel_resolved if os.path.exists(rel_resolved) else None

    def _register_dir(abs_cand):
        if _is_under_dir(abs_cand, strata_root) or _is_under_dir(abs_cand, engine_dir):
            return
        mount_root = abs_cand if os.path.isdir(abs_cand) else os.path.dirname(abs_cand)
        if os.path.dirname(mount_root) == mount_root:
            return
        for existing_root in extra_dirs:
            if _is_under_dir(mount_root, existing_root):
                return
        retained = [r for r in extra_dirs if not _is_under_dir(r, mount_root)]
        extra_dirs[:] = retained + [mount_root]

    def _map_path(candidate, is_known_path=False):
        abs_cand = _resolve_candidate(candidate, is_known_path=is_known_path)
        if not abs_cand:
            return candidate
        if _is_under_dir(abs_cand, strata_root):
            rel = _rel_posix_path(abs_cand, strata_root)
            if rel is not None:
                return "/strata" if rel == "." else "/strata/" + rel
        if _is_under_dir(abs_cand, engine_dir):
            rel = _rel_posix_path(abs_cand, engine_dir)
            if rel is not None:
                return "/strata-engine" if rel == "." else "/strata-engine/" + rel

        for idx, existing_root in enumerate(extra_dirs):
            if _is_under_dir(abs_cand, existing_root):
                rel = _rel_posix_path(abs_cand, existing_root)
                if rel is not None:
                    base = "/strata-models-%d" % idx
                    return base if rel == "." else base + "/" + rel

        _register_dir(abs_cand)
        for idx, existing_root in enumerate(extra_dirs):
            if _is_under_dir(abs_cand, existing_root):
                rel = _rel_posix_path(abs_cand, existing_root)
                if rel is not None:
                    base = "/strata-models-%d" % idx
                    return base if rel == "." else base + "/" + rel
        return candidate

    # First pass to find canonical parent directories for external paths
    raw_args = list(strata_config.get("args") or [])
    raw_tokenizer = strata_config.get("tokenizer")
    if isinstance(raw_tokenizer, str) and raw_tokenizer:
        cand = _resolve_candidate(raw_tokenizer, is_known_path=True)
        if cand:
            _register_dir(cand)

    raw_qwen4_mtp = strata_config.get("qwen4_mtp")
    if isinstance(raw_qwen4_mtp, str) and raw_qwen4_mtp:
        cand = _resolve_candidate(raw_qwen4_mtp, is_known_path=True)
        if cand:
            _register_dir(cand)

    for idx, item in enumerate(raw_args):
        if not isinstance(item, str):
            continue
        if "=" in item:
            opt_name, opt_val = item.split("=", 1)
            if opt_name in STRATA_CONFIG_PATH_FLAGS:
                cand = _resolve_candidate(opt_val, is_known_path=True)
                if cand:
                    _register_dir(cand)
                continue
        prev = str(raw_args[idx - 1]) if idx > 0 else ""
        is_flag_val = prev in STRATA_CONFIG_PATH_FLAGS
        cand = _resolve_candidate(item, is_known_path=is_flag_val)
        if cand:
            _register_dir(cand)

    # Re-map with consolidated extra_dirs
    rewritten = dict(strata_config)
    raw_exe = str(strata_config.get("exe") or "")
    use_q4_lite = ("strata-q4-lite" in raw_exe
                   and os.path.isfile(os.path.join(engine_dir, "strata-q4-lite")))
    rewritten["exe"] = "/strata-engine/strata-q4-lite" if use_q4_lite else "/strata-engine/strata"
    rewritten["cwd"] = "/strata"
    rewritten["lib_dirs"] = ["/strata-engine"]
    rewritten["log"] = log_in_container

    if isinstance(raw_tokenizer, str) and raw_tokenizer:
        rewritten["tokenizer"] = _map_path(raw_tokenizer, is_known_path=True)

    if isinstance(raw_qwen4_mtp, str) and raw_qwen4_mtp:
        rewritten["qwen4_mtp"] = _map_path(raw_qwen4_mtp, is_known_path=True)

    mapped_args = []
    for idx, item in enumerate(raw_args):
        if isinstance(item, str) and "=" in item:
            opt_name, opt_val = item.split("=", 1)
            if opt_name in STRATA_CONFIG_PATH_FLAGS:
                mapped_args.append("%s=%s" % (opt_name, _map_path(opt_val, is_known_path=True)))
                continue
        prev = str(raw_args[idx - 1]) if idx > 0 else ""
        is_flag_val = prev in STRATA_CONFIG_PATH_FLAGS
        mapped_args.append(_map_path(item, is_known_path=is_flag_val) if isinstance(item, str) else item)
    rewritten["args"] = mapped_args

    config_filename = "strata-%s-isolated.json" % safe_tag
    host_config_path = os.path.join(runtime_dir, config_filename)
    util.write_text_file(host_config_path, json.dumps(rewritten, indent=2))

    mounts = [
        (validate_bind_host_path(strata_root, "Strata folder"), "/strata", True),
        (validate_bind_host_path(engine_dir, "Strata engine folder"), "/strata-engine", True),
        (validate_bind_host_path(runtime_dir, "Strata runtime folder"), "/strata-run", False),
    ]
    for idx, host_dir in enumerate(extra_dirs):
        mounts.append((validate_bind_host_path(host_dir, "model folder"), "/strata-models-%d" % idx, True))

    return "/strata-run/" + config_filename, mounts
def start_strata_host_relay(tool, port):
    valid_port = server_mod._valid_port(port)
    if valid_port is None:
        return False

    return start_relay_container(
        tool, sc_data.STRATA_SANDBOX_HOST_RELAY,
        ["--security-opt", "no-new-privileges",
         "-p", "127.0.0.1:%d:%d" % (valid_port, valid_port)],
        ["tcp-listen:%d,fork,reuseaddr" % valid_port,
         "tcp-connect:%s:%d" % (sc_data.STRATA_SANDBOX_CONTAINER, valid_port)])
def start_strata_container_server(backend_name, image_tag, strata_root, tag, strata_config, port, server_log):
    valid_port = server_mod._valid_port(port)
    if valid_port is None:
        console.fail("invalid server port for the Strata container: %r" % (port,))
    port = valid_port

    backend = CONTAINER_BACKENDS[backend_name]
    tool, detail = container_ready(backend)

    if not tool:
        fail_no_container(backend, detail)

    stop_strata_containers()

    engine_dir = ensure_linux_strata_engine(strata_root, strata_config)
    runtime_dir = os.path.join(sc_paths.SANDBOX_DIR, "strata-run")
    container_cfg_path, mounts = prepare_isolated_strata_config(
        strata_root, tag, strata_config, engine_dir, runtime_dir, "/strata-run/engine.log"
    )

    allowed_hosts = "%s,%s,%s,host.docker.internal,localhost,127.0.0.1" % (
        sc_data.STRATA_SANDBOX_CONTAINER, sc_data.STRATA_SANDBOX_HOST_RELAY, sc_data.SANDBOX_RELAY
    )

    arguments = [
        tool, "run", "--rm", "--name", sc_data.STRATA_SANDBOX_CONTAINER,
        "--network", sc_data.SANDBOX_NETWORK,
        "--hostname", sc_data.STRATA_SANDBOX_CONTAINER,
        "--security-opt", "no-new-privileges",
        "--gpus", "all",
        "--shm-size", "16g",
        "-e", "STRATA_ALLOWED_HOSTS=" + allowed_hosts,
    ]

    # the server reads $STRATA_API_KEY and requires it on every /v1 endpoint
    api_key = server_mod.load_api_key()

    if api_key:
        arguments += ["-e", "STRATA_API_KEY=" + api_key]

    for host_path, container_path, read_only in mounts:
        spec = "%s:%s%s" % (host_path, container_path, ":ro" if read_only else "")
        arguments += ["-v", spec]

    arguments += [
        image_tag,
        "sh", "-c",
        "cp /strata-engine/strata /tmp/strata && chmod +x /tmp/strata && "
        "if [ -f /strata-engine/strata-q4-lite ]; then cp /strata-engine/strata-q4-lite /tmp/strata-q4-lite && chmod +x /tmp/strata-q4-lite; fi && "
        "if [ -f /strata-engine/strata-vision ]; then cp /strata-engine/strata-vision /tmp/strata-vision && chmod +x /tmp/strata-vision; fi && "
        "sed -e 's|\"/strata-engine/strata-q4-lite\"|\"/tmp/strata-q4-lite\"|g' -e 's|\"/strata-engine/strata\"|\"/tmp/strata\"|g' \"$1\" > /tmp/strata-config.json && "
        "export LD_LIBRARY_PATH=/strata-engine:${LD_LIBRARY_PATH:-} && "
        "exec python3 /strata/serve/server.py --engine strata --config /tmp/strata-config.json --port \"$2\" --host 0.0.0.0",
        "strata-container-init",
        container_cfg_path,
        str(port),
    ]

    popen_kwargs = {}
    if sc_paths.IS_WINDOWS:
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
            arguments,
            cwd=strata_root,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            **popen_kwargs
        )
    finally:
        log_handle.close()

    # Wait briefly for the container to be created so the host relay can resolve it on sc_data.SANDBOX_NETWORK
    for _ in range(30):
        if server_process.poll() is not None:
            break
        rc, ids = util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_CONTAINER])
        if rc == 0 and ids:
            break
        time.sleep(0.5)

    if server_process.poll() is not None:
        stop_strata_containers()
        return server_process

    if not start_strata_host_relay(tool, port):
        stop_strata_containers()
        try:
            server_process.terminate()
            server_process.wait(timeout=5)
        except Exception:
            pass
        console.fail("could not start the Strata container host relay (%s) on port %d."
             % (sc_data.STRATA_SANDBOX_HOST_RELAY, port),
             "Check that port %d is free and %s can run %s."
             % (port, backend["label"], sc_data.SANDBOX_RELAY_IMAGE))

    return server_process
def ensure_wsl_strata_rootfs(wsl, distro, avx2):
    ensure_wsl_rootfs(wsl, distro, avx2)

    check = wsl_run_script(
        wsl, distro,
        "chroot '%s' python3 -c 'import numpy, jinja2, regex, yaml, tqdm, requests, PIL, psutil, certifi, urllib3' >/dev/null 2>&1"
        % sc_data.WSL_ROOTFS,
        "strata-deps-check",
    )
    if check.returncode == 0:
        console.write_skip("WSL Strata Python runtime packages are already installed in the rootfs")
        return

    console.write_info("installing Python runtime packages for Strata inside the WSL sandbox rootfs")
    install_script = (
        "set -e\n"
        "chroot '%(rootfs)s' apt-get update\n"
        "chroot '%(rootfs)s' env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "
        "python3 python3-numpy python3-jinja2 python3-regex python3-yaml python3-tqdm "
        "python3-requests python3-pil python3-psutil python3-markupsafe python3-certifi "
        "python3-urllib3 python3-idna python3-charset-normalizer libgomp1 libatomic1 libnuma1 zlib1g socat\n"
    ) % {"rootfs": sc_data.WSL_ROOTFS}

    proc = wsl_run_script(wsl, distro, install_script, "strata-deps-install")
    if proc.returncode:
        console.fail("could not install Strata Python dependencies inside the WSL rootfs (%s)."
             % (wsl_tail(proc) or "unknown error"),
             "Check network access inside %s and run the script again." % distro)

    console.write_ok("WSL Strata runtime packages installed in the sandbox rootfs")
def wsl_push_strata_runtime_files(wsl, distro, extras):
    os.makedirs(sc_paths.WSL_DIR, exist_ok=True)
    rev_relay_path = os.path.join(sc_paths.WSL_DIR, "strata-reverse-relay.py")
    util.write_text_file(rev_relay_path, sc_data.WSL_STRATA_REVERSE_RELAY_PY)

    strata_launcher_path = os.path.join(sc_paths.WSL_DIR, "launch-strata.sh")
    util.write_text_file(strata_launcher_path, sc_data.WSL_STRATA_LAUNCHER_SH)

    nspawn_wrapper = (
        "#!/bin/bash\n"
        "set -e\n"
        "export SYSTEMD_NSPAWN_UNIFIED_HIERARCHY=1\n"
        "extra=()\n"
        "if [ -f '%(extras)s' ]; then\n"
        "    while IFS= read -r line; do\n"
        "        [ -n \"$line\" ] && extra+=(\"$(printf '%%s' \"$line\" | base64 -d)\")\n"
        "    done < '%(extras)s'\n"
        "fi\n"
        "for dev in /dev/dxg /dev/nvidiactl /dev/nvidia-uvm /dev/nvidia-uvm-tools /dev/nvidia[0-9]*; do\n"
        "    [ -e \"$dev\" ] && extra+=(\"--bind=$dev\")\n"
        "done\n"
        "[ -d /usr/lib/wsl ] && extra+=(\"--bind-ro=/usr/lib/wsl:/usr/lib/wsl\")\n"
        "exec systemd-nspawn --quiet --directory=%(rootfs)s --machine=%(machine)s "
        "--register=no --private-network --bind=%(relay)s:%(relay)s \"${extra[@]}\" -- \"$@\"\n"
    ) % {
        "rootfs": sc_data.WSL_ROOTFS,
        "machine": sc_data.WSL_STRATA_MACHINE,
        "relay": sc_data.WSL_RELAY_DIR,
        "extras": sc_data.WSL_STRATA_EXTRAS_PATH,
    }
    wrapper_path = os.path.join(sc_paths.WSL_DIR, "strata-nspawn-wrapper.sh")
    util.write_text_file(wrapper_path, nspawn_wrapper)

    extras_path = os.path.join(sc_paths.WSL_DIR, "strata-extras.txt")
    extras_body = "".join("%s\n" % base64.b64encode(item.encode("utf-8")).decode("ascii") for item in extras)
    util.write_text_file(extras_path, extras_body)

    script = (
        "set -e\n"
        "mkdir -p '%(script_dir)s'\n"
        "chmod 700 '%(script_dir)s'\n"
        "tr -d '\\r' < '%(rev_relay)s' > '%(script_dir)s/strata-wsl-strata-relay.py'\n"
        "chmod 600 '%(script_dir)s/strata-wsl-strata-relay.py'\n"
        "tr -d '\\r' < '%(wrapper)s' > '%(nspawn)s'\n"
        "chmod 700 '%(nspawn)s'\n"
        "tr -d '\\r' < '%(extras_src)s' > '%(extras_dst)s'\n"
        "chmod 600 '%(extras_dst)s'\n"
        "mkdir -p '%(relay_dir)s'\n"
        "chmod 700 '%(relay_dir)s'\n"
        "mkdir -p '%(rootfs)s%(script_dir)s'\n"
        "tr -d '\\r' < '%(launcher)s' > '%(rootfs)s%(launcher_in)s'\n"
        "chmod +x '%(rootfs)s%(launcher_in)s'\n"
    ) % {
        "rev_relay": wsl_wslpath_quoted(rev_relay_path),
        "wrapper": wsl_wslpath_quoted(wrapper_path),
        "nspawn": sc_data.WSL_STRATA_NSPAWN_SCRIPT,
        "extras_src": wsl_wslpath_quoted(extras_path),
        "extras_dst": sc_data.WSL_STRATA_EXTRAS_PATH,
        "relay_dir": sc_data.WSL_RELAY_DIR,
        "rootfs": sc_data.WSL_ROOTFS,
        "script_dir": sc_data.WSL_SCRIPT_DIR,
        "launcher": wsl_wslpath_quoted(strata_launcher_path),
        "launcher_in": sc_data.WSL_STRATA_LAUNCHER_PATH,
    }

    try:
        proc = wsl_run_script(wsl, distro, script, "strata-runtime")
    finally:
        try:
            os.remove(extras_path)
        except OSError:
            pass
    if proc.returncode:
        console.fail("the WSL Strata sandbox runtime files could not be prepared (%s)."
             % (wsl_tail(proc) or "unknown error"))
def wsl_stop_strata_relay(wsl, distro):
    try:
        subprocess.run([wsl, "-d", distro, "-u", "root", "--", "systemctl", "stop", sc_data.WSL_STRATA_RELAY_UNIT],
                       capture_output=True, text=True, errors="replace", timeout=15)
    except Exception:
        pass
def wsl_start_strata_relay(wsl, distro, port):
    valid_port = server_mod._valid_port(port)
    if valid_port is None:
        console.fail("invalid server port for the WSL Strata relay: %r" % (port,))
    wsl_stop_strata_relay(wsl, distro)
    proc = subprocess.run([
        wsl, "-d", distro, "-u", "root", "--",
        "systemd-run", "--collect", "--unit", sc_data.WSL_STRATA_RELAY_UNIT,
        "python3", "%s/strata-wsl-strata-relay.py" % sc_data.WSL_SCRIPT_DIR, sc_data.WSL_RELAY_DIR, str(valid_port),
    ], capture_output=True, text=True, errors="replace", timeout=60)

    if proc.returncode:
        console.fail("the WSL Strata reverse relay could not be started (%s)." % (wsl_tail(proc) or "unknown error"),
             "Check that port %d is free inside WSL (%s) and run the script again." % (valid_port, distro))

    # a single sleep + is-active check can false-fail on a slow disk and misses a
    # relay that dies a second later: poll for a few seconds and require the unit
    # to stay active, so both a slow start and an immediate exit are handled
    ever_active = False
    still_active = False

    for _attempt in range(12):
        time.sleep(0.5)
        active = False
        try:
            active_proc = subprocess.run(
                [wsl, "-d", distro, "-u", "root", "--",
                 "systemctl", "is-active", sc_data.WSL_STRATA_RELAY_UNIT],
                capture_output=True, text=True, errors="replace", timeout=15,
            )
            active = (active_proc.stdout or "").strip() == "active"
        except Exception:
            pass

        if active:
            ever_active = True
            still_active = True
        elif ever_active:
            still_active = False
            break

    if not still_active:
        wsl_stop_strata_relay(wsl, distro)
        detail = ("it exited shortly after starting" if ever_active
                  else "it never became active")
        console.fail("the WSL Strata reverse relay %s (port %d may already be in use)." % (detail, valid_port),
             "Check that port %d is free inside WSL (%s) and run the script again." % (valid_port, distro))
def start_strata_wsl_server(handle, strata_root, tag, strata_config, port, server_log):
    valid_port = server_mod._valid_port(port)
    if valid_port is None:
        console.fail("invalid server port for the WSL Strata server: %r" % (port,))
    port = valid_port

    wsl, distro = handle["wsl"], handle["distro"]

    stop_strata_wsl()

    safe_tag = util.sanitize_version_tag(tag) or "default"
    engine_dir = ensure_linux_strata_engine(strata_root, strata_config)
    runtime_dir = os.path.join(sc_paths.WSL_DIR, "strata-run")
    container_cfg_path, mounts = prepare_isolated_strata_config(
        strata_root, safe_tag, strata_config, engine_dir, runtime_dir, "/strata-run/engine.log"
    )

    stage_engine_script = (
        "set -e\n"
        "mkdir -p '%(rootfs)s/strata-engine-bin'\n"
        "cp -f '%(eng)s/'* '%(rootfs)s/strata-engine-bin/' 2>/dev/null || true\n"
        "chmod +x '%(rootfs)s/strata-engine-bin/strata'\n"
        "[ -f '%(rootfs)s/strata-engine-bin/strata-q4-lite' ] && chmod +x '%(rootfs)s/strata-engine-bin/strata-q4-lite' || true\n"
        "[ -f '%(rootfs)s/strata-engine-bin/strata-vision' ] && chmod +x '%(rootfs)s/strata-engine-bin/strata-vision' || true\n"
        "[ -x '%(rootfs)s/strata-engine-bin/strata' ]\n"
    ) % {"rootfs": sc_data.WSL_ROOTFS, "eng": wsl_wslpath_quoted(engine_dir)}
    proc = wsl_run_script(wsl, distro, stage_engine_script, "stage-strata-engine")
    if proc.returncode:
        console.fail("could not stage the Linux Strata engine into the WSL sandbox (%s)."
             % (wsl_tail(proc) or "unknown error"))

    # Point exe and lib_dirs to /strata-engine-bin inside rootfs so bind-mounted drvfs noexec/chmod never blocks execution
    rewritten_path = os.path.join(runtime_dir, "strata-%s-isolated.json" % safe_tag)
    rewritten_cfg = util.read_json(rewritten_path) or {}
    if rewritten_cfg.get("exe") == "/strata-engine/strata-q4-lite":
        rewritten_cfg["exe"] = "/strata-engine-bin/strata-q4-lite"
    else:
        rewritten_cfg["exe"] = "/strata-engine-bin/strata"
    rewritten_cfg["lib_dirs"] = ["/strata-engine-bin", "/usr/lib/wsl/lib"]
    util.write_text_file(rewritten_path, json.dumps(rewritten_cfg, indent=2))

    extras = [
        "--setenv=LD_LIBRARY_PATH=/strata-engine-bin:/usr/lib/wsl/lib",
        "--setenv=PATH=/usr/lib/wsl/lib:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv=STRATA_ALLOWED_HOSTS=localhost,127.0.0.1,host.docker.internal,%s" % sc_data.SANDBOX_RELAY,
    ]

    # the server reads $STRATA_API_KEY and requires it on every /v1 endpoint
    api_key = server_mod.load_api_key()

    if api_key:
        extras.append("--setenv=STRATA_API_KEY=%s" % api_key)

    for host_path, container_path, read_only in mounts:
        if container_path == "/strata-engine":
            continue
        flag = "--bind-ro" if read_only else "--bind"
        extras.append("%s=%s:%s" % (flag, nspawn_escape_bind_path(wsl_wslpath(host_path)), container_path))

    wsl_push_strata_runtime_files(wsl, distro, extras)
    wsl_start_strata_relay(wsl, distro, port)

    popen_kwargs = {}
    if sc_paths.IS_WINDOWS:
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
            [wsl, "-d", distro, "-u", "root", "--",
             "systemd-run", "--wait", "--pipe", "--collect", "--unit", sc_data.WSL_STRATA_UNIT,
             "bash", sc_data.WSL_STRATA_NSPAWN_SCRIPT, sc_data.WSL_STRATA_LAUNCHER_PATH, str(port), container_cfg_path],
            cwd=strata_root,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            **popen_kwargs
        )
    except Exception:
        wsl_stop_strata_relay(wsl, distro)
        raise
    finally:
        log_handle.close()

    return server_process
