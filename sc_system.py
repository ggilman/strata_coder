# strata-coder's system tail: the engine-specific discovery (install roots,
# the component feed, model shard searches, the Strata config diagnostics) and
# the KV byte table. The machine probing, the variant policy, the GGUF metadata
# reads and the RAM-stability report live in localcode_lib.system and are
# imported from there (migration doc section 5.6).

import fnmatch
import glob
import os
import re
import shutil
import sys

from localcode_lib import system
import sc_data
import sc_paths
from localcode_lib import util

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

            folders.append((os.path.basename(path), path, system.get_folder_gb(path)))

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
        if not system.path_is_under(ep_path, pkg_dir) or not os.path.isfile(ep_path):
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
            if not system.path_is_under(fpath, pkg_dir) or not os.path.isfile(fpath):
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
        if not system.path_is_under(eng_base, allowed_root) or not os.path.isdir(eng_base):
            continue
        try:
            entries = list(os.scandir(eng_base))
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False) or entry.name.startswith("."):
                continue
            pkg_dir = entry.path
            if not system.path_is_under(pkg_dir, eng_base):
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

    if not system.path_is_under(search_base, comp_root) or not os.path.isdir(search_base):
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
        if system.path_is_under(bin_path, pkg_dir) and os.path.isfile(bin_path):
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
    """the GGUF-measuring half of the memory-stability summary (strata's shard
    search, the configured context, the KV byte table); the report itself is
    the library's ram_stability_report - the same pattern basalt's
    ram_stability_summary follows."""
    shard_filter = model_shard_filter(variant["model"], True, variant_shard_prefix(variant))
    shard = None

    for search_dir in [gguf_dir, data_dir]:
        shard = find_model_shard(search_dir, shard_filter)

        if shard:
            break

    meta = system.read_gguf_meta(shard) if shard else None

    weights_per_token = system.get_kv_weights_per_token(meta)
    trained = system.get_gguf_trained_context(meta)

    configured = get_configured_context(root, tag)

    if configured <= 0:
        configured = int(context_tokens or 0)

    if configured <= 0:
        configured = int(trained or 0)

    min_ram_gb = float(variant.get("min_ram_gb") or 0)
    kv_gb = None
    kv_baseline_gb = None

    if weights_per_token and weights_per_token > 0 and configured > 0:
        baseline_context = trained if trained > 0 else configured
        kv_gb = get_kv_cache_gb(weights_per_token, configured, kv_quant)
        kv_baseline_gb = get_kv_cache_gb(weights_per_token, baseline_context, "int8")

    system.ram_stability_report(spec, variant["model"], min_ram_gb, configured, kv_quant,
                                kv_gb, kv_baseline_gb)
