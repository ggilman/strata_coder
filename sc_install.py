# install, update, and setup-invocation helpers for strata-coder

import glob
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import sys
if sys.platform == "win32":
    import winreg
    import msvcrt
import sc_console
import sc_data
import sc_paths
import sc_sandbox
import sc_system
import sc_util

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_SAFE_UNQUOTED_ARG_RE = re.compile(r"[A-Za-z0-9._:/=-]+\Z")


def _clean_process_line(line):
    cleaned = _ANSI_ESCAPE_RE.sub("", str(line or "").rstrip("\r\n"))
    return sc_console._console_safe(cleaned)


def _terminate_process_tree(process):
    if process is None or process.poll() is not None:
        return
    if sc_paths.IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill.exe", "/T", "/F", "/PID", str(process.pid)],
                capture_output=True,
                timeout=15,
            )
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
    try:
        process.wait(timeout=5)
    except Exception:
        pass


def _norm_compare_path(path):
    if not isinstance(path, str) or not path.strip():
        return ""
    return os.path.normcase(os.path.abspath(os.path.expanduser(path.strip())))


def _safe_cli_path(path):
    norm = os.path.normpath(str(path))
    if sc_paths.IS_WINDOWS and norm.endswith("\\"):
        return norm + "."
    return norm


def install_ripgrep(release):
    release = sc_util.install_tool_from_release(
        "BurntSushi/ripgrep", release, sc_paths.RG_ASSET_FILTER,
        "rg.exe" if sc_paths.IS_WINDOWS else "rg", sc_paths.RG_EXE, "ripgrep",
        "OpenCode content search will be slower")

    if not release or not isinstance(release, dict):
        return False

    tag_name = str(release.get("tag_name") or "").strip()
    if tag_name and sc_util.is_safe_version(tag_name):
        sc_util.save_state({"RipgrepVersion": tag_name})

    sc_console.write_ok("ripgrep %s is ready at %s" % (tag_name or "unknown", sc_paths.RG_EXE))

    return True


def delete_strata_engine(root, data_dir):
    deleted = []
    failed = []

    engine_names = set(
        ("strata.exe", "strata-q4-lite.exe", "strata-inkling.exe", "strata-hy4.exe", "strata-ling32.exe",
         "strata", "strata-q4-lite", "strata-inkling", "strata-hy4", "strata-ling32")
        if sc_paths.IS_WINDOWS else
        ("strata", "strata-q4-lite", "strata-inkling", "strata-hy4", "strata-ling32")
    )
    targets = []
    pkg_dirs_to_remove = []
    seen = set()
    seen_dirs = set()

    comp_dir = sc_system.strata_components_dir()
    norm_comp_dir = _norm_compare_path(comp_dir) if comp_dir else None

    for base in (root, strata_install_dir(root), data_dir, comp_dir):
        if not base or not isinstance(base, str) or not os.path.isdir(base) or os.path.islink(base):
            continue
        is_comp_base = bool(norm_comp_dir and _norm_compare_path(base) == norm_comp_dir)
        for current_dir, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current_dir, d))]
            if "engine-component.json" in files:
                norm_parent = os.path.normcase(current_dir)
                if is_comp_base or "engine-feed" in norm_parent:
                    norm_dir = _norm_compare_path(current_dir)
                    if norm_dir and norm_dir not in seen_dirs and sc_util._is_within_directory(base, current_dir):
                        seen_dirs.add(norm_dir)
                        pkg_dirs_to_remove.append(current_dir)
                    dirs[:] = []
                    continue
            for name in files:
                if name not in engine_names:
                    continue
                path = os.path.join(current_dir, name)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                if not sc_util._is_within_directory(base, path):
                    continue
                norm_path = _norm_compare_path(path)
                if not norm_path or norm_path in seen:
                    continue
                if not name.endswith(".exe") and sc_paths.IS_WINDOWS:
                    norm_parent = os.path.normcase(current_dir)
                    if "engine" not in norm_parent and "linux" not in norm_parent:
                        continue
                if not sc_paths.IS_WINDOWS and not os.access(path, os.X_OK):
                    continue
                seen.add(norm_path)
                targets.append(path)
                for companion in ("engine-component.json", "BUILD.json"):
                    comp_path = os.path.join(current_dir, companion)
                    norm_comp = _norm_compare_path(comp_path)
                    if (norm_comp and norm_comp not in seen
                            and os.path.isfile(comp_path) and not os.path.islink(comp_path)
                            and sc_util._is_within_directory(base, comp_path)):
                        seen.add(norm_comp)
                        targets.append(comp_path)

    for path in targets:
        try:
            os.remove(path)
            deleted.append(path)
        except OSError as exc:
            failed.append("%s (%s)" % (path, exc.strerror or exc))

    for pkg_dir in pkg_dirs_to_remove:
        try:
            shutil.rmtree(pkg_dir)
            deleted.append(pkg_dir)
        except OSError as exc:
            failed.append("%s (%s)" % (pkg_dir, exc.strerror or exc))

    sc_system.prune_broken_strata_components(root or strata_install_dir(root))

    return deleted, failed


