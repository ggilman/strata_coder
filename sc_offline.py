# offline bundle: the composition is strata's - engine staging (the install
# folders, the Linux engine, the sandbox images), the manifest's engine fields,
# the engine archive, the README lines and the model discovery - while the
# shared pieces live in localcode_lib.offline and are called under their
# library names: the helpers, release staging, the console menu
# (prompt_selection), the -MakeOffline dispatch (make_bundle, called by the
# entry) and the build pieces (ensure_dest, copy_chosen_models,
# pick_container_backend, export_images, check_free_space, write_bundle_zip,
# write_reconstruct, write_readme, cleanup_staged). The bundle survives an
# air-gapped transfer.

import os
import shutil
import time
from localcode_lib import cli
from localcode_lib import console
from localcode_lib import offline as offline_mod
from localcode_lib import system
import sc_data
import sc_install
import sc_paths
import sc_sandbox
import sc_system
from localcode_lib import util

OFFLINE_SELECTION_ENV = offline_mod.SELECTION_ENV
OFFLINE_GUI_CHILD_ENV = offline_mod.GUI_CHILD_ENV
BUNDLE_ZIP_NAME = offline_mod.BUNDLE_ZIP_NAME


def ask_offline_selection(dest_arg):
    """The console bundle menu: destination, the tools and container assets, each found model."""
    menu = cli.load_setup()
    saved = util.read_json(sc_paths.SETUP_PATH)
    if not isinstance(saved, dict):
        saved = {}

    return offline_mod.prompt_selection(
        menu.OFFLINE_QUESTIONS,
        ("strata", "opencode", "ripgrep", "containers"),
        sc_system.find_local_models(saved),
        dest_arg)


