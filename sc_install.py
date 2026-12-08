# install, update, and setup-invocation helpers for strata-coder

import glob
import os
import re
import shutil
import signal
import subprocess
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

def install_ripgrep(release):
    release = sc_util.install_tool_from_release(
        "BurntSushi/ripgrep", release, sc_data.RG_ASSET_FILTER,
        "rg.exe" if sc_paths.IS_WINDOWS else "rg", sc_paths.RG_EXE, "ripgrep",
        "OpenCode content search will be slower")

    if not release:
        return False

    sc_util.save_state({"RipgrepVersion": release["tag_name"]})

    sc_console.write_ok("ripgrep %s is ready at %s" % (release["tag_name"], sc_paths.RG_EXE))

    return True
def delete_strata_engine(root, data_dir):
    deleted = []
    failed = []

    engine_names = ("strata.exe", "strata") if sc_paths.IS_WINDOWS else ("strata",)
    targets = []

    for base in (root, data_dir):
        if not base or not os.path.isdir(base):
            continue
        for name in engine_names:
            for path in glob.glob(os.path.join(base, "**", name), recursive=True):
                if not os.path.isfile(path) or path in targets:
                    continue
                if name == "strata" and sc_paths.IS_WINDOWS:
                    norm_parent = os.path.normcase(os.path.dirname(path))
                    if "engine" not in norm_parent and "linux" not in norm_parent:
                        continue
                if not sc_paths.IS_WINDOWS and not os.access(path, os.X_OK):
                    continue
                targets.append(path)

    for path in targets:
        try:
            os.remove(path)
            deleted.append(path)
        except OSError as exc:
            failed.append("%s (%s)" % (path, exc.strerror or exc))

    return deleted, failed
def test_setup_drift(root, tag, context_tokens, kv_quant, data_dir):
    config = sc_util.read_json(os.path.join(root, "strata-%s.json" % tag))

    if not config or not config.get("args"):
        return False

    current_context = sc_system.get_config_arg_value(config, "--max-context")
    current_kv = sc_system.get_config_arg_value(config, "--kv")

    if context_tokens and str(current_context) != str(context_tokens):
        return True

    if kv_quant and str(current_kv or "").lower() != str(kv_quant).lower():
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

    pack = resolve_cfg_path(sc_system.get_config_arg_value(config, "--pack"))

    if pack and data_dir:
        if not os.path.isdir(pack) or not sc_system.path_is_under(pack, data_dir):
            return True

    return False
def get_strata_version(root, state):
    match = re.match(r"^strata-(v[\d.]+)$", os.path.basename(root))

    if match:
        return match.group(1)

    if state and state.get("StrataRoot") == root and state.get("StrataVersion"):
        return state["StrataVersion"]

    return "unknown"
