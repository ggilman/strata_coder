# machine probing (CPU/RAM/disk/GPU), model variant policy, GGUF metadata,
# and installation discovery for strata-coder

import ctypes
import fnmatch
import io
import glob
import json
import math
import os
import re
import shutil
import struct
import subprocess
import time
import sys

from localcode_lib import console
import sc_data
import sc_paths
from localcode_lib import util

if sys.platform == "win32":
    import winreg

def spec_vram_mib(spec):
    """The biggest card's MB in a get_system_spec spec, None when the probe found none."""
    if not isinstance(spec, dict):
        return None
    gpu = spec.get("gpu")
    return gpu.get("vram_mib") if isinstance(gpu, dict) else None
def grade_variant(variant, ram_gb, vram_mib=None):
    """('green' | 'yellow' | 'red', the reason) for this PC's RAM (and card, when given):
    green runs at full speed, yellow runs with a cost, red will not run."""
    ram_gb = float(ram_gb or 0)
    min_ram_gb = float(variant.get("min_ram_gb") or 0)

    if ram_gb < min_ram_gb:
        return "red", "not enough RAM on this PC"

    if variant.get("experimental"):
        return "yellow", "experimental"

    if variant.get("budget") and ram_gb < sc_data.SSD_BUDGET_RAM_GB:
        return "yellow", "part of the experts are read from the SSD (slower)"

    min_vram_mib = variant.get("min_vram_mib")
    if vram_mib and min_vram_mib and vram_mib < min_vram_mib:
        return "yellow", ("the card's %d GB is below this build's %d GB: part of the model is "
                          "streamed from RAM (slower)"
                          % (int(vram_mib // 1024), int(min_vram_mib // 1024)))

    if ram_gb < min_ram_gb + sc_data.TIGHT_HEADROOM_GB:
        return "yellow", "tight on this PC"

    return "green", ""
def pick_best_variant(candidates, ram_gb, vram_mib=None):
    """The best variant this PC can run: the highest quality one that fits without a warning;
    when every fitting variant carries a warning, the first fitting one in list order."""
    if not candidates:
        return None
    ram_gb = float(ram_gb or 0)
    fitting = [c for c in candidates if ram_gb >= float(c.get("min_ram_gb") or 0)]

    if not fitting:
        return None

    comfortable = [c for c in fitting if grade_variant(c, ram_gb, vram_mib)[0] == "green"]

    if comfortable:
        return max(comfortable, key=lambda c: c.get("quality", 0))

    return fitting[0]
def variants_for(family, model):
    fam = str(family or "").strip().lower()
    mod = str(model or "").strip().upper()
    return [v for v in sc_data.VARIANTS
            if (not fam or v["family"] == fam or v["family"].startswith(fam + "-"))
            and (not mod or v["model"].upper() == mod)]
def pick_variant_default(family, model, saved, ram_gb, vram_mib=None):
    """The variant the -Family/-Model overrides point at, else the saved setup.json pair,
    else None: the caller picks its own final fallback."""
    if family or model:
        candidates = variants_for(family, model)

        if candidates:
            return pick_best_variant(candidates, ram_gb, vram_mib) or candidates[0]

    if isinstance(saved, dict) and saved.get("family") and saved.get("model"):
        return next(
            (v for v in sc_data.VARIANTS
             if v["family"] == saved["family"] and v["model"] == saved["model"]),
            None)

    return None
def get_free_gb(path):
    try:
        usage = shutil.disk_usage(util.existing_ancestor(path))
        return round(usage.free / (1024 ** 3), 1)
    except (OSError, ValueError, TypeError):
        return 0.0
def get_folder_gb(path):
    if not path or not isinstance(path, str) or not os.path.isdir(path):
        return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return round(total / (1024 ** 3), 1)
def get_candidates(family_filter, model_filter):
    candidates = variants_for(family_filter, model_filter)

    if not candidates:
        known = ", ".join("%s/%s" % (v["family"], v["model"]) for v in sc_data.VARIANTS)
        console.fail("no model variant matches -Family '%s' -Model '%s'" % (family_filter, model_filter),
             "Choose one of: " + known)

    return candidates
def resolve_strata_root(path):
    """Return the directory holding setup.py for a Strata install (flat or terminal/ layout)."""
    if not path or not isinstance(path, str):
        return None
    if os.path.isfile(os.path.join(path, "setup.py")):
        return path
    terminal_dir = os.path.join(path, "terminal")
    if os.path.isfile(os.path.join(terminal_dir, "setup.py")):
        return terminal_dir
    return None
def find_strata_roots():
    """Installed Strata roots on this machine, newest first (must hold setup.py)."""
    roots = []
    state_json = util.read_json(sc_paths.STATE_PATH)

    if isinstance(state_json, dict) and state_json.get("StrataRoot"):
        roots.append(state_json["StrataRoot"])

    def _safe_mtime(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    if os.path.isdir(sc_paths.APP_DIR):
        roots.extend(sorted((d for d in glob.glob(os.path.join(sc_paths.APP_DIR, "strata*"))
                             if os.path.isdir(d) and d != sc_paths.UNPACK_DIR),
                            key=_safe_mtime, reverse=True))

    settings = util.read_json(sc_paths.STRATA_SETTINGS_PATH)

    if isinstance(settings, dict) and isinstance(settings.get("installs"), list):
        roots.extend(settings["installs"])

    seen = set()
    found = []

    for raw in roots:
        root = resolve_strata_root(raw)
        if root and root not in seen:
            seen.add(root)
            found.append(root)

    return found
def variant_tag(variant):
    tag = (variant["model"] if variant["family"] == "qwen"
           else "%s-%s" % (variant["family"], variant["model"]))
    return tag.lower()
def variant_present(variant, data_dir=None, saved=None):
    """True when this variant is already configured in Strata or its GGUF shards are on disk."""
    tag = variant_tag(variant)

    for root in find_strata_roots():
        if test_strata_config(root, tag):
            config = util.read_json(os.path.join(root, "strata-%s.json" % tag))
            native = get_config_arg_value(config, "--native") if isinstance(config, dict) else None

            if not native or os.path.isfile(native):
                return True

    prefix = variant_shard_prefix(variant)
    shard_filter = model_shard_filter(variant["model"], True, prefix)
    any_shard_filter = model_shard_filter(variant["model"], False, prefix)

    hf_cache = (os.environ.get("HF_HUB_CACHE")
                or (os.path.join(os.environ["HF_HOME"], "hub")
                    if os.environ.get("HF_HOME") else None)
                or os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub"))

    repo = variant.get("repo")

    if repo:
        snapshots_dir = os.path.join(hf_cache, "models--" + repo.replace("/", "--"), "snapshots")

        if os.path.isdir(snapshots_dir):
            for snap in glob.glob(os.path.join(snapshots_dir, "*")):
                for candidate in (snap, os.path.join(snap, variant["model"])):
                    if (os.path.isdir(candidate)
                            and count_matching(candidate, shard_filter) >= 1
                            and count_matching(candidate, any_shard_filter) >= 2):
                        return True

    if saved is None:
        saved = util.read_json(sc_paths.SETUP_PATH)
    if not isinstance(saved, dict):
        saved = {}

    settings = util.read_json(sc_paths.STRATA_SETTINGS_PATH)
    settings_data_dir = settings.get("data_dir") if isinstance(settings, dict) else None
    search_dirs = []

    for candidate in (data_dir,
                      util.default_model_folder(saved, lambda: util.read_json(sc_paths.STRATA_SETTINGS_PATH)),
                      settings_data_dir):
        if isinstance(candidate, str) and candidate and os.path.isdir(candidate):
            norm = os.path.normpath(os.path.expanduser(candidate))

            if norm not in search_dirs:
                search_dirs.append(norm)

    is_swift = variant.get("family") == "swift"

    for root in search_dirs:
        for current, _dirs, files in os.walk(root):
            if not any(fnmatch.fnmatch(name, shard_filter) for name in files):
                continue

            if count_matching(current, any_shard_filter) < 2:
                continue

            rel_path = os.path.relpath(current, root).lower()

            if ("swift" in rel_path) == is_swift:
                return True

    return False
def find_local_models(saved):
    """[(display name, folder path, size GB)] for model folders on this machine:
    the model folder plus Strata's last data_dir; any folder holding .gguf or .strata
    files counts as one model, subfolders under a recorded folder are part of its copy."""
    if not isinstance(saved, dict):
        saved = {}
    settings = util.read_json(sc_paths.STRATA_SETTINGS_PATH)
    settings_data_dir = settings.get("data_dir") if isinstance(settings, dict) else None
    roots = []

    for candidate in (util.default_model_folder(saved, lambda: util.read_json(sc_paths.STRATA_SETTINGS_PATH)),
                      settings_data_dir):
        if isinstance(candidate, str) and candidate and os.path.isdir(candidate):
            candidate = os.path.normpath(candidate)

            if candidate not in roots:
                roots.append(candidate)

    folders = []

    for root in roots:
        for current, _dirs, files in os.walk(root, followlinks=False):
            _dirs[:] = [d for d in _dirs if not os.path.islink(os.path.join(current, d))]
            # .strata counts too: Qwen4's Compact/Balanced/Ultra builds are not GGUF
            if not any(name.lower().endswith((".gguf", ".strata")) for name in files):
                continue

            path = os.path.normpath(current)

            if path in [recorded[1] for recorded in folders]:
                continue

            if any(path.startswith(recorded[1] + os.sep) for recorded in folders):
                continue

            folders.append((os.path.basename(path), path, get_folder_gb(path)))

    names = {}
    result = []

    for name, path, gb in folders:
        display = name
        copy = 2

        while display in names:
            display = "%s (%d)" % (name, copy)
            copy += 1

        names[display] = path
        result.append((display, path, gb))

    return result
SMART_APP_CONTROL_HINT = (
    "Strata's engine (strata.exe) is not code-signed, so Smart App Control blocks it. "
    "Turn it off in Windows Security > App & browser control > Smart App Control settings, "
    "then run this script again."
)
def get_smart_app_control_state():
    if not sc_paths.IS_WINDOWS:
        return None
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SYSTEM\CurrentControlSet\Control\CI\Policy")
        try:
            value, _ = winreg.QueryValueEx(key, "VerifiedAndReputablePolicyState")
        finally:
            winreg.CloseKey(key)
        return {0: "off", 1: "on", 2: "evaluation"}.get(int(value))
    except (OSError, TypeError, ValueError):
        return None
def get_smart_app_control_blocks(since_epoch):
    if not sc_paths.IS_WINDOWS:
        return []

    watch_dirs = [sc_paths.APP_DIR]
    comp_dir = strata_components_dir()
    if comp_dir and comp_dir not in watch_dirs:
        watch_dirs.append(comp_dir)

    watch_entries = []
    for base_dir in watch_dirs:
        if not base_dir or not isinstance(base_dir, str):
            continue
        tail = re.sub(r"^[A-Za-z]:", "", base_dir).rstrip("\\/").replace("\\", "/")
        if tail and tail != "/":
            watch_entries.append((base_dir, os.path.normcase(os.path.abspath(base_dir)), tail))
    if not watch_entries:
        return []

    try:
        epoch_val = float(since_epoch or 0)
        if not math.isfinite(epoch_val) or epoch_val < 0:
            epoch_val = 0.0
        filetime = int(epoch_val * 10000000 + 116444736000000000)
    except (TypeError, ValueError, OverflowError):
        return []

    script = (
        "Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-CodeIntegrity/Operational';"
        "Id=3077;StartTime=%s} -ErrorAction SilentlyContinue | "
        "ForEach-Object { ($_.Message -replace '\\r?\\n',' ') }"
        % ("[datetime]::FromFileTimeUtc(%d)" % filetime)
    )

    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, errors="replace", timeout=15,
            creationflags=util.no_window_flags(),
        )
        lines = (proc.stdout or "").splitlines()
    except (OSError, subprocess.SubprocessError, ValueError):
        return []

    blocks = []
    for line in lines:
        match = re.search(r"attempted to load (.+?) that did not meet", line)
        if not match:
            continue
        file_path = match.group(1).replace("\\", "/")
        for base_dir, base_dir_norm, tail in watch_entries:
            index = file_path.lower().find(tail.lower())
            if index >= 0:
                remainder = file_path[index + len(tail):].strip("/")
                candidate = os.path.normpath(os.path.join(base_dir, remainder)) if remainder else os.path.normpath(base_dir)
                if os.path.normcase(os.path.abspath(candidate)) != base_dir_norm and not path_is_under(candidate, base_dir):
                    continue
                if candidate not in blocks:
                    blocks.append(candidate)

    return blocks
def assert_not_blocked_by_smart_app_control(since_epoch):
    blocked = get_smart_app_control_blocks(since_epoch)

    if blocked:
        console.fail("Windows Smart App Control blocked %s." % ", ".join(blocked), SMART_APP_CONTROL_HINT)
def _ram_gb():
    if sc_paths.IS_WINDOWS:

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_uint32),
                ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        try:
            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return 0
            return max(0.0, round(status.ullTotalPhys / (1024 ** 3), 1))
        except Exception:
            return 0

    try:
        with open("/proc/meminfo") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    return max(0.0, round(int(line.split()[1]) * 1024 / (1024 ** 3), 1))
    except (OSError, ValueError, IndexError):
        pass
    return 0
def _cpu_spec():
    if sc_paths.IS_WINDOWS:
        name = "unknown CPU"
        try:
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            try:
                name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
            finally:
                winreg.CloseKey(key)
        except (OSError, TypeError, ValueError):
            pass
        try:
            avx2 = bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
        except Exception:
            avx2 = None
        return name, os.cpu_count(), avx2

    name = "unknown CPU"
    cores = None
    flags = ""
    try:
        with open("/proc/cpuinfo") as handle:
            for line in handle:
                if ":" not in line:
                    continue
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip()
                if key == "model name" and name == "unknown CPU":
                    name = value
                elif key == "cpu cores" and cores is None:
                    cores = util.get_int_setting(value, None)
                elif key == "flags" and not flags:
                    flags = value
                if name != "unknown CPU" and cores is not None and flags:
                    break
    except OSError:
        pass
    avx2 = "avx2" in flags.split() if flags else None
    return name, cores or os.cpu_count(), avx2
def get_system_spec():
    spec = {}

    if sc_paths.IS_WINDOWS:
        try:
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion")
            try:
                product = str(winreg.QueryValueEx(key, "ProductName")[0])
                try:
                    display = str(winreg.QueryValueEx(key, "DisplayVersion")[0])
                except OSError:
                    display = ""
            finally:
                winreg.CloseKey(key)
            spec["os"] = (product + (" " + display if display else "")).strip()
        except (OSError, TypeError, ValueError):
            try:
                spec["os"] = "Windows %s" % sys.getwindowsversion().major
            except Exception:
                spec["os"] = "Windows"
    else:
        pretty = ""
        try:
            with open("/etc/os-release") as handle:
                for line in handle:
                    if line.startswith("PRETTY_NAME="):
                        pretty = line.split("=", 1)[1].strip().strip('"')
                        break
        except OSError:
            pass
        try:
            release = " " + os.uname().release
        except Exception:
            release = ""
        spec["os"] = (pretty or "Linux") + release

    spec["ram_gb"] = _ram_gb()
    spec["cpu"], spec["cores"], spec["avx2"] = _cpu_spec()
    spec["gpu"] = None

    smi_path = shutil.which("nvidia-smi.exe" if sc_paths.IS_WINDOWS else "nvidia-smi") \
        or shutil.which("nvidia-smi")

    if sc_paths.IS_WINDOWS and not smi_path:
        candidate = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.isfile(candidate):
            smi_path = candidate

    if smi_path:
        rc, rows = util.run_native(smi_path, [
            "--query-gpu=index,name,memory.total,driver_version,compute_cap",
            "--format=csv,noheader,nounits",
        ], timeout=30)

        gpus = []
        for row in (rows or []):
            if not isinstance(row, str):
                continue
            fields = [f.strip() for f in row.split(",")]
            if len(fields) >= 5:
                vram = util.get_int_setting(fields[2], 0) or 0
                try:
                    compute = float(fields[4])
                    if not math.isfinite(compute):
                        compute = 0.0
                except ValueError:
                    compute = 0.0
                if vram > 0:
                    gpus.append({
                        "index": fields[0],
                        "name": fields[1],
                        "vram_mib": vram,
                        "driver": fields[3],
                        "compute_cap": compute,
                    })

        if gpus:
            spec["gpu"] = max(gpus, key=lambda g: g["vram_mib"])

    spec["other_gpus"] = []

    if not spec["gpu"]:
        if sc_paths.IS_WINDOWS:
            _rc, names = util.run_native("powershell.exe", [
                "-NoProfile", "-NonInteractive", "-Command",
                "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"], timeout=30)
            spec["other_gpus"] = [n.strip() for n in (names or []) if isinstance(n, str) and n.strip()]
        else:
            lspci = shutil.which("lspci")
            if lspci:
                _rc, lines = util.run_native(lspci, [], timeout=30)
                for line in (lines or []):
                    if isinstance(line, str) and (" VGA" in line or " 3D" in line or " Display" in line):
                        spec["other_gpus"].append(line.split(": ", 1)[-1].strip())

    return spec
def venv_python(root):
    return os.path.join(root, ".venv", "Scripts" if sc_paths.IS_WINDOWS else "bin",
                        "python.exe" if sc_paths.IS_WINDOWS else "python")
def strata_components_dir():
    explicit = os.environ.get("STRATA_COMPONENTS_DIR")
    if explicit:
        return os.path.expanduser(explicit)
    if sc_paths.IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "Strata", "components")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Strata", "components")
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "strata", "components")
def is_component_package_intact(pkg_dir):
    manifest_path = os.path.join(pkg_dir, "engine-component.json")
    if not os.path.isdir(pkg_dir) or not os.path.isfile(manifest_path):
        return False
    manifest = util.read_json(manifest_path)
    if not isinstance(manifest, dict):
        return False
    entrypoint = manifest.get("entrypoint")
    if isinstance(entrypoint, str) and entrypoint.strip():
        ep_path = os.path.join(pkg_dir, entrypoint.replace("/", os.sep))
        if not path_is_under(ep_path, pkg_dir) or not os.path.isfile(ep_path):
            return False
    files = manifest.get("files")
    if isinstance(files, list):
        for item in files:
            if not isinstance(item, dict):
                return False
            rel = item.get("path")
            if not isinstance(rel, str) or not rel.strip():
                return False
            fpath = os.path.join(pkg_dir, rel.replace("/", os.sep))
            if not path_is_under(fpath, pkg_dir) or not os.path.isfile(fpath):
                return False
            expected_bytes = item.get("bytes")
            if isinstance(expected_bytes, int) and expected_bytes >= 0:
                try:
                    if os.path.getsize(fpath) != expected_bytes:
                        return False
                except OSError:
                    return False
    return True
def prune_broken_strata_components(root=None):
    removed = []
    search_bases = []
    comp_root = strata_components_dir()
    if comp_root and os.path.isdir(comp_root):
        search_bases.append((comp_root, os.path.join(comp_root, "engine")))
        shapes_dir = os.path.join(comp_root, "shapes")
        if os.path.isdir(shapes_dir):
            try:
                for entry in os.scandir(shapes_dir):
                    if entry.is_dir(follow_symlinks=False):
                        search_bases.append((comp_root, os.path.join(entry.path, "engine")))
            except OSError:
                pass
    if root and os.path.isdir(root):
        feed_root = os.path.join(root, "engine-feed")
        if os.path.isdir(feed_root):
            search_bases.append((feed_root, os.path.join(feed_root, "engine")))
            feed_shapes = os.path.join(feed_root, "shapes")
            if os.path.isdir(feed_shapes):
                try:
                    for entry in os.scandir(feed_shapes):
                        if entry.is_dir(follow_symlinks=False):
                            search_bases.append((feed_root, os.path.join(entry.path, "engine")))
                except OSError:
                    pass
    for allowed_root, eng_base in search_bases:
        if not path_is_under(eng_base, allowed_root) or not os.path.isdir(eng_base):
            continue
        try:
            entries = list(os.scandir(eng_base))
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False) or entry.name.startswith("."):
                continue
            pkg_dir = entry.path
            if not path_is_under(pkg_dir, eng_base):
                continue
            manifest_path = os.path.join(pkg_dir, "engine-component.json")
            if os.path.isfile(manifest_path) and not is_component_package_intact(pkg_dir):
                shutil.rmtree(pkg_dir, ignore_errors=True)
                removed.append(pkg_dir)
    return removed
