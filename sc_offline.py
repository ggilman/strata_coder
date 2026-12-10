# offline bundle: stage the release assets and pack a self-reconstructing
# bundle that survives an air-gapped transfer

import fnmatch
import json
import os
import shutil
import subprocess
import time
import zipfile
import sc_cli
import sc_console
import sc_data
import sc_install
import sc_paths
import sc_sandbox
import sc_system
import sc_util

OFFLINE_SELECTION_ENV = "STRATA_OFFLINE_SELECTION"
OFFLINE_GUI_CHILD_ENV = "STRATA_OFFLINE_GUI_CHILD"
BUNDLE_ZIP_NAME = "offline-bundle.zip"
def _is_safe_single_name(value):
    return (isinstance(value, str)
            and value not in ("", ".", "..")
            and os.path.basename(value) == value
            and not any(sep in value for sep in ("/", "\\"))
            and "\x00" not in value)


def _sanitize_log_text(text):
    if not isinstance(text, str):
        text = str(text or "")
    # the shared control-character filter first, then the printable-ASCII mapping
    # this log format requires
    cleaned = sc_console.sanitize_text(text)
    return "".join(ch if (ch == " " or (33 <= ord(ch) <= 126)) else " " for ch in cleaned).strip()


def _same_or_under(path, parent):
    norm_path = os.path.normcase(os.path.abspath(path))
    norm_parent = os.path.normcase(os.path.abspath(parent))
    return norm_path == norm_parent or sc_system.path_is_under(norm_path, norm_parent)


