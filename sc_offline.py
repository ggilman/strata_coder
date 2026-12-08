# offline bundle: stage the release assets and pack a self-reconstructing
# bundle that survives an air-gapped transfer

import fnmatch
import json
import os
import hashlib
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
def stage_release_asset(repo, asset_name, exe_name, stage_name):
    """Download a release asset and stage its executable (kept out of the installs)."""
    release = sc_util.get_latest_release(repo)
    asset = next(
        (a for a in (release or {}).get("assets", [])
         if fnmatch.fnmatch(a.get("name", ""), asset_name)),
        None)

    if not asset:
        sc_console.write_warn("could not stage %s: %s release has no %s" % (exe_name, repo, asset_name))
        return None

    stage = os.path.join(sc_paths.APP_DIR, stage_name)
    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, asset["name"])
    os.makedirs(sc_paths.DOWNLOAD_DIR, exist_ok=True)

    try:
        staged = sc_util.get_downloaded_file(asset["browser_download_url"], zip_path, stage, exe_name,
                                     sc_util.asset_digest_sha256(asset))
    except Exception as exc:
        sc_console.write_warn("could not stage %s (%s)" % (exe_name, exc))
        staged = None
    finally:
        if os.path.isfile(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass

    return staged
def ask_offline_selection(dest_arg):
    """The console bundle menu: destination, the tools and container assets, each found model."""
    menu = sc_cli.load_setup()
    saved = sc_util.read_json(sc_paths.SETUP_PATH)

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
        except (ValueError, TypeError):
            sc_console.write_warn("the bundle selection was unreadable; the console menu will ask instead")

    if not selection:
        selection = ask_offline_selection(state["dest"])

    build_offline_bundle(selection)
def bundle_model_hashes(models_out, model_reports, models_choice, found_models):
    """{path, size, sha256} for every file in the bundle's models folder, path relative to the bundle folder.
    The hash is the source file's (state.json's record when its size and time still match), so a copy that
    went wrong is caught when reconstruct.py checks it."""
    integrity = sc_util.load_integrity()
    recorded = integrity.recorded_shards(sc_util.read_json(sc_paths.STATE_PATH) or {})
    sources = {}

    for report in model_reports:
        entry = models_choice.get(report["name"])
        src = entry.get("path") if isinstance(entry, dict) and entry.get("path") else report.get("path")
        if src:
            sources[report["name"]] = src

    out = []

    if not os.path.isdir(models_out):
        return out

    for current, dirs, files in os.walk(models_out):
        dirs.sort()

        for name in sorted(files):
            copy = os.path.join(current, name)
            rel = os.path.relpath(copy, models_out)
            parts = rel.split(os.sep)
            source = None

            if len(parts) > 1 and parts[0] in sources:
                candidate = os.path.join(sources[parts[0]], *parts[1:])
                if os.path.isfile(candidate) and os.path.getsize(candidate) == os.path.getsize(copy):
                    source = candidate

            source = source or copy
            stat = os.stat(source)
            before = recorded.get(os.path.normcase(os.path.abspath(source)))

            if before and before.get("size") == stat.st_size and integrity._same_mtime(before.get("mtime"),
                                                                                         stat.st_mtime):
                sha = before["sha256"].lower()
            else:
                sha = integrity.file_sha256(source)

            out.append({"path": "models/" + rel.replace(os.sep, "/"), "size": stat.st_size, "sha256": sha})

    return out


def bundle_wingman_manifest(model_files, state_json):
    """strata-manifest.json (Wingman's format) for the configured model when every one of its recorded shards
    is in the bundle with the recorded hash, else None."""
    integrity = sc_util.load_integrity()
    shards = list(integrity.recorded_shards(state_json).values())
    model_id = state_json.get("model_id")
    digest = state_json.get("sha256")

    if not shards or not model_id or not isinstance(digest, str):
        return None

    bundled = {(os.path.basename(entry["path"]).lower(), entry["sha256"]) for entry in model_files}

    if not all((os.path.basename(s["path"]).lower(), s["sha256"].lower()) in bundled for s in shards):
        return None

    return integrity.wingman_manifest(model_id, digest.lower())


def build_offline_bundle(selection):
    """Stage the checked pieces, write one offline-bundle.zip (everything but the
    models), the loose models folder (kept even when empty), reconstruct.py and
    README-offline.txt into the bundle folder."""
    dest = os.path.normpath(selection.get("dest") or sc_util.default_bundle_folder())

    try:
        os.makedirs(dest, exist_ok=True)
    except OSError as exc:
        sc_console.fail("the bundle folder cannot be created: %s (%s)" % (dest, exc.strerror or exc))

    if os.path.isfile(os.path.join(dest, BUNDLE_ZIP_NAME)):
        sc_console.write_info("the previous bundle zip at %s will be replaced" % dest)

    items = selection.get("items") or {}
    models_choice = selection.get("models") or {}
    state_json = sc_util.read_json(sc_paths.STATE_PATH) or {}

    staged_downloads = []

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
            engine_present = bool(sc_util.find_matching_file(strata_source,
                                                     "strata.exe" if sc_paths.IS_WINDOWS else "strata"))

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
            if rel and rel.get("tag_name"):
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
            rg_source = stage_release_asset("BurntSushi/ripgrep", sc_data.RG_ASSET_FILTER,
                                            "rg.exe" if sc_paths.IS_WINDOWS else "rg", "ripgrep-unpack")

            if rg_source:
                staged_downloads.append(os.path.join(sc_paths.APP_DIR, "ripgrep-unpack"))

        if not rg_version:
            rel = sc_util.get_latest_release("BurntSushi/ripgrep")
            if rel and rel.get("tag_name"):
                rg_version = str(rel["tag_name"])
    else:
        sc_console.write_skip("ripgrep unchecked: OpenCode search on the offline machine will be slower")

    # Container & WSL assets (Linux Strata engine, Linux OpenCode + ripgrep binaries, Docker/Podman image tarballs)
    pack_containers = bool(items.get("containers", True))
    sandbox_staged = False
    exported_images = []
    strata_ver = state_json.get("StrataVersion") or (
        os.path.basename(strata_source).split("strata-")[-1] if strata_source else sc_data.PINNED_STRATA)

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
            sc_util.write_text_file(os.path.join(strata_build_dir, "Dockerfile"), sc_util.pinned_dockerfile(sc_data.STRATA_SANDBOX_DOCKERFILE))
            sandbox_staged = True
            sc_console.write_ok("staged Linux OpenCode, ripgrep and Dockerfiles in %s" % sc_paths.SANDBOX_DIR)
        except SystemExit:
            sc_console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries")
        except Exception as exc:
            sc_console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries (%s)" % exc)

        active_backend = None
        active_tool = None
        saved_cfg = sc_util.read_json(sc_paths.SETUP_PATH) or {}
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

            try:
                sc_util.ensure_pinned_image(active_tool, sc_data.SANDBOX_RELAY_IMAGE)
                rc, _lines = sc_util.run_native(active_tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
            except SystemExit:
                sc_console.write_warn("the relay image %s is not packed: it is not pinned or could not be pulled"
                           % sc_data.SANDBOX_RELAY_IMAGE)
                rc = 1
            if rc == 0:
                images_to_export.append(("sandbox-relay.tar", sc_data.SANDBOX_RELAY_IMAGE))
            else:
                sc_console.write_warn("could not pull %s for the offline bundle" % sc_data.SANDBOX_RELAY_IMAGE)

            for tar_name, img_tag in images_to_export:
                tar_path = os.path.join(images_stage_dir, tar_name)
                sc_console.write_info("exporting container image %s -> %s" % (img_tag, tar_name))
                proc = subprocess.run([active_tool, "save", "-o", tar_path, img_tag],
                                      capture_output=True, text=True, errors="replace")
                if proc.returncode == 0 and os.path.isfile(tar_path):
                    exported_images.append({"arcname": "containers/" + tar_name,
                                            "file": tar_name,
                                            "tag": img_tag,
                                            "path": tar_path})
                else:
                    detail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-2:]
                    sc_console.write_warn("could not export container image %s (%s)"
                               % (img_tag, " | ".join(detail) if detail else "save failed"))
        else:
            sc_console.write_info("neither Docker nor Podman is running on this PC - Linux binaries and Dockerfiles "
                       "are packed, but pre-built container image tarballs could not be exported")
    else:
        sc_console.write_skip("Container & WSL assets unchecked: Linux engine, Linux binaries and container images not packed")

    # free space check
    found_models = sc_system.find_local_models(sc_util.read_json(sc_paths.SETUP_PATH))
    model_reports = []
    model_gb = 0.0

    for name, path, gb in found_models:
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
    models_out = os.path.join(dest, "models")
    os.makedirs(models_out, exist_ok=True)

    copied_models = 0

    for report in model_reports:
        if not report["included"]:
            continue

        entry = models_choice.get(report["name"])
        src = None

        if isinstance(entry, dict) and entry.get("path"):
            src = entry.get("path")
        else:
            for name, path, gb in found_models:
                if name == report["name"]:
                    src = path
                    break

        if not src or not os.path.isdir(src):
            sc_console.write_warn("model folder for %s is gone; nothing copied" % report["name"])
            continue

        target = os.path.normpath(os.path.join(models_out, report["name"]))

        if os.path.normpath(src) == target:
            copied_models += 1
            continue

        if os.path.exists(target):
            sc_console.write_warn("a model folder named %s already exists in the bundle - it will be replaced"
                       % report["name"])
            shutil.rmtree(target, ignore_errors=True)

        sc_console.write_step("Copying model %s (%.1f GB) into the bundle - this can take a long time"
                   % (report["name"], report["size_gb"]))

        try:
            shutil.copytree(src, target)
            copied_models += 1
        except Exception as exc:
            sc_console.write_warn("the model folder copy failed (%s)" % exc)

    if not model_reports:
        sc_console.write_info("the models folder in the bundle is empty and kept: drop GGUF files into it by hand "
                   "before the offline machine runs reconstruct.py")

    # the zip
    zip_path = os.path.join(dest, BUNDLE_ZIP_NAME)
    sc_console.write_step("Writing the bundle zip (everything except the models)")

    file_entries = []
    scripts_dir = os.path.dirname(sc_paths.SCRIPT_PATH)

    companions = ["strata-coder.py"]
    try:
        companions += sorted(n for n in os.listdir(scripts_dir)
                             if n.startswith("sc_") and n.endswith(".py"))
    except OSError:
        pass
    companions += ["setup.py", "status.py", "integrity.py", "pins.json", "README.md", "CODE_STRUCTURE.md"]

    for name in companions:
        src = os.path.join(scripts_dir, name)

        if os.path.isfile(src):
            file_entries.append(("scripts/" + name, src))

    if opencode_source:
        file_entries.append(("opencode/" + os.path.basename(opencode_source), opencode_source))

    if rg_source:
        file_entries.append(("ripgrep/" + os.path.basename(rg_source), rg_source))

    # setup.json goes in without the API key settings (written with writestr below): the offline machine
    # makes its own key when -ApiKey on is kept ("requireApiKey" stays)
    bundle_setup = sc_util.read_json(sc_paths.SETUP_PATH) if os.path.isfile(sc_paths.SETUP_PATH) else None

    if isinstance(bundle_setup, dict):
        for secret_key in ("api_key", "apiKey", "api_key_file"):
            bundle_setup.pop(secret_key, None)

    if os.path.isfile(sc_paths.STRATA_SETTINGS_PATH):
        file_entries.append(("settings/strata-settings.json", sc_paths.STRATA_SETTINGS_PATH))

    for img in exported_images:
        if os.path.isfile(img["path"]):
            file_entries.append((img["arcname"], img["path"]))

    manifest = {
        "version": 1,
        "built": time.strftime("%Y-%m-%d %H:%M"),
        "strata_root": {"name": os.path.basename(strata_source)} if strata_source else None,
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
            "strata_root": strata_source,
            "model_dir": state_json.get("DataDir") or sc_util.default_model_folder(sc_util.read_json(sc_paths.SETUP_PATH)),
            "strata_settings": sc_paths.STRATA_SETTINGS_PATH,
        },
    }

    # every file gets {path, size, sha256} in the manifest; reconstruct.py checks each before placing it
    integrity = sc_util.load_integrity()
    zip_hashes = []

    def put_file(handle, src, arcname):
        zip_hashes.append({"path": arcname, "size": os.path.getsize(src), "sha256": integrity.file_sha256(src)})
        handle.write(src, arcname)

    def put_bytes(handle, arcname, data):
        zip_hashes.append({"path": arcname, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        handle.writestr(arcname, data)

    sc_console.write_step("Hashing the bundle's model files")
    manifest["model_files"] = bundle_model_hashes(models_out, model_reports, models_choice, found_models)
    sc_console.write_ok("%d model file(s) hashed" % len(manifest["model_files"]))

    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as handle:
            for arcname, src in file_entries:
                put_file(handle, src, arcname)

            if isinstance(bundle_setup, dict):
                put_bytes(handle, "settings/setup.json", json.dumps(bundle_setup, indent=2).encode("utf-8"))

            if strata_source:
                arc_root = "strata/" + os.path.basename(strata_source)

                for current, _dirs, files in os.walk(strata_source):
                    rel = os.path.relpath(current, strata_source)
                    arc = arc_root if rel == "." else arc_root + "/" + rel.replace(os.sep, "/")

                    for name in files:
                        put_file(handle, os.path.join(current, name), arc + "/" + name)

            if sandbox_staged and os.path.isdir(sc_paths.SANDBOX_DIR):
                for current, _dirs, files in os.walk(sc_paths.SANDBOX_DIR):
                    rel = os.path.relpath(current, sc_paths.SANDBOX_DIR)
                    parts = [] if rel == "." else rel.split(os.sep)
                    if parts and parts[0] in ("strata-run", "images", "unpack-opencode", "unpack-rg"):
                        continue
                    arc = "sandbox" if rel == "." else "sandbox/" + rel.replace(os.sep, "/")

                    for name in files:
                        put_file(handle, os.path.join(current, name), arc + "/" + name)

            manifest["files"] = zip_hashes
            handle.writestr("manifest.json", json.dumps(manifest, indent=2))
    except Exception as exc:
        sc_console.fail("the bundle zip could not be written (%s)" % exc)

    zip_sha = integrity.file_sha256(zip_path)
    sc_util.write_text_file(os.path.join(dest, BUNDLE_ZIP_NAME + ".sha256"), "%s  %s\n" % (zip_sha, BUNDLE_ZIP_NAME))
    sc_console.write_ok("bundle zip SHA-256: %s (also in %s.sha256; compare it on the offline machine)"
             % (zip_sha, BUNDLE_ZIP_NAME))

    wingman = bundle_wingman_manifest(manifest["model_files"], state_json)

    if wingman:
        sc_util.write_text_file(os.path.join(dest, "strata-manifest.json"), json.dumps(wingman, indent=2))
        sc_console.write_ok("strata-manifest.json written for Wingman (copy it into Wingman's config folder or point "
                 "STRATA_MANIFEST at it)")
    else:
        sc_console.write_warn("no strata-manifest.json for Wingman: the configured model's files are not in the bundle "
                   "or have no recorded hash")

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
        "Integrity:",
        "  - offline-bundle.zip.sha256 holds the zip's SHA-256; reconstruct.py prints",
        "    the SHA-256 it finds - compare it with the value recorded when the",
        "    bundle was built (keep that value apart from the media)",
        "  - every file in the zip and every model file has a SHA-256 in the",
        "    manifest; reconstruct.py checks all of them and stops on any mismatch",
        "    before it places anything",
        "  - strata-manifest.json (when present) is the model hash list in Wingman's",
        "    format: copy it into Wingman's config folder or point STRATA_MANIFEST at it",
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