def resolve_strata_config_exe(config, root=None):
    if not isinstance(config, dict):
        return None
    exe = config.get("exe")
    if not isinstance(exe, str) or not exe.strip():
        return None
    exe = exe.strip()
    if not exe.startswith("component:"):
        expanded = os.path.expanduser(exe)
        if not os.path.isabs(expanded) and (config.get("cwd") or root):
            expanded = os.path.abspath(os.path.join(config.get("cwd") or root, expanded))
        return expanded if os.path.isfile(expanded) else None

    spec = exe[len("component:"):].strip()
    comp_name, _, program = spec.partition("/")
    comp_name = comp_name.strip()
    program = program.strip()
    if program.lower().endswith(".exe"):
        program = program[:-4]

    comp_root = strata_components_dir()
    if comp_name in ("", "strata-engine"):
        search_base = os.path.join(comp_root, "engine")
    elif comp_name == "strata-inkling":
        search_base = os.path.join(comp_root, "shapes", "inkling2", "engine")
    elif comp_name.startswith("strata-"):
        shape = comp_name[len("strata-"):].replace("-", "_")
        if not shape or not re.match(r"^[A-Za-z0-9_]+$", shape):
            return None
        search_base = os.path.join(comp_root, "shapes", shape, "engine")
    else:
        return None

    if not path_is_under(search_base, comp_root) or not os.path.isdir(search_base):
        return None

    try:
        entries = os.listdir(search_base)
    except OSError:
        return None

    suffix = ".exe" if sc_paths.IS_WINDOWS else ""
    candidates = []
    for entry in entries:
        pkg_dir = os.path.join(search_base, entry)
        manifest_path = os.path.join(pkg_dir, "engine-component.json")
        if not os.path.isdir(pkg_dir) or not os.path.isfile(manifest_path):
            continue
        if not is_component_package_intact(pkg_dir):
            continue
        manifest = util.read_json(manifest_path)
        if not isinstance(manifest, dict):
            continue
        if program:
            bin_name = program + suffix
        else:
            entrypoint = manifest.get("entrypoint")
            bin_name = entrypoint if (isinstance(entrypoint, str) and entrypoint) else ("strata" + suffix)
        bin_path = os.path.join(pkg_dir, bin_name)
        if path_is_under(bin_path, pkg_dir) and os.path.isfile(bin_path):
            candidates.append((str(manifest.get("version") or ""), pkg_dir, bin_path))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (
        tuple(int(n) for n in re.findall(r"\d+", item[0])), item[1]
    ))
    return candidates[-1][2]