def build_offline_bundle(selection):
    """Stage the checked pieces, write one offline-bundle.zip (everything but the
    models), the loose models folder (kept even when empty), reconstruct.py and
    README-offline.txt into the bundle folder."""
    if not isinstance(selection, dict):
        selection = {}

    scripts_dir = os.path.abspath(os.path.dirname(sc_paths.SCRIPT_PATH))
    dest = offline_mod.ensure_dest(
        selection, forbidden_dirs=(sc_paths.APP_DIR, sc_paths.SANDBOX_DIR, scripts_dir))

    raw_items = selection.get("items")
    items = raw_items if isinstance(raw_items, dict) else {}
    raw_models_choice = selection.get("models")
    models_choice = raw_models_choice if isinstance(raw_models_choice, dict) else {}
    raw_state_json = util.read_json(sc_paths.STATE_PATH)
    state_json = raw_state_json if isinstance(raw_state_json, dict) else {}
    raw_saved_cfg = util.read_json(sc_paths.SETUP_PATH)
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
                console.write_step("Strata is not on this PC - installing it now so the bundle can carry it")
                strata_source = sc_install.install_strata_code(sc_data.PINNED_STRATA)

            if strata_source:
                if (offline_mod.same_or_under(dest, strata_source)
                        or offline_mod.same_or_under(strata_source, dest)):
                    console.fail("the bundle folder cannot overlap with the Strata install folder: %s" % dest)

                comp_dir = sc_system.strata_components_dir()
                if comp_dir and os.path.isdir(comp_dir):
                    if (offline_mod.same_or_under(dest, comp_dir)
                            or offline_mod.same_or_under(comp_dir, dest)):
                        console.fail("the bundle folder cannot overlap with the Strata components folder: %s" % dest)
                sc_system.prune_broken_strata_components(strata_source)
                engine_names = (
                    ("strata.exe", "strata-q4-lite.exe", "strata-inkling.exe", "strata-hy4.exe", "strata-ling32.exe")
                    if sc_paths.IS_WINDOWS else
                    ("strata", "strata-q4-lite", "strata-inkling", "strata-hy4", "strata-ling32")
                )
                engine_present = any(
                    bool(util.find_matching_file(search_dir, eng_name))
                    for search_dir in (strata_source, comp_dir)
                    if search_dir and os.path.isdir(search_dir)
                    for eng_name in engine_names
                )

                if not engine_present:
                    console.write_warn("the copied Strata install has no engine file on this PC - the bundle "
                               "cannot serve models until a networked -Setup re-creates the engine")
        else:
            console.write_warn("Strata unchecked: the offline machine gets no server at all")
            console.write_skip("Strata not packed")

        # OpenCode
        opencode_source = None
        opencode_version = state_json.get("OpenCodeVersion")

        if items.get("opencode", True):
            if not os.path.isfile(sc_paths.OPENCODE_EXE):
                console.write_step("OpenCode is not on this PC - downloading the baseline build for the bundle")

            opencode_source, staged_dir = offline_mod.stage_host_or_download(
                sc_paths.OPENCODE_EXE,
                "anomalyco/opencode",
                "opencode-windows-x64-baseline.zip" if sc_paths.IS_WINDOWS else "opencode-linux-x64-baseline.tar.gz",
                "opencode.exe" if sc_paths.IS_WINDOWS else "opencode", "opencode-unpack")

            if staged_dir:
                staged_downloads.append(staged_dir)

            if not opencode_version:
                rel = util.get_latest_release("anomalyco/opencode")
                if isinstance(rel, dict) and rel.get("tag_name"):
                    opencode_version = str(rel["tag_name"])
        else:
            console.write_skip("OpenCode unchecked: the offline machine runs Strata only "
                       "(normal Start OpenCode off behavior)")

        # ripgrep
        rg_source = None
        rg_version = state_json.get("RipgrepVersion")

        if items.get("ripgrep", True):
            if not os.path.isfile(sc_paths.RG_EXE):
                console.write_step("ripgrep is not on this PC - downloading it for the bundle")

            rg_source, staged_dir = offline_mod.stage_host_or_download(
                sc_paths.RG_EXE, "BurntSushi/ripgrep", sc_paths.RG_ASSET_FILTER,
                "rg.exe" if sc_paths.IS_WINDOWS else "rg", "ripgrep-unpack")

            if staged_dir:
                staged_downloads.append(staged_dir)

            if not rg_version:
                rel = util.get_latest_release("BurntSushi/ripgrep")
                if isinstance(rel, dict) and rel.get("tag_name"):
                    rg_version = str(rel["tag_name"])
        else:
            console.write_skip("ripgrep unchecked: OpenCode search on the offline machine will be slower")

        # Container & WSL assets (Linux Strata engine, Linux OpenCode + ripgrep binaries, Docker/Podman image tarballs)
        pack_containers = bool(items.get("containers", True))
        sandbox_staged = False
        exported_images = []
        strata_ver = (sc_install.get_strata_version(strata_source, state_json)
                      if strata_source else None)
        if not strata_ver or strata_ver == "unknown":
            strata_ver = state_json.get("StrataVersion") or sc_data.PINNED_STRATA

        if pack_containers:
            console.write_step("Preparing container & WSL assets for the offline bundle")

            if strata_source:
                if sc_paths.IS_WINDOWS:
                    try:
                        linux_dir = sc_sandbox.ensure_linux_strata_engine(strata_source)
                        linux_engine_present = bool(linux_dir and os.path.isfile(os.path.join(linux_dir, "strata")))
                    except SystemExit:
                        console.write_warn("could not fetch the Linux Strata engine; container isolation on an offline "
                                   "Windows PC will not have a Linux engine binary")
                    except Exception as exc:
                        console.write_warn("could not fetch the Linux Strata engine (%s)" % exc)
                else:
                    linux_engine_present = bool(sc_sandbox.find_linux_strata_engine_dir(strata_source))

            try:
                ver_for_sandbox = opencode_version or sc_sandbox.sandbox_opencode_version()
                if ver_for_sandbox and not opencode_version:
                    opencode_version = ver_for_sandbox
                sc_sandbox.stage_sandbox_binaries(ver_for_sandbox, False)
                strata_build_dir = os.path.join(sc_paths.SANDBOX_DIR, "strata-build")
                os.makedirs(strata_build_dir, exist_ok=True)
                util.write_text_file(os.path.join(strata_build_dir, "Dockerfile"), sc_data.STRATA_SANDBOX_DOCKERFILE)
                sandbox_staged = True
                console.write_ok("staged Linux OpenCode, ripgrep and Dockerfiles in %s" % sc_paths.SANDBOX_DIR)
            except SystemExit:
                console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries")
            except Exception as exc:
                console.write_warn("could not stage the Linux OpenCode/ripgrep sandbox binaries (%s)" % exc)

            preferred_backends = []
            for cand in (util.saved_isolation(saved_cfg), util.saved_engine_isolation(saved_cfg), "docker", "podman"):
                if cand in sc_sandbox.CONTAINER_BACKENDS and cand not in preferred_backends:
                    preferred_backends.append(cand)

            _backend_name, active_backend, active_tool = offline_mod.pick_container_backend(preferred_backends)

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
                        console.write_warn("could not build OpenCode sandbox image (%s) for the offline bundle"
                                   % sc_sandbox.sandbox_image_tag(opencode_version))
                    except Exception as exc:
                        console.write_warn("could not build OpenCode sandbox image (%s)" % exc)

                if strata_source:
                    try:
                        st_tag = sc_sandbox.ensure_strata_sandbox_image(active_backend, active_tool, strata_ver)
                        images_to_export.append(("strata-sandbox.tar", st_tag))
                    except SystemExit:
                        console.write_warn("could not build Strata sandbox image (%s) for the offline bundle"
                                   % sc_sandbox.strata_sandbox_image_tag(strata_ver))
                    except Exception as exc:
                        console.write_warn("could not build Strata sandbox image (%s)" % exc)

                rc, _lines = util.run_native(active_tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
                if rc != 0:
                    console.write_info("pulling %s for the offline bundle" % sc_data.SANDBOX_RELAY_IMAGE)
                    # small image, but a slow registry should not be cut off by the
                    # 600 s run_native default either
                    util.run_native(active_tool, ["pull", sc_data.SANDBOX_RELAY_IMAGE], timeout=1800)
                rc, _lines = util.run_native(active_tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
                if rc == 0:
                    images_to_export.append(("sandbox-relay.tar", sc_data.SANDBOX_RELAY_IMAGE))
                else:
                    console.write_warn("could not pull %s for the offline bundle" % sc_data.SANDBOX_RELAY_IMAGE)

                exported_images.extend(
                    offline_mod.export_images(active_tool, images_to_export, images_stage_dir))
            else:
                console.write_info("neither Docker nor Podman is running on this PC - Linux binaries and Dockerfiles "
                           "are packed, but pre-built container image tarballs could not be exported")
        else:
            console.write_skip("Container & WSL assets unchecked: Linux engine, Linux binaries and container images not packed")

        # free space check
        found_models = sc_system.find_local_models(saved_cfg)

        # the space estimate needs the chosen models' size before the copy runs:
        # the same include logic copy_chosen_models applies
        model_gb = 0.0

        for name, _path, gb in found_models:
            if not offline_mod.is_safe_single_name(name):
                continue

            entry = models_choice.get(name) if isinstance(models_choice, dict) else None

            if isinstance(entry, dict):
                include = bool(entry.get("include", True))
            else:
                include = True if entry is None else bool(entry)

            if include:
                model_gb += gb

        tools_gb = 0.0

        if strata_source:
            tools_gb += system.get_folder_gb(strata_source)
            comp_dir_for_size = sc_system.strata_components_dir()
            if comp_dir_for_size and os.path.isdir(comp_dir_for_size):
                tools_gb += system.get_folder_gb(comp_dir_for_size)

        for source in (opencode_source, rg_source):
            if source and os.path.isfile(source):
                tools_gb += os.path.getsize(source) / (1024 ** 3)

        if sandbox_staged and os.path.isdir(sc_paths.SANDBOX_DIR):
            tools_gb += system.get_folder_gb(sc_paths.SANDBOX_DIR)

        for img in exported_images:
            if os.path.isfile(img["path"]):
                tools_gb += os.path.getsize(img["path"]) / (1024 ** 3)

        need_gb = round(model_gb + tools_gb * 0.6 + 1, 1)

        offline_mod.check_free_space(dest, need_gb)

        # models: loose copies in the bundle (never zipped)
        configured_model_dir = os.path.abspath(
            state_json.get("DataDir") or util.default_model_folder(saved_cfg, lambda: util.read_json(sc_paths.STRATA_SETTINGS_PATH)))

        model_reports, _model_gb, copied_models = offline_mod.copy_chosen_models(
            found_models, models_choice, dest, configured_model_dir)

        # the zip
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

        # the directory trees: the engine install, the components folder and the
        # staged sandbox files (the top-level staging leftovers stay out)
        trees = []

        if strata_install and os.path.isdir(strata_install):
            trees.append({"root": strata_install,
                          "arc": "strata/" + os.path.basename(strata_install)})

        if strata_comp_dir and os.path.isdir(strata_comp_dir) and not os.path.islink(strata_comp_dir):
            trees.append({"root": strata_comp_dir, "arc": "components",
                          "exclude_files": {"update.lock"}})

        if sandbox_staged and os.path.isdir(sc_paths.SANDBOX_DIR):
            trees.append({"root": sc_paths.SANDBOX_DIR, "arc": "sandbox",
                          "exclude_dirs": ("strata-run", "images", "unpack-opencode", "unpack-rg")})

        # the shared library rides along inside scripts/: reconstruct.py restores
        # scripts/ paths as they are, so the offline machine gets a working
        # localcode_lib next to the entry (the package only - the submodule's
        # docs stay out, and __pycache__ never travels)
        lib_package = os.path.join(scripts_dir, "localcode_lib", "localcode_lib")

        if os.path.isdir(lib_package):
            trees.append({"root": lib_package, "arc": "scripts/localcode_lib/localcode_lib",
                          "exclude_dirs": {"__pycache__"}})

        offline_mod.write_bundle_zip(dest, file_entries, manifest, trees)
    finally:
        offline_mod.cleanup_staged(staged_downloads)

    # the reconstitution script and the how-to notes
    offline_mod.write_reconstruct(dest, sc_data.OFFLINE_RECONSTRUCT_TEXT)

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

    offline_mod.write_readme(dest, readme_lines)

    console.write_ok("offline bundle ready: %s (zip: %s, loose models folder kept, reconstruct.py beside it)"
             % (dest, BUNDLE_ZIP_NAME))
    console.write_info("copy the WHOLE folder - zip, models, reconstruct.py, README-offline.txt - to the DVD or media")

    if copied_models == 0:
        console.write_warn("no models were copied to the bundle: their GGUF files must be added to the bundle's "
                   "models folder by hand, or the offline machine's setup will not be functional")