def install_strata_code(version):
    if not sc_util.is_safe_version(version):
        sc_console.fail("the Strata release tag '%s' is not a usable version string." % version,
             "Report this to the Strata maintainer; refusing to unpack it.")

    destination = os.path.join(sc_paths.APP_DIR, "strata-%s" % version)

    if os.path.isfile(os.path.join(destination, "setup.py")):
        return destination

    if sc_util.network_disabled():
        sc_console.fail("Strata %s is not installed and the no-network switch is on." % version,
             "Install it from an offline bundle (reconstruct.py), or turn the switch off: scode -NoNetwork off")

    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, "strata-%s.zip" % version)
    integrity = sc_util.load_integrity()
    pinned_tree = integrity.pinned_hash(sc_util.load_pins(), "strata", version, "tree")

    if not pinned_tree and not sc_util.unpinned_allowed():
        sc_console.fail("Strata %s is not pinned in pins.json (strata.versions.%s.tree), so it is not downloaded."
             % (version, version),
             "This zip is the root of trust for Strata's own model hashes. Download it on a trusted PC, run "
             "scode -PinHash <zip>, check it, and add the tree digest to pins.json.")

    try:
        sc_util.download_file(
            "https://github.com/Niko1221/Strata/archive/refs/tags/%s.zip" % version, zip_path)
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

    inner = next((d for d in sorted(glob.glob(os.path.join(sc_paths.UNPACK_DIR, "*"))) if os.path.isdir(d)), None)

    marker = ("START-HERE.bat" if sc_paths.IS_WINDOWS else "setup.sh")

    if (not inner
            or not os.path.isfile(os.path.join(inner, "setup.py"))
            or not os.path.isfile(os.path.join(inner, marker))):
        shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        sc_console.fail("the Strata %s archive does not contain expected setup files." % version,
             "Run the script again. If it repeats, verify the Strata release.")

    tree = integrity.tree_digest(inner)

    if pinned_tree and tree != pinned_tree:
        shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        sc_console.fail("the Strata %s source does not match its pinned digest (pinned %s, downloaded %s); it was removed."
             % (version, pinned_tree, tree),
             "Do not use this download. Check the release before changing pins.json.")

    if pinned_tree:
        sc_console.write_ok("Strata %s source matches its pinned digest" % version)
    else:
        sc_console.write_warn("Strata %s is not pinned in pins.json (STRATA_ALLOW_UNPINNED=1): tree digest %s"
                   % (version, tree))

    shutil.rmtree(destination, ignore_errors=True)

    shutil.move(inner, destination)

    shutil.rmtree(sc_paths.UNPACK_DIR, ignore_errors=True)
    if os.path.isfile(zip_path):
        os.remove(zip_path)

    return destination
def model_source(saved=None):
    """-ModelSource: ("url", "https://...") for a site mirror of Hugging Face (Strata reads HF_ENDPOINT),
    ("folder", path) for a folder of approved GGUF files (Strata's --gguf-dir), or None."""
    saved = sc_util.read_json(sc_paths.SETUP_PATH) if saved is None else saved
    value = str((saved or {}).get("modelSource") or "").strip() if isinstance(saved, dict) else ""

    if not value:
        return None

    if re.match(r"^https?://", value, re.IGNORECASE):
        return ("url", value.rstrip("/"))

    return ("folder", os.path.abspath(os.path.expanduser(value)))


def strata_setup_env():
    """The environment Strata's setup and tuner run in. With -ModelSource <url>, HF_ENDPOINT points at the
    site's mirror. With the no-network switch on, every proxy variable points at a dead local port (only
    loopback and the mirror stay reachable), Hugging Face is offline, and STRATA_ALLOW_UNPINNED is dropped."""
    env = sc_sandbox.without_sinkhole_proxy(os.environ)
    source = model_source()
    # Never report usage to Hugging Face, online or not.
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"

    if source and source[0] == "url":
        env["HF_ENDPOINT"] = source[1]

    if sc_util.network_disabled():
        no_proxy = sc_sandbox.OFFLINE_NO_PROXY

        if source and source[0] == "url":
            host = re.sub(r"^https?://", "", source[1], flags=re.IGNORECASE).split("/", 1)[0].split(":", 1)[0]
            no_proxy += "," + host
        else:
            env["HF_HUB_OFFLINE"] = "1"

        for name in sc_sandbox.SINKHOLE_PROXY_NAMES:
            env[name] = sc_sandbox.OFFLINE_PROXY_URL
            env[name.lower()] = sc_sandbox.OFFLINE_PROXY_URL

        env["NO_PROXY"] = no_proxy
        env["no_proxy"] = no_proxy
        env.pop("STRATA_ALLOW_UNPINNED", None)

    return env