def test_strata_model_files(config, root=None):
    if not isinstance(config, dict):
        return False

    cwd = config.get("cwd") or root or ""

    def resolve_path(raw):
        if not isinstance(raw, str) or not raw:
            return None
        expanded = os.path.expanduser(raw)
        if os.path.isabs(expanded):
            return expanded
        return os.path.abspath(os.path.join(cwd, expanded)) if cwd else os.path.abspath(expanded)

    # Flash-Next configs point at a HF-style tokenizer (vocab.json); the Qwen4 engine's
    # tokenizer folder carries tokenizer.json instead
    tokenizer = resolve_path(config.get("tokenizer"))
    if not tokenizer or not any(
            os.path.isfile(os.path.join(tokenizer, name))
            for name in ("vocab.json", "tokenizer.json")):
        return False

    args = config.get("args")
    if not isinstance(args, list) or not args:
        return False

    for flag in ("--native", "--model", "--q4-mtp", "--ple-gguf", "--native-dense-gguf", "--embd-gguf", "--expert-profile"):
        val = resolve_path(get_config_arg_value(config, flag))
        if val and not os.path.isfile(val):
            return False

    pack = resolve_path(get_config_arg_value(config, "--pack"))
    if pack:
        if not os.path.isdir(pack):
            return False
        if not (os.path.isfile(os.path.join(pack, "native_experts.txt"))
                or os.path.isfile(os.path.join(pack, "index.txt"))):
            return False

    if not any(get_config_arg_value(config, f) for f in ("--native", "--pack", "--model")):
        return False

    mtp = resolve_path(get_config_arg_value(config, "--mtp"))
    if mtp and not os.path.isdir(mtp):
        return False

    qwen4_mtp = resolve_path(config.get("qwen4_mtp"))
    if qwen4_mtp and not (os.path.isfile(qwen4_mtp) or os.path.isdir(qwen4_mtp)):
        return False

    return True