def stage_release_asset(repo, asset_name, exe_name, stage_name):
    """Download a release asset and stage its executable (kept out of the installs)."""
    if not _is_safe_single_name(stage_name):
        sc_console.write_warn("could not stage %s: invalid stage directory name" % exe_name)
        return None

    release = sc_util.get_latest_release(repo)
    assets = (release or {}).get("assets") if isinstance(release, dict) else None
    if not isinstance(assets, list):
        assets = []
    asset = next(
        (a for a in assets
         if isinstance(a, dict) and fnmatch.fnmatch(str(a.get("name") or ""), asset_name)),
        None)

    if not asset:
        sc_console.write_warn("could not stage %s: %s release has no %s" % (exe_name, repo, asset_name))
        return None

    safe_asset_name = os.path.basename(str(asset.get("name") or ""))
    if not _is_safe_single_name(safe_asset_name):
        sc_console.write_warn("could not stage %s: unsafe release asset name" % exe_name)
        return None

    download_url = asset.get("browser_download_url")
    if not isinstance(download_url, str) or not download_url.startswith("https://"):
        sc_console.write_warn("could not stage %s: release asset has no valid HTTPS download URL" % exe_name)
        return None

    stage = os.path.join(sc_paths.APP_DIR, stage_name)
    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, safe_asset_name)
    if not sc_system.path_is_under(stage, sc_paths.APP_DIR) or not sc_system.path_is_under(zip_path, sc_paths.DOWNLOAD_DIR):
        sc_console.write_warn("could not stage %s: staging path is outside allowed directory" % exe_name)
        return None

    os.makedirs(sc_paths.DOWNLOAD_DIR, exist_ok=True)

    try:
        staged = sc_util.get_downloaded_file(download_url, zip_path, stage, exe_name,
                                     sc_util.asset_digest_sha256(asset))
    except Exception as exc:
        sc_console.write_warn("could not stage %s (%s)" % (exe_name, exc))
        staged = None
    finally:
        if os.path.isfile(zip_path) or os.path.islink(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass

    return staged
def ask_offline_selection(dest_arg):
    """The console bundle menu: destination, the tools and container assets, each found model."""
    menu = sc_cli.load_setup()
    saved = sc_util.read_json(sc_paths.SETUP_PATH)
    if not isinstance(saved, dict):
        saved = {}

    if dest_arg:
        dest = dest_arg
    else:
        dest = sc_cli.prompt_text(menu.OFFLINE_QUESTIONS["dest"], sc_util.default_bundle_folder())

    items = {
        "strata": sc_cli.prompt_yes_no(menu.OFFLINE_QUESTIONS["strata"], True),
        "opencode": sc_cli.prompt_yes_no(menu.OFFLINE_QUESTIONS["opencode"], True),
        "ripgrep": sc_cli.prompt_yes_no(menu.OFFLINE_QUESTIONS["ripgrep"], True),
        "containers": sc_cli.prompt_yes_no(menu.OFFLINE_QUESTIONS["containers"], True),
    }

    models = {}

    for name, path, gb in sc_system.find_local_models(saved):
        models[name] = {"path": path,
                        "include": sc_cli.prompt_yes_no(menu.OFFLINE_QUESTIONS["model"] % (name, gb),
                                                 True)}

    return {"dest": dest, "items": items, "models": models}
def make_offline_bundle(state):
    sc_console.write_step("Offline installer bundle")

    if not state["no_gui"] and not os.environ.get(OFFLINE_SELECTION_ENV):
        if sc_cli.is_available():
            prefill = {}

            if state["dest"]:
                prefill["dest"] = state["dest"]

            sc_cli.spawn_detached_gui(sc_paths.MENU_PATH, {OFFLINE_GUI_CHILD_ENV: json.dumps({"prefill": prefill})})

            sc_console.write_step("Bundle window opened in the background - this command finished; press OK in the window "
                       "and the bundle builds in its own console window")
            return

        sc_console.write_warn("no display available - the console bundle menu runs instead")

    selection = None

    if os.environ.get(OFFLINE_SELECTION_ENV):
        try:
            selection = json.loads(os.environ[OFFLINE_SELECTION_ENV])
            if not isinstance(selection, dict):
                selection = None
                sc_console.write_warn("the bundle selection was unreadable; the console menu will ask instead")
        except (ValueError, TypeError):
            selection = None
            sc_console.write_warn("the bundle selection was unreadable; the console menu will ask instead")

    if not selection:
        selection = ask_offline_selection(state["dest"])

    build_offline_bundle(selection)
def _copy_model_folder(src, target, label):
    """Copy a model folder into the bundle with per-file progress.

    Unlike shutil.copytree this (a) never deletes a partial result, so an
    interrupted build resumes instead of losing hours of copying (files already
    present at the right size are skipped), (b) shows what it is doing - a
    multi-GB copy is otherwise silent for the whole operation, and (c) tolerates
    dangling symlinks (HF-cache-style model folders can contain them) instead of
    failing the entire model."""
    os.makedirs(target, exist_ok=True)

    files = []
    total_bytes = 0

    # follow symlinked directories the way the old shutil.copytree did (an
    # HF-cache-style model folder can link whole snapshot directories); the
    # visited set makes a link cycle terminate instead of recursing forever
    visited = {os.path.realpath(src)}

    for current, dirs, names in os.walk(src, followlinks=True):
        keep = []
        for d in dirs:
            real = os.path.realpath(os.path.join(current, d))
            if real not in visited:
                visited.add(real)
                keep.append(d)
        dirs[:] = keep

        for name in names:
            full = os.path.join(current, name)
            if not os.path.isfile(full) and not os.path.islink(full):
                continue
            files.append(full)
            try:
                total_bytes += os.path.getsize(full)
            except OSError:
                pass

    done_files = 0
    done_bytes = 0
    last_beat = 0.0

    for full in files:
        rel = os.path.relpath(full, src)
        dest_file = os.path.join(target, rel)
        dest_dir = os.path.dirname(dest_file)

        try:
            if dest_dir and not os.path.isdir(dest_dir):
                os.makedirs(dest_dir, exist_ok=True)

            if os.path.isfile(dest_file):
                try:
                    full_size = os.path.getsize(full)
                    if os.path.getsize(dest_file) == full_size:
                        done_files += 1
                        done_bytes += full_size
                        continue
                except OSError:
                    pass

            shutil.copy2(full, dest_file)
        except OSError as exc:
            if os.path.islink(full):
                sc_console.write_warn("  skipped the symlink %s (its target is not readable)" % rel)
                done_files += 1
                continue
            raise RuntimeError("could not copy %s (%s)" % (rel, exc))

        done_files += 1
        try:
            done_bytes += os.path.getsize(dest_file)
        except OSError:
            pass

        now = time.time()
        if now - last_beat >= 0.5:
            last_beat = now
            pct = (done_bytes * 100.0 / total_bytes) if total_bytes else 0.0
            sc_console.write_info("  %s: %d%% copied (%.1f/%.1f GB, %d/%d files)"
                                  % (label, min(100, int(pct)),
                                     done_bytes / (1024.0 ** 3), total_bytes / (1024.0 ** 3),
                                     done_files, len(files)))
def build_offline_bundle(selection):
    """Stage the checked pieces, write one offline-bundle.zip (everything but the
    models), the loose models folder (kept even when empty), reconstruct.py and
    README-offline.txt into the bundle folder."""
    if not isinstance(selection, dict):
        selection = {}

    raw_dest = selection.get("dest")
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        raw_dest = sc_util.default_bundle_folder()
    dest = os.path.abspath(os.path.normpath(raw_dest))
    scripts_dir = os.path.abspath(os.path.dirname(sc_paths.SCRIPT_PATH))

    for forbidden_dir in (sc_paths.APP_DIR, sc_paths.SANDBOX_DIR, scripts_dir):
        if _same_or_under(dest, forbidden_dir) or _same_or_under(forbidden_dir, dest):
            sc_console.fail("the bundle folder cannot overlap with an application or script folder: %s" % dest)

    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as exc:
        sc_console.fail("the bundle folder cannot be created: %s (%s)" % (dest, exc.strerror or exc))

    if os.path.isfile(os.path.join(dest, BUNDLE_ZIP_NAME)):
        sc_console.write_info("the previous bundle zip at %s will be replaced" % dest)

    raw_items = selection.get("items")
    items = raw_items if isinstance(raw_items, dict) else {}
    raw_models_choice = selection.get("models")
    models_choice = raw_models_choice if isinstance(raw_models_choice, dict) else {}
    raw_state_json = sc_util.read_json(sc_paths.STATE_PATH)
    state_json = raw_state_json if isinstance(raw_state_json, dict) else {}
    raw_saved_cfg = sc_util.read_json(sc_paths.SETUP_PATH)
    saved_cfg = raw_saved_cfg if isinstance(raw_saved_cfg, dict) else {}

    staged_downloads = []

    try:
        # Strata
        strata_source = None
        engine_present = None
        linux_engine_present = False

        if items.get("strata", True):
            roots = sc_system.find_strata_roots()

            if roots:
                strata_source = roots[0]
            else:
                sc_console.write_step("Strata is not on this PC - installing it now so the bundle can carry it")
                strata_source = sc_install.install_strata_code(sc_data.PINNED_STRATA)

            if strata_source:
                if _same_or_under(dest, strata_source) or _same_or_under(strata_source, dest):
                    sc_console.fail("the bundle folder cannot overlap with the Strata install folder: %s" % dest)

                comp_dir = sc_system.strata_components_dir()
                if comp_dir and os.path.isdir(comp_dir):
                    if _same_or_under(dest, comp_dir) or _same_or_under(comp_dir, dest):
                        sc_console.fail("the bundle folder cannot overlap with the Strata components folder: %s" % dest)
                sc_system.prune_broken_strata_components(strata_source)
                engine_names = (
                    ("strata.exe", "strata-q4-lite.exe", "strata-inkling.exe", "strata-hy4.exe", "strata-ling32.exe")
                    if sc_paths.IS_WINDOWS else
                    ("strata", "strata-q4-lite", "strata-inkling", "strata-hy4", "strata-ling32")
                )
                engine_present = any(
                    bool(sc_util.find_matching_file(search_dir, eng_name))
                    for search_dir in (strata_source, comp_dir)
                    if search_dir and os.path.isdir(search_dir)
                    for eng_name in engine_names
                )

                if not engine_present:
                    sc_console.write_warn("the copied Strata install has no engine file on this PC - the bundle "
                               "cannot serve models until a networked -Setup re-creates the engine")
        else:
            sc_console.write_warn("Strata unchecked: the offline machine gets no server at all")
            sc_console.write_skip("Strata not packed")

        # OpenCode
        opencode_source = None
        opencode_version = state_json.get("OpenCodeVersion")

        if items.get("opencode", True):
            if os.path.isfile(sc_paths.OPENCODE_EXE):
                opencode_source = sc_paths.OPENCODE_EXE
            else:
                sc_console.write_step("OpenCode is not on this PC - downloading the baseline build for the bundle")
                opencode_source = stage_release_asset(
                    "anomalyco/opencode",
                    "opencode-windows-x64-baseline.zip" if sc_paths.IS_WINDOWS else "opencode-linux-x64-baseline.tar.gz",
                    "opencode.exe" if sc_paths.IS_WINDOWS else "opencode", "opencode-unpack")

                if opencode_source:
                    staged_downloads.append(os.path.join(sc_paths.APP_DIR, "opencode-unpack"))

            if not opencode_version:
                rel = sc_util.get_latest_release("anomalyco/opencode")
                if isinstance(rel, dict) and rel.get("tag_name"):
                    opencode_version = str(rel["tag_name"])
        else:
            sc_console.write_skip("OpenCode unchecked: the offline machine runs Strata only "
                       "(normal Start OpenCode off behavior)")

        # ripgrep
        rg_source = None
        rg_version = state_json.get("RipgrepVersion")

        if items.get("ripgrep", True):
            if os.path.isfile(sc_paths.RG_EXE):
                rg_source = sc_paths.RG_EXE
            else:
                sc_console.write_step("ripgrep is not on this PC - downloading it for the bundle")
                rg_source = stage_release_asset("BurntSushi/ripgrep", sc_paths.RG_ASSET_FILTER,
                                                "rg.exe" if sc_paths.IS_WINDOWS else "rg", "ripgrep-unpack")

                if rg_source:
                    staged_downloads.append(os.path.join(sc_paths.APP_DIR, "ripgrep-unpack"))

            if not rg_version:
                rel = sc_util.get_latest_release("BurntSushi/ripgrep")
                if isinstance(rel, dict) and rel.get("tag_name"):
                    rg_version = str(rel["tag_name"])
        else:
            sc_console.write_skip("ripgrep unchecked: OpenCode search on the offline machine will be slower")

        # Container & WSL assets (Linux Strata engine, Linux OpenCode + ripgrep binaries, Docker/Podman image tarballs)
        pack_containers = bool(items.get("containers", True))
        sandbox_staged = False
        exported_images = []
        strata_ver = (sc_install.get_strata_version(strata_source, state_json)
                      if strata_source else None)
        if not strata_ver or strata_ver == "unknown":
            strata_ver = state_json.get("StrataVersion") or sc_data.PINNED_STRATA

        if pack_containers:
            sc_console.write_step("Preparing container & WSL assets for the offline bundle")

            if strata_source:
                if sc_paths.IS_WINDOWS:
                    try:
                        linux_dir = sc_sandbox.ensure_linux_strata_engine(strata_source)
                        linux_engine_present = bool(linux_dir and os.path.isfile(os.path.join(linux_dir, "strata")))
                    except SystemExit:
                        sc_console.write_warn("could not fetch the Linux Strata engine; container isolation on an offline "
                                   "Windows PC will not have a Linux engine binary")
                    except Exception as exc:
                        sc_console.write_warn("could not fetch the Linux Strata engine (%s)" % exc)
                else:
                    linux_engine_present = bool(sc_sandbox.find_linux_strata_engine_dir(strata_source))

            try:
                ver_for_sandbox = opencode_version or sc_sandbox.sandbox_opencode_version()
                if ver_for_sandbox and not opencode_version:
                    opencode_version = ver_for_sandbox
                sc_sandbox.stage_sandbox_binaries(ver_for_sandbox, False)
                strata_build_dir = os.path.join(sc_paths.SANDBOX_DIR, "strata-build")
                os.makedirs(strata_build_dir, exist_ok=True)
                sc_util.write_text_file(os.path.join(strata_build_dir, "Dockerfile"), sc_data.STRATA_SANDBOX_DOCKERFILE)
                sandbox_staged = True
                sc_console.write_ok("staged Linux OpenCode, ripgrep and Dockerfiles in %s" % sc_paths.SANDBOX_DIR)
            except SystemExit:
                sc_console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries")
            except Exception as exc:
                sc_console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries (%s)" % exc)

            active_backend = None
            active_tool = None
            preferred_backends = []
            for cand in (sc_util.saved_isolation(saved_cfg), sc_util.saved_strata_isolation(saved_cfg), "docker", "podman"):
                if cand in sc_sandbox.CONTAINER_BACKENDS and cand not in preferred_backends:
                    preferred_backends.append(cand)

            for name in preferred_backends:
                tool, _detail = sc_sandbox.container_ready(sc_sandbox.CONTAINER_BACKENDS[name])
                if tool:
                    active_backend = sc_sandbox.CONTAINER_BACKENDS[name]
                    active_tool = tool
                    break

            if active_tool and active_backend:
                images_stage_dir = os.path.join(sc_paths.APP_DIR, "container-images-stage")
                shutil.rmtree(images_stage_dir, ignore_errors=True)
                os.makedirs(images_stage_dir, exist_ok=True)
                staged_downloads.append(images_stage_dir)

                images_to_export = []

                if sandbox_staged:
                    try:
                        oc_tag = sc_sandbox.ensure_sandbox_image(active_backend, active_tool, False)
                        images_to_export.append(("opencode-sandbox.tar", oc_tag))
                    except SystemExit:
                        sc_console.write_warn("could not build OpenCode sandbox image (%s) for the offline bundle"
                                   % sc_sandbox.sandbox_image_tag(opencode_version))
                    except Exception as exc:
                        sc_console.write_warn("could not build OpenCode sandbox image (%s)" % exc)

                if strata_source:
                    try:
                        st_tag = sc_sandbox.ensure_strata_sandbox_image(active_backend, active_tool, strata_ver)
                        images_to_export.append(("strata-sandbox.tar", st_tag))
                    except SystemExit:
                        sc_console.write_warn("could not build Strata sandbox image (%s) for the offline bundle"
                                   % sc_sandbox.strata_sandbox_image_tag(strata_ver))
                    except Exception as exc:
                        sc_console.write_warn("could not build Strata sandbox image (%s)" % exc)

                rc, _lines = sc_util.run_native(active_tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
                if rc != 0:
                    sc_console.write_info("pulling %s for the offline bundle" % sc_data.SANDBOX_RELAY_IMAGE)
                    # small image, but a slow registry should not be cut off by the
                    # 600 s run_native default either
                    sc_util.run_native(active_tool, ["pull", sc_data.SANDBOX_RELAY_IMAGE], timeout=1800)
                rc, _lines = sc_util.run_native(active_tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
                if rc == 0:
                    images_to_export.append(("sandbox-relay.tar", sc_data.SANDBOX_RELAY_IMAGE))
                else:
                    sc_console.write_warn("could not pull %s for the offline bundle" % sc_data.SANDBOX_RELAY_IMAGE)

                for tar_name, img_tag in images_to_export:
                    tar_path = os.path.join(images_stage_dir, tar_name)
                    sc_console.write_info("exporting container image %s -> %s" % (img_tag, tar_name))
                    try:
                        proc = subprocess.run([active_tool, "save", "-o", tar_path, img_tag],
                                              capture_output=True, text=True, errors="replace", timeout=600)
                    except (OSError, subprocess.SubprocessError) as exc:
                        if os.path.isfile(tar_path) or os.path.islink(tar_path):
                            try:
                                os.remove(tar_path)
                            except OSError:
                                pass
                        sc_console.write_warn("could not export container image %s (%s)"
                                   % (img_tag, _sanitize_log_text(exc) or "save failed"))
                        continue

                    if proc.returncode == 0 and os.path.isfile(tar_path):
                        exported_images.append({"arcname": "containers/" + tar_name,
                                                "file": tar_name,
                                                "tag": img_tag,
                                                "path": tar_path})
                    else:
                        if os.path.isfile(tar_path) or os.path.islink(tar_path):
                            try:
                                os.remove(tar_path)
                            except OSError:
                                pass
                        raw_lines = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()[-2:]
                        detail = [_sanitize_log_text(line) for line in raw_lines if _sanitize_log_text(line)]
                        sc_console.write_warn("could not export container image %s (%s)"
                                   % (img_tag, " | ".join(detail) if detail else "save failed"))
            else:
                sc_console.write_info("neither Docker nor Podman is running on this PC - Linux binaries and Dockerfiles "
                           "are packed, but pre-built container image tarballs could not be exported")
        else:
            sc_console.write_skip("Container & WSL assets unchecked: Linux engine, Linux binaries and container images not packed")

        # free space check
        found_models = sc_system.find_local_models(saved_cfg)
        found_models_by_name = {}
        model_reports = []
        model_gb = 0.0

        for name, path, gb in found_models:
            if not _is_safe_single_name(name):
                sc_console.write_warn("skipping model with unsafe folder name: %r" % (name,))
                continue

            found_models_by_name[name] = path
            entry = models_choice.get(name)

            if isinstance(entry, dict):
                include = bool(entry.get("include", True))
            else:
                include = True if entry is None else bool(entry)

            model_reports.append({"name": name, "path": path, "size_gb": gb, "included": include})

            if include:
                model_gb += gb

        tools_gb = 0.0

        if strata_source:
            tools_gb += sc_system.get_folder_gb(strata_source)
            comp_dir_for_size = sc_system.strata_components_dir()
            if comp_dir_for_size and os.path.isdir(comp_dir_for_size):
                tools_gb += sc_system.get_folder_gb(comp_dir_for_size)

        for source in (opencode_source, rg_source):
            if source and os.path.isfile(source):
                tools_gb += os.path.getsize(source) / (1024 ** 3)

        if sandbox_staged and os.path.isdir(sc_paths.SANDBOX_DIR):
            tools_gb += sc_system.get_folder_gb(sc_paths.SANDBOX_DIR)

        for img in exported_images:
            if os.path.isfile(img["path"]):
                tools_gb += os.path.getsize(img["path"]) / (1024 ** 3)

        need_gb = round(model_gb + tools_gb * 0.6 + 1, 1)

        if sc_system.get_free_gb(dest) < need_gb:
            sc_console.fail("not enough free space on the bundle drive: about %s GB needed at %s." % (need_gb, dest),
                 "Pick another -Dest folder with room, or uncheck the models.")

        # models: loose copies in the bundle (never zipped)
        models_out = os.path.abspath(os.path.join(dest, "models"))
        os.makedirs(models_out, exist_ok=True)
        configured_model_dir = os.path.abspath(
            state_json.get("DataDir") or sc_util.default_model_folder(saved_cfg))

        copied_models = 0

        for report in model_reports:
            if not report["included"]:
                continue

            model_name = report["name"]
            if not _is_safe_single_name(model_name):
                sc_console.write_warn("skipping model with invalid name: %r" % (model_name,))
                continue

            target = os.path.abspath(os.path.normpath(os.path.join(models_out, model_name)))
            if (not sc_system.path_is_under(target, models_out)
                    or os.path.normcase(target) == os.path.normcase(models_out)):
                sc_console.write_warn("skipping model %s: target path is outside bundle models folder" % model_name)
                continue

            discovered_src = found_models_by_name.get(model_name)
            entry = models_choice.get(model_name)
            candidate_src = entry.get("path") if isinstance(entry, dict) else None
            src = discovered_src

            if isinstance(candidate_src, str) and candidate_src.strip():
                norm_cand = os.path.abspath(os.path.normpath(candidate_src))
                if (discovered_src
                        and os.path.normcase(norm_cand) == os.path.normcase(os.path.abspath(discovered_src))):
                    src = norm_cand
                elif (os.path.isdir(norm_cand)
                        and not os.path.islink(norm_cand)
                        and sc_system.path_is_under(norm_cand, configured_model_dir)
                        and not _same_or_under(norm_cand, dest)
                        and not _same_or_under(dest, norm_cand)):
                    src = norm_cand
                else:
                    sc_console.write_warn("ignoring untrusted model path for %s; using discovered model folder"
                               % model_name)

            if not src or not os.path.isdir(src) or os.path.islink(src):
                sc_console.write_warn("model folder for %s is gone; nothing copied" % model_name)
                continue

            src = os.path.abspath(os.path.normpath(src))
            if os.path.normcase(src) == os.path.normcase(target):
                copied_models += 1
                continue

            if _same_or_under(dest, src) or _same_or_under(src, dest):
                sc_console.write_warn("skipping model %s: source folder overlaps with bundle destination" % model_name)
                continue

            if os.path.islink(target) or os.path.isfile(target):
                sc_console.write_warn("a model folder named %s already exists in the bundle - it will be replaced"
                           % model_name)
                try:
                    os.remove(target)
                except OSError:
                    pass
            elif os.path.isdir(target):
                sc_console.write_info("an existing bundle copy of %s was found - resuming into it "
                           "(files already copied at the right size are skipped)" % model_name)

            sc_console.write_step("Copying model %s (%.1f GB) into the bundle - this can take a long time"
                       % (model_name, report["size_gb"]))

            try:
                _copy_model_folder(src, target, model_name)
                copied_models += 1
            except Exception as exc:
                sc_console.write_warn("the model folder copy failed (%s)" % exc)
                sc_console.write_warn("the partial copy at %s was kept; running -MakeOffline again "
                           "resumes it instead of starting over" % target)

        if not model_reports:
            sc_console.write_info("the models folder in the bundle is empty and kept: drop GGUF files into it by hand "
                       "before the offline machine runs reconstruct.py")

        # the zip
        zip_path = os.path.join(dest, BUNDLE_ZIP_NAME)
        tmp_zip_path = "%s.tmp.%d" % (zip_path, os.getpid())
        sc_console.write_step("Writing the bundle zip (everything except the models)")

        file_entries = []

        companions = ["strata-coder.py"]
        try:
            companions += sorted(n for n in os.listdir(scripts_dir)
                                 if n.startswith("sc_") and n.endswith(".py"))
        except OSError:
            pass
        companions += ["setup.py", "status.py", "README.md", "CODE_STRUCTURE.md", "SECURITY.md"]

        for name in companions:
            src = os.path.join(scripts_dir, name)

            if os.path.isfile(src) and not os.path.islink(src):
                file_entries.append(("scripts/" + name, src))

        if opencode_source and os.path.isfile(opencode_source):
            file_entries.append(("opencode/" + os.path.basename(opencode_source), opencode_source))

        if rg_source and os.path.isfile(rg_source):
            file_entries.append(("ripgrep/" + os.path.basename(rg_source), rg_source))

        if os.path.isfile(sc_paths.SETUP_PATH):
            file_entries.append(("settings/setup.json", sc_paths.SETUP_PATH))

        if os.path.isfile(sc_paths.STRATA_SETTINGS_PATH):
            file_entries.append(("settings/strata-settings.json", sc_paths.STRATA_SETTINGS_PATH))

        for img in exported_images:
            if os.path.isfile(img["path"]):
                file_entries.append((img["arcname"], img["path"]))

        strata_install = sc_install.strata_install_dir(strata_source) if strata_source else None
        strata_comp_dir = sc_system.strata_components_dir() if strata_source else None

        manifest = {
            "version": 1,
            "built": time.strftime("%Y-%m-%d %H:%M"),
            "strata_root": {"name": os.path.basename(strata_install)} if strata_install else None,
            "strata_version": strata_ver if strata_source else state_json.get("StrataVersion"),
            "opencode_version": opencode_version,
            "ripgrep_version": rg_version,
            "model_tag": state_json.get("Model"),
            "engine_present": engine_present,
            "linux_engine_present": linux_engine_present,
            "venv_python": os.path.join(".venv", "Scripts" if sc_paths.IS_WINDOWS else "bin",
                                        "python.exe" if sc_paths.IS_WINDOWS else "python"),
            "opencode": bool(opencode_source),
            "ripgrep": bool(rg_source),
            "containers": pack_containers,
            "sandbox_staged": sandbox_staged,
            "container_images": [{"file": img["file"], "tag": img["tag"], "arcname": img["arcname"]}
                                 for img in exported_images],
            "models": model_reports,
            "paths": {
                "app_dir": sc_paths.APP_DIR,
                "components_dir": strata_comp_dir,
                "strata_root": strata_source,
                "model_dir": configured_model_dir,
                "strata_settings": sc_paths.STRATA_SETTINGS_PATH,
            },
        }

        try:
            with zipfile.ZipFile(tmp_zip_path, "w", zipfile.ZIP_DEFLATED) as handle:
                for arcname, src in file_entries:
                    if os.path.isfile(src):
                        # docker save tarballs are already compressed layers;
                        # re-deflating them burns minutes of CPU for ~0% gain
                        compress = (zipfile.ZIP_STORED if arcname.lower().endswith(".tar")
                                    else zipfile.ZIP_DEFLATED)
                        handle.write(src, arcname, compress_type=compress)

                if strata_install and os.path.isdir(strata_install):
                    arc_root = "strata/" + os.path.basename(strata_install)

                    for current, _dirs, files in os.walk(strata_install):
                        _dirs[:] = [
                            d for d in _dirs
                            if not os.path.islink(os.path.join(current, d))
                            and not _same_or_under(os.path.join(current, d), dest)
                        ]
                        rel = os.path.relpath(current, strata_install)
                        arc = arc_root if rel == "." else arc_root + "/" + rel.replace(os.sep, "/")

                        for name in files:
                            full_path = os.path.join(current, name)
                            if not os.path.islink(full_path) and os.path.isfile(full_path):
                                handle.write(full_path, arc + "/" + name)

                if strata_comp_dir and os.path.isdir(strata_comp_dir) and not os.path.islink(strata_comp_dir):
                    for current, _dirs, files in os.walk(strata_comp_dir):
                        _dirs[:] = [
                            d for d in _dirs
                            if not os.path.islink(os.path.join(current, d))
                            and d != "partial"
                            and not _same_or_under(os.path.join(current, d), dest)
                        ]
                        rel = os.path.relpath(current, strata_comp_dir)
                        arc = "components" if rel == "." else "components/" + rel.replace(os.sep, "/")

                        for name in files:
                            if name == "update.lock":
                                continue
                            full_path = os.path.join(current, name)
                            if not os.path.islink(full_path) and os.path.isfile(full_path):
                                handle.write(full_path, arc + "/" + name)

                if sandbox_staged and os.path.isdir(sc_paths.SANDBOX_DIR):
                    excluded_sandbox_dirs = ("strata-run", "images", "unpack-opencode", "unpack-rg")
                    for current, _dirs, files in os.walk(sc_paths.SANDBOX_DIR):
                        rel = os.path.relpath(current, sc_paths.SANDBOX_DIR)
                        _dirs[:] = [
                            d for d in _dirs
                            if not os.path.islink(os.path.join(current, d))
                            and not (rel == "." and d in excluded_sandbox_dirs)
                            and not _same_or_under(os.path.join(current, d), dest)
                        ]
                        parts = [] if rel == "." else rel.split(os.sep)
                        if parts and parts[0] in excluded_sandbox_dirs:
                            continue
                        arc = "sandbox" if rel == "." else "sandbox/" + rel.replace(os.sep, "/")

                        for name in files:
                            full_path = os.path.join(current, name)
                            if not os.path.islink(full_path) and os.path.isfile(full_path):
                                handle.write(full_path, arc + "/" + name)

                handle.writestr("manifest.json", json.dumps(manifest, indent=2))

            os.replace(tmp_zip_path, zip_path)
        except BaseException as exc:
            if os.path.isfile(tmp_zip_path) or os.path.islink(tmp_zip_path):
                try:
                    os.remove(tmp_zip_path)
                except OSError:
                    pass
            if isinstance(exc, Exception):
                sc_console.fail("the bundle zip could not be written (%s)" % exc)
            raise
    finally:
        for stage in staged_downloads:
            shutil.rmtree(stage, ignore_errors=True)

    # the reconstitution script and the how-to notes
    sc_util.write_text_file(os.path.join(dest, "reconstruct.py"), sc_data.OFFLINE_RECONSTRUCT_TEXT)

    if not sc_paths.IS_WINDOWS:
        try:
            os.chmod(os.path.join(dest, "reconstruct.py"), 0o755)
        except OSError:
            pass

    readme_lines = [
        "STRATA CODER OFFLINE BUNDLE - built %s" % time.strftime("%Y-%m-%d"),
        "",
        "This folder holds: offline-bundle.zip (everything except the models),",
        "a models folder with a loose copy of each chosen model (kept even when empty,",
        "drop GGUF files there if you copied the models off by hand),",
        "and reconstruct.py, which puts everything back at the normal locations",
        "for the offline machine's own user.",
        "",
        "Steps on the offline machine (no network needed):",
        "  1. copy this whole folder somewhere writable and run:",
        "         python reconstruct.py",
        "  2. it prints where the strata_coder scripts landed (Documents\\strata_coder);",
        "     from your project folder run that script path to start the server",
        "     (add the scode shortcut with -Alias if you like)",
        "",
        "Notes:",
        "  - the zip was written on the source PC; the Strata engine inside it was",
        "    compiled for the source PC's GPU - a very different GPU may need a",
        "    networked -Setup instead of this bundle",
    ]

    if exported_images:
        readme_lines.append("  - container images (%s) are packed in the zip;"
                            % ", ".join(img["tag"] for img in exported_images))
        readme_lines.append("    reconstruct.py loads them into Docker/Podman automatically if running,")
        readme_lines.append("    and saves the .tar files under strata-coder\\sandbox\\images")
    elif pack_containers:
        readme_lines.append("  - Linux Strata engine and Linux OpenCode/ripgrep binaries are packed,")
        readme_lines.append("    but Docker/Podman was not running when the bundle was built so no")
        readme_lines.append("    pre-built container image .tar archives were exported")

    if not manifest["opencode"]:
        readme_lines.append("  - no OpenCode in this bundle: runs hold the server in the small window;")
        readme_lines.append("    Close stops it (or stop manually with -Stop when no window can show)")

    if copied_models == 0:
        readme_lines.append("  - NO MODELS WERE COPIED: put GGUF folders into the models folder here")
        readme_lines.append("    (or straight into ai-models\\models) before this machine can serve")
        readme_lines.append("    anything - without models the setup is not functional")

    sc_util.write_text_file(os.path.join(dest, "README-offline.txt"), "\n".join(readme_lines) + "\n")

    sc_console.write_ok("offline bundle ready: %s (zip: %s, loose models folder kept, reconstruct.py beside it)"
             % (dest, BUNDLE_ZIP_NAME))
    sc_console.write_info("copy the WHOLE folder - zip, models, reconstruct.py, README-offline.txt - to the DVD or media")

    if copied_models == 0:
        sc_console.write_warn("no models were copied to the bundle: their GGUF files must be added to the bundle's "
                   "models folder by hand, or the offline machine's setup will not be functional")