def invoke_strata_setup(root, arguments):
    if sc_paths.IS_WINDOWS:
        command = ["cmd.exe", "/d", "/c", os.path.join(root, "START-HERE.bat")] + arguments
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP") else 0
        popen_kwargs = dict(creationflags=creationflags)
    else:
        command = ["sh", os.path.join(root, "setup.sh")] + arguments
        popen_kwargs = dict(start_new_session=True)

    # the offline dead proxy must not block the engine and model downloads;
    # isolation resumes when OpenCode starts after this step (unless -NoNetwork is on: strata_setup_env)
    popen_kwargs["env"] = strata_setup_env()

    process = subprocess.Popen(
        command,
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        **popen_kwargs
    )

    last_progress = 0.0

    try:
        for line in iter(process.stdout.readline, ""):
            line = line.rstrip("\r\n")

            if re.search(r"has to be compiled|Install them now\?|Windows will ask for permission", line):
                if sc_paths.IS_WINDOWS:
                    subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(process.pid)],
                                   capture_output=True)
                else:
                    try:
                        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                    except OSError:
                        process.kill()

                sc_console.fail("Strata has no ready-made engine for this GPU and is requesting build tools "
                     "that require administrator rights.",
                     "On a system where you have administrator rights, run %s manually."
                     % os.path.join(root, "START-HERE.bat" if sc_paths.IS_WINDOWS else "setup.sh"))

            if re.search(r"\d+%\|", line) or re.search(r"[\d.]+\s*[MG]B/s", line):
                if time.time() - last_progress < 5:
                    continue
                last_progress = time.time()

            if line.strip():
                sc_console._emit(None, "    | " + line)

        process.wait()

        return process.returncode
    finally:
        try:
            process.stdout.close()
        except Exception:
            pass
def get_setup_args(variant, directory, server_port, context_tokens, kv_quant, gguf_dir):
    arguments = [
        "--family", variant["family"],
        "--model", variant["model"],
        "--vision", "no",
        "--data-dir", directory,
        "--port", str(server_port),
        "--no-browser",
        "--no-start",
        "--yes",
    ]

    if context_tokens and sc_util.get_int_setting(context_tokens, 0) > 0:
        arguments += ["--context", str(context_tokens)]

    if kv_quant:
        arguments += ["--kv", kv_quant]

    if gguf_dir:
        arguments += ["--gguf-dir", gguf_dir]

    return arguments
def invoke_model_tuning(root, config_path, mode):
    python = sc_system.venv_python(root)

    if not os.path.isfile(python) or not os.path.isfile(os.path.join(root, "strata.py")):
        return False

    env = strata_setup_env()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    if sc_paths.IS_WINDOWS:
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP") else 0
        popen_kwargs = dict(creationflags=creationflags)
    else:
        popen_kwargs = dict(start_new_session=True)

    process = subprocess.Popen(
        [python, os.path.join(root, "strata.py"), "tune", "auto", config_path,
         "--mode", mode],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        **popen_kwargs)

    try:
        for line in iter(process.stdout.readline, ""):
            line = line.rstrip("\r\n")

            if line.strip():
                sc_console._emit(None, "    | " + line)

        process.wait()
    finally:
        if process.poll() is None:
            if sc_paths.IS_WINDOWS:
                subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(process.pid)],
                               capture_output=True)
            else:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except OSError:
                    process.kill()
            try:
                process.wait(timeout=5)
            except Exception:
                pass
        try:
            process.stdout.close()
        except Exception:
            pass

    return process.returncode == 0
def invoke_model_setup(root, variant, directory, server_port, context_tokens, kv_quant, gguf_dir, tag,
                       tune=None):
    os.makedirs(directory, exist_ok=True)

    exit_code = invoke_strata_setup(
        root, get_setup_args(variant, directory, server_port, context_tokens, kv_quant, gguf_dir))

    configured = sc_system.test_strata_config(root, tag)

    if tune and configured:
        if not invoke_model_tuning(root, os.path.join(root, "strata-%s.json" % tag), tune):
            sc_console.write_warn("the tuning did not finish; the model runs with its standard settings")

    return exit_code, configured