def test_strata_config(root, tag):
    if not root or not isinstance(root, str) or not tag or not isinstance(tag, str):
        return False
    config = util.read_json(os.path.join(root, "strata-%s.json" % tag))

    if not isinstance(config, dict) or not config.get("exe"):
        return False

    if not (resolve_strata_config_exe(config, root) and os.path.isfile(venv_python(root))):
        return False

    return test_strata_model_files(config, root)
def test_strata_engine_missing(root, tag):
    if not root or not isinstance(root, str) or not tag or not isinstance(tag, str):
        return False
    config = util.read_json(os.path.join(root, "strata-%s.json" % tag))

    if not isinstance(config, dict) or not config.get("exe"):
        return False

    return resolve_strata_config_exe(config, root) is None
def _read_exact(reader, size):
    if size < 0:
        raise ValueError("negative GGUF read size %d" % size)
    if size == 0:
        return b""
    data = reader.read(size)
    if len(data) != size:
        raise EOFError("unexpected end of GGUF file")
    return data
def read_gguf_string(reader, budget=None):
    (length,) = struct.unpack("<Q", _read_exact(reader, 8))

    if length > 1048576:
        raise ValueError("GGUF string length %d is out of range" % length)

    if budget is not None and len(budget) > 1:
        budget[1] -= length
        if budget[1] < 0:
            raise ValueError("GGUF metadata byte budget exceeded")

    return _read_exact(reader, length).decode("utf-8", "replace")