def test_setup_drift(root, tag, context_tokens, kv_quant, data_dir):
    if not root or not tag:
        return False

    config = sc_util.read_json(os.path.join(root, "strata-%s.json" % tag))

    if not config or not config.get("args"):
        return False

    current_context = (sc_system.get_config_arg_value(config, "--max-context")
                       or sc_system.get_config_arg_value(config, "--max-ctx"))
    current_kv = sc_system.get_config_arg_value(config, "--kv")

    target_ctx = sc_util.get_int_setting(context_tokens, 0)
    if target_ctx > 0 and sc_util.get_int_setting(current_context, 0) != target_ctx:
        return True

    if kv_quant and str(current_kv or "").strip().lower() != str(kv_quant).strip().lower():
        return True

    if not sc_system.test_strata_model_files(config, root):
        return True

    cwd = config.get("cwd") or root or ""

    def resolve_cfg_path(raw):
        if not isinstance(raw, str) or not raw:
            return None
        expanded = os.path.expanduser(raw)
        if os.path.isabs(expanded):
            return expanded
        return os.path.abspath(os.path.join(cwd, expanded)) if cwd else os.path.abspath(expanded)

    # the model folder is baked into the engine's model paths; a different
    # folder (or model files that went missing) needs a reconfigure
    native = resolve_cfg_path(sc_system.get_config_arg_value(config, "--native"))

    if native and data_dir:
        if not os.path.isfile(native) or not sc_system.path_is_under(native, data_dir):
            return True

    model_file = resolve_cfg_path(sc_system.get_config_arg_value(config, "--model"))

    if model_file and data_dir:
        if not os.path.isfile(model_file) or not sc_system.path_is_under(model_file, data_dir):
            return True

    pack = resolve_cfg_path(sc_system.get_config_arg_value(config, "--pack"))

    if pack and data_dir:
        if not os.path.isdir(pack) or not sc_system.path_is_under(pack, data_dir):
            return True

    return False


def strata_install_dir(root):
    """Top-level Strata folder (parent of terminal/ in 0.2.16+ layout, or root itself)."""
    if not root or not isinstance(root, str):
        return root
    norm = os.path.normpath(root)
    if os.path.basename(norm).lower() == "terminal":
        parent = os.path.dirname(norm)
        if parent and parent != norm:
            return parent
    return norm


def strata_setup_script(root):
    """Path to START-HERE.bat / setup.sh in root or its parent Strata folder."""
    if not root or not isinstance(root, str):
        return ""
    marker = "START-HERE.bat" if sc_paths.IS_WINDOWS else "setup.sh"
    norm = os.path.normpath(root)
    direct = os.path.join(norm, marker)
    if os.path.isfile(direct):
        return direct
    parent = os.path.dirname(norm)
    parent_script = os.path.join(parent, marker)
    if parent and parent != norm and os.path.isfile(parent_script):
        return parent_script
    return direct


def get_strata_version(root, state):
    for candidate in (root, strata_install_dir(root)):
        if not candidate or not isinstance(candidate, str):
            continue
        match = re.match(r"^strata-(v[\d.]+(?:-[A-Za-z0-9._-]+)?)$",
                         os.path.basename(os.path.normpath(candidate)))
        if match and sc_util.is_safe_version(match.group(1)):
            return match.group(1)

    if isinstance(state, dict) and root:
        state_root = _norm_compare_path(state.get("StrataRoot"))
        state_ver = str(state.get("StrataVersion") or "").strip()
        if state_root and state_ver and sc_util.is_safe_version(state_ver):
            if state_root in (_norm_compare_path(root), _norm_compare_path(strata_install_dir(root))):
                return state_ver

    return "unknown"