GGUF_VALUE_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
def read_gguf_value(reader, value_type, depth=0, budget=None):
    if depth < 0 or depth > 2:
        raise ValueError("GGUF array nesting is too deep")

    if budget is not None:
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("GGUF metadata value budget exceeded")

    if value_type == 0:
        return _read_exact(reader, 1)[0]
    if value_type == 1:
        return struct.unpack("<b", _read_exact(reader, 1))[0]
    if value_type == 2:
        return struct.unpack("<H", _read_exact(reader, 2))[0]
    if value_type == 3:
        return struct.unpack("<h", _read_exact(reader, 2))[0]
    if value_type == 4:
        return struct.unpack("<I", _read_exact(reader, 4))[0]
    if value_type == 5:
        return struct.unpack("<i", _read_exact(reader, 4))[0]
    if value_type == 6:
        return struct.unpack("<f", _read_exact(reader, 4))[0]
    if value_type == 7:
        return _read_exact(reader, 1)[0] != 0
    if value_type == 8:
        return read_gguf_string(reader, budget=budget)
    if value_type == 9:
        (element_type,) = struct.unpack("<I", _read_exact(reader, 4))
        (count,) = struct.unpack("<Q", _read_exact(reader, 8))

        if depth >= 2:
            raise ValueError("GGUF array nesting is too deep")

        if count > 1048576:
            raise ValueError("GGUF array count %d is out of range" % count)

        if element_type not in GGUF_VALUE_SIZES and element_type not in (8, 9):
            raise ValueError("unknown GGUF array element type %d" % element_type)

        element_size = GGUF_VALUE_SIZES.get(element_type, 0)

        if element_size > 0:
            skip = count * element_size
            if budget is not None and len(budget) > 1:
                budget[1] -= skip
                if budget[1] < 0:
                    raise ValueError("GGUF metadata byte budget exceeded")
            if skip > 0:
                reader.seek(skip - 1, 1)
                _read_exact(reader, 1)
        else:
            for _ in range(count):
                read_gguf_value(reader, element_type, depth + 1, budget=budget)

        return None
    if value_type == 10:
        return struct.unpack("<Q", _read_exact(reader, 8))[0]
    if value_type == 11:
        return struct.unpack("<q", _read_exact(reader, 8))[0]
    if value_type == 12:
        return struct.unpack("<d", _read_exact(reader, 8))[0]

    raise ValueError("unknown GGUF value type %d" % value_type)