def install_strata_code(version):
    if not sc_util.is_safe_version(version):
        sc_console.fail("the Strata release tag '%s' is not a usable version string." % version,
             "Report this to the Strata maintainer; refusing to unpack it.")

    destination = os.path.join(sc_paths.APP_DIR, "strata-%s" % version)
    existing = sc_system.resolve_strata_root(destination)

    if existing:
        return existing

    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, "strata-%s.zip" % version)

    try:
        sc_util.download_file(
            "https://github.com/%s/archive/refs/tags/%s.zip" % (sc_data.STRATA_REPO, version),
            zip_path)
    except Exception as exc:
        sc_console.fail("could not download Strata %s (%s)" % (version, exc),
             "Check network access and run the script again.")

    shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)

    try:
        sc_util.extract_archive(zip_path, sc_paths.UNPACK_DIR)
    except Exception as exc:
        shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        sc_console.fail("the Strata archive is damaged (%s); it was removed." % exc,
             "Run the script again to download a fresh copy.")

    inner = None
    try:
        for name in sorted(os.listdir(sc_paths.UNPACK_DIR)):
            candidate = os.path.join(sc_paths.UNPACK_DIR, name)
            if os.path.isdir(candidate) and not os.path.islink(candidate):
                inner = candidate
                break
    except OSError:
        inner = None

    marker = ("START-HERE.bat" if sc_paths.IS_WINDOWS else "setup.sh")
    marker_path = os.path.join(inner, marker) if inner else ""

    if (not inner
            or not sc_system.resolve_strata_root(inner)
            or os.path.islink(marker_path)
            or not os.path.isfile(marker_path)):
        shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        sc_console.fail("the Strata %s archive does not contain expected setup files." % version,
             "Run the script again. If it repeats, verify the Strata release.")

    try:
        shutil.rmtree(destination, ignore_errors=True)
        shutil.move(inner, destination)
    except Exception as exc:
        shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
        sc_console.fail("could not move Strata %s into %s (%s)." % (version, destination, exc),
             "Close any running Strata processes and run the script again.")

    shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
    if os.path.isfile(zip_path):
        try:
            os.remove(zip_path)
        except OSError:
            pass

    return sc_system.resolve_strata_root(destination) or destination