def read_gguf_meta(path):
    if not path or not isinstance(path, str):
        return None
    meta = {}

    try:
        with open(path, "rb") as raw:
            reader = io.BufferedReader(raw)

            if _read_exact(reader, 4) != b"GGUF":
                return None

            (version,) = struct.unpack("<I", _read_exact(reader, 4))

            if version < 2 or version > 3:
                return None

            (n_tensors,) = struct.unpack("<Q", _read_exact(reader, 8))
            if n_tensors > 1048576:
                return None

            (n_kv,) = struct.unpack("<Q", _read_exact(reader, 8))

            if n_kv > 65536:
                return None

            budget = [2097152, 33554432]

            for _ in range(n_kv):
                key = read_gguf_string(reader, budget=budget)
                (value_type,) = struct.unpack("<I", _read_exact(reader, 4))
                meta[key] = read_gguf_value(reader, value_type, budget=budget)
    except (OSError, EOFError, ValueError, struct.error, OverflowError, MemoryError):
        return None

    return meta
def get_gguf_arch(meta):
    if not isinstance(meta, dict) or not meta:
        return None

    arch = str(meta.get("general.architecture") or "").strip()

    return arch or None
def get_kv_weights_per_token(meta):
    arch = get_gguf_arch(meta)

    if not arch:
        return None

    layers = util.get_int_setting(meta.get("%s.block_count" % arch), 0) or 0
    heads = util.get_int_setting(meta.get("%s.attention.head_count" % arch), 0) or 0
    heads_kv = util.get_int_setting(meta.get("%s.attention.head_count_kv" % arch), 0) or 0
    embd = util.get_int_setting(meta.get("%s.embedding_length" % arch), 0) or 0

    if layers <= 0 or heads <= 0 or heads_kv <= 0 or embd <= 0:
        return None

    head_dim = embd // heads

    if head_dim <= 0:
        return None

    interval = util.get_int_setting(meta.get("%s.full_attention_interval" % arch), 1) or 1

    if interval < 1:
        interval = 1

    full_layers = max(1, layers // interval)

    return 2 * full_layers * heads_kv * head_dim
def get_gguf_trained_context(meta):
    arch = get_gguf_arch(meta)

    if not arch:
        return 0

    ctx = util.get_int_setting(meta.get("%s.context_length" % arch), 0) or 0
    return max(0, ctx)
def get_kv_bytes(kv_quant):
    return sc_data.KV_BYTES_PER_WEIGHT.get(str(kv_quant), sc_data.KV_BYTES_PER_WEIGHT["int8"])
def get_kv_cache_gb(weights_per_token, tokens, kv_quant):
    if not weights_per_token or weights_per_token <= 0 or tokens is None or tokens <= 0:
        return None

    bytes_per_weight = get_kv_bytes(kv_quant)
    if not bytes_per_weight or bytes_per_weight <= 0:
        return None

    return round(weights_per_token * tokens * bytes_per_weight / (1024 ** 3), 1)
def get_config_arg_value(config, name):
    if not isinstance(config, dict):
        return None
    raw_args = config.get("args")
    if not isinstance(raw_args, list):
        return None
    cfg_args = [str(a) for a in raw_args]

    for i, arg in enumerate(cfg_args):
        if arg == name and i + 1 < len(cfg_args):
            return cfg_args[i + 1]

    return None
def get_configured_context(root, tag):
    if not root or not isinstance(root, str) or not tag or not isinstance(tag, str):
        return 0
    config = util.read_json(os.path.join(root, "strata-%s.json" % tag))

    if not isinstance(config, dict) or not config.get("args"):
        return 0

    raw_ctx = (get_config_arg_value(config, "--max-context")
               or get_config_arg_value(config, "--max-ctx"))
    ctx = util.get_int_setting(raw_ctx, 0) or 0
    return max(0, ctx)
def variant_shard_prefix(variant):
    """The name anchor for on-disk shard searches. Qwen4 reuses quant names (a Qwen4
    UD-Q4_K_XL and a Flash-Next UD-Q4_K_XL are different models), and the Flash-Next
    families share their own prefixes between themselves, so every Flash-Next and Qwen4
    family gets an anchor: the variant's own, else the family's file-name prefix."""
    prefix = variant.get("shard_prefix")

    if prefix is not None:
        return prefix

    return {
        "qwen": "Qwen3.8-Flash-Next-GSQ-RCO-",
        "coder": "Qwen3.8-Flash-Next-GSQ-RCO-",
        "swift": "Swift-Qwen3.8-Flash-Next-GSQ-RCO-",
        "unsloth": "Qwen3.8-Flash-Next-",
    }.get(variant["family"], "")
def model_shard_filter(model, first_shard, prefix=""):
    # the prefix anchors the name start when the variant gives one (a Qwen4 quant and a
    # Flash-Next quant can carry the same quant name, in different families); the files are
    # then exactly <prefix><model>-00001-of-NNNNN.gguf, without the leading wildcard
    if prefix:
        if first_shard:
            return "%s%s-00001-of-*.gguf" % (prefix, model)
        return "%s%s-*-of-*.gguf" % (prefix, model)

    if first_shard:
        return "*-%s-00001-of-*.gguf" % model
    return "*-%s-*-of-*.gguf" % model
def count_matching(dir_path, pattern):
    if not dir_path or not isinstance(dir_path, str):
        return 0
    return len(glob.glob(os.path.join(dir_path, pattern)))
def find_model_shard(directory, pattern):
    if not directory or not isinstance(directory, str) or not os.path.isdir(directory):
        return None

    return util.find_matching_file(directory, pattern)
def show_ram_stability(spec, variant, context_tokens, kv_quant, root, tag, data_dir, gguf_dir):
    console.write_step("Memory stability")

    shard_filter = model_shard_filter(variant["model"], True, variant_shard_prefix(variant))
    shard = None

    for search_dir in [gguf_dir, data_dir]:
        shard = find_model_shard(search_dir, shard_filter)

        if shard:
            break

    meta = read_gguf_meta(shard) if shard else None

    weights_per_token = get_kv_weights_per_token(meta)
    trained = get_gguf_trained_context(meta)

    configured = get_configured_context(root, tag)

    if configured <= 0:
        configured = int(context_tokens or 0)

    if configured <= 0:
        configured = int(trained or 0)

    min_ram_gb = float(variant.get("min_ram_gb") or 0)
    ram_gb = float((spec or {}).get("ram_gb") or 0)
    estimated = min_ram_gb
    kv_gb = None
    kv_baseline_gb = None

    if weights_per_token and weights_per_token > 0 and configured > 0:
        baseline_context = trained if trained > 0 else configured
        kv_gb = get_kv_cache_gb(weights_per_token, configured, kv_quant)
        kv_baseline_gb = get_kv_cache_gb(weights_per_token, baseline_context, "int8")
        if kv_gb is not None and kv_baseline_gb is not None:
            estimated = max(0.0, round(min_ram_gb + kv_gb - kv_baseline_gb, 1))

    console.write_info("this PC has %s GB RAM; %s needs at least %s GB"
               % (ram_gb, variant["model"], variant["min_ram_gb"]))

    if kv_gb is not None:
        console.write_info("the %d-token context at %s KV uses about %s GB of it"
                   % (configured, kv_quant, kv_gb))
    else:
        console.write_info("the KV cache size could not be measured; the estimate uses the published minimum")

    headroom = round(ram_gb - estimated, 1)

    console.write_info("estimated peak use at full context: about %s GB" % estimated)

    if headroom >= sc_data.COMFORTABLE_HEADROOM_GB:
        console.write_ok("headroom of about %s GB: this setup should run comfortably" % headroom)
    elif headroom >= sc_data.TIGHT_HEADROOM_GB:
        console.write_warn("headroom of about %s GB: close other large apps while the server runs" % headroom)
    else:
        console._emit(console.RED, "    warn  headroom of about %s GB: the server may run out of RAM and crash" % headroom)
        console._emit(console.RED, "          lower the context, pick q4_0 KV, or choose a smaller variant")

    if headroom < sc_data.COMFORTABLE_HEADROOM_GB and weights_per_token and weights_per_token > 0 and kv_baseline_gb is not None:
        bytes_per_weight = get_kv_bytes(kv_quant)
        denom = weights_per_token * (bytes_per_weight or 0)

        if denom > 0:
            fit_tokens = int(
                ((ram_gb - sc_data.COMFORTABLE_HEADROOM_GB - min_ram_gb + kv_baseline_gb)
                 * (1024 ** 3)) // denom)

            if 0 < fit_tokens < configured:
                fit_tokens = (fit_tokens // 1024) * 1024

                if fit_tokens > 0:
                    console.write_info("a context of %d tokens or less keeps about %d GB of headroom"
                               % (fit_tokens, sc_data.COMFORTABLE_HEADROOM_GB))
def path_is_under(path, parent):
    if not path or not parent or not isinstance(path, str) or not isinstance(parent, str):
        return False
    path = os.path.normcase(os.path.abspath(path))
    parent = os.path.normcase(os.path.abspath(parent))

    if not parent.endswith(os.sep):
        parent += os.sep

    return path.startswith(parent)