def invoke_strata_setup(root, arguments):
    sc_system.prune_broken_strata_components(root)
    script = strata_setup_script(root)
    if not script or not os.path.isfile(script):
        sc_console.write_warn("Strata setup script was not found: %s" % (script or root))
        return 1

    script_dir = os.path.dirname(script) or root
    if not script_dir or not os.path.isdir(script_dir):
        sc_console.write_warn("Strata setup directory does not exist: %s" % script_dir)
        return 1

    # the offline dead proxy must not block the engine and model downloads;
    # isolation resumes when OpenCode starts after this step
    env = sc_sandbox.without_sinkhole_proxy(os.environ)

    str_args = []
    for item in [script] + list(arguments or []):
        text = str(item)
        if any(ch in text for ch in ('"', "\r", "\n", "\x00")):
            sc_console.write_warn("refusing to pass unsafe character in setup argument")
            return 1
        str_args.append(text)

    if sc_paths.IS_WINDOWS:
        tokens = []
        for idx, val in enumerate(str_args):
            key = "_SC_SETUP_ARG_%d" % idx
            env[key] = _safe_cli_path(val) if idx > 0 and val.endswith("\\") else val
            if idx == 0 or not _SAFE_UNQUOTED_ARG_RE.match(val):
                tokens.append('"%' + key + '%"')
            else:
                tokens.append("%" + key + "%")
        command = 'cmd.exe /d /v:off /s /c "' + " ".join(tokens) + '"'
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP") else 0
        popen_kwargs = dict(creationflags=creationflags)
    else:
        command = ["sh", "--", str_args[0]] + str_args[1:]
        popen_kwargs = dict(start_new_session=True)

    popen_kwargs["env"] = env

    try:
        process = subprocess.Popen(
            command,
            cwd=script_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **popen_kwargs
        )
    except OSError as exc:
        sc_console.write_warn("could not start Strata setup (%s)" % exc)
        return 1

    last_progress = 0.0

    # A stalled engine download can print nothing for a long time; a wedged process
    # prints nothing forever. A reader thread feeds lines through a queue so the main
    # loop can heartbeat during silence and give up after a long quiet stretch instead
    # of hanging with a frozen terminal.
    SETUP_NO_OUTPUT_GIVEUP = 1800   # seconds of total silence before killing the run
    SETUP_HEARTBEAT_EVERY = 90      # seconds of silence between "still working" notes

    lines = queue.Queue()

    def _pump_stdout():
        try:
            for raw_line in iter(process.stdout.readline, ""):
                lines.put(raw_line)
        except Exception:
            pass
        finally:
            lines.put(None)

    pump = threading.Thread(target=_pump_stdout, daemon=True)
    pump.start()

    started = time.time()
    last_output = started
    last_beat = started
    stalled = False

    try:
        while True:
            try:
                raw_line = lines.get(timeout=5)
            except queue.Empty:
                raw_line = None

            now = time.time()

            if raw_line is None:
                if process.poll() is not None and lines.empty():
                    break
            else:
                last_output = now

                line = _clean_process_line(raw_line)

                if re.search(r"has to be compiled|Install them now\?|Windows will ask for permission", line):
                    _terminate_process_tree(process)

                    sc_console.fail("Strata has no ready-made engine for this GPU and is requesting build tools "
                         "that require administrator rights.",
                         "On a system where you have administrator rights, run %s manually."
                         % script)

                if re.search(r"\d+%\|", line) or re.search(r"[\d.]+\s*[MG]B/s", line):
                    # tqdm-style progress spam: forward at most one such line per 5s
                    if now - last_progress < 5:
                        continue
                    last_progress = now

                if line.strip():
                    sc_console._emit(None, "    | " + line)

            # silence watchdog: heartbeat while quiet, give up on a wedged process
            if now - last_output >= SETUP_HEARTBEAT_EVERY:
                if now - last_output >= SETUP_NO_OUTPUT_GIVEUP and process.poll() is None:
                    stalled = True
                    sc_console.write_warn("Strata setup produced no output for %d minutes; "
                          "it looks wedged, so the run is being stopped"
                          % int((now - last_output) // 60))
                    _terminate_process_tree(process)
                    break
                if now - last_beat >= SETUP_HEARTBEAT_EVERY:
                    last_beat = now
                    sc_console.write_info("Strata setup is still working (no output for %d seconds; "
                          "large engine or model downloads can be quiet for a while)"
                          % int(now - last_output))

        # drain anything that arrived while we were deciding to stop
        while True:
            try:
                raw_line = lines.get_nowait()
            except queue.Empty:
                break
            if raw_line is None:
                continue
            line = _clean_process_line(raw_line)
            if line.strip():
                sc_console._emit(None, "    | " + line)

        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            _terminate_process_tree(process)

        if stalled:
            return 1

        return process.returncode if process.returncode is not None else 1
    finally:
        _terminate_process_tree(process)
        try:
            process.stdout.close()
        except Exception:
            pass


def get_setup_args(variant, directory, server_port, context_tokens, kv_quant, gguf_dir):
    port_num = sc_util.get_int_setting(server_port, sc_data.DEFAULT_PORT)
    if port_num <= 0:
        port_num = sc_data.DEFAULT_PORT

    arguments = [
        "--family", str(variant["family"]),
        "--model", str(variant["model"]),
        "--vision", "no",
        "--data-dir", _safe_cli_path(directory),
        "--port", str(port_num),
        "--no-browser",
        "--no-start",
        "--yes",
    ]

    ctx_num = sc_util.get_int_setting(context_tokens, 0)
    if ctx_num > 0:
        arguments += ["--context", str(ctx_num)]

    if kv_quant:
        arguments += ["--kv", str(kv_quant).strip()]

    if gguf_dir:
        arguments += ["--gguf-dir", _safe_cli_path(gguf_dir)]

    return arguments


def invoke_model_tuning(root, config_path, mode):
    if not root or not config_path or not mode:
        return False

    mode_str = str(mode).strip()
    if not mode_str or mode_str.startswith("-") or any(ch in mode_str for ch in ("\r", "\n", "\x00")):
        return False

    python = sc_system.venv_python(root)
    strata_py = os.path.join(root, "strata.py")

    if not os.path.isfile(python) or not os.path.isfile(strata_py) or not os.path.isfile(config_path):
        return False

    env = sc_sandbox.without_sinkhole_proxy(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    if sc_paths.IS_WINDOWS:
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP") else 0
        popen_kwargs = dict(creationflags=creationflags)
    else:
        popen_kwargs = dict(start_new_session=True)

    try:
        process = subprocess.Popen(
            [python, strata_py, "tune", "auto", config_path, "--mode", mode_str],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            **popen_kwargs)
    except OSError as exc:
        sc_console.write_warn("could not start Strata model tuning (%s)" % exc)
        return False

    try:
        for raw_line in iter(process.stdout.readline, ""):
            line = _clean_process_line(raw_line)

            if line.strip():
                sc_console._emit(None, "    | " + line)

        process.wait()
    finally:
        _terminate_process_tree(process)
        try:
            process.stdout.close()
        except Exception:
            pass

    return process.returncode == 0


def invoke_model_setup(root, variant, directory, server_port, context_tokens, kv_quant, gguf_dir, tag,
                       tune=None):
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as exc:
        sc_console.write_warn("could not create model folder %s (%s)" % (directory, exc))
        return 1, False

    exit_code = invoke_strata_setup(
        root, get_setup_args(variant, directory, server_port, context_tokens, kv_quant, gguf_dir))

    configured = (exit_code == 0) and sc_system.test_strata_config(root, tag)

    if tune and configured:
        if not invoke_model_tuning(root, os.path.join(root, "strata-%s.json" % tag), tune):
            sc_console.write_warn("the tuning did not finish; the model runs with its standard settings")

    return exit_code, configured
