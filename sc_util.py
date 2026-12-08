# general-purpose helpers: settings, downloads, archives, GitHub releases

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import zipfile
import urllib.parse
import urllib.request

import sc_console
import sc_data
import sc_paths


def read_json(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except Exception as exc:
        sc_console.write_warn("could not parse %s (%s); ignoring its contents" % (path, exc))
        return None
def write_text_file(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
def update_profile_block(path, begin, end, block, strip_pattern=None):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    text = ""
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as handle:
            text = handle.read()

    pattern = r"(?ms)^[ \t]*" + re.escape(begin) + r".*?^[ \t]*" + re.escape(end) + r"[ \t]*\r?\n?"
    text = re.sub(pattern, "", text)

    if strip_pattern:
        text = re.sub(strip_pattern, "", text, flags=re.MULTILINE)

    if text and not text.endswith("\n"):
        text += "\n"

    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as handle:
        handle.write(text + block + "\n")
def get_int_setting(value, fallback):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
def saved_isolation(saved):
    """The isolation value of a saved setup.json. Older files stored the offline/sandbox
    booleans instead, so those are migrated: sandbox true was Docker, offline true was local."""
    value = str((saved or {}).get("isolation") or "").strip().lower()

    if value in sc_data.ISOLATION_CHOICES:
        if value == "wsl" and not sc_paths.IS_WINDOWS:
            return "none"
        return value

    if (saved or {}).get("sandbox") is True:
        return "docker"

    if (saved or {}).get("offline") is True:
        return "local"

    return "none"
def saved_strata_isolation(saved):
    """The Strata server isolation value of a saved setup.json ('local' applies only to OpenCode)."""
    value = str((saved or {}).get("strataIsolation") or "").strip().lower()

    if value in sc_data.STRATA_ISOLATION_CHOICES:
        if value == "wsl" and not sc_paths.IS_WINDOWS:
            return "none"
        return value

    return "none"
def default_model_folder(saved):
    """The model folder default: saved setup.json, else Strata's last data_dir if it
    still exists, else the ai-models default."""
    if saved and saved.get("dataDir"):
        return saved["dataDir"]

    prior = read_json(sc_paths.STRATA_SETTINGS_PATH)

    if prior and prior.get("data_dir") and os.path.exists(prior["data_dir"]):
        return prior["data_dir"]

    return os.path.join(os.path.expanduser("~"), "ai-models", "models")
def saved_setup_port(saved=None):
    """The server port saved in setup.json, or the default port."""
    if saved is None:
        saved = read_json(sc_paths.SETUP_PATH)

    port = get_int_setting((saved or {}).get("port"), 0)
    return port if port > 0 else sc_data.DEFAULT_PORT
def default_bundle_folder():
    return os.path.join(os.path.expanduser("~"), "Documents", "strata-offline-bundle")
def save_state(changes):
    state = {}
    existing = read_json(sc_paths.STATE_PATH)
    if isinstance(existing, dict):
        state.update(existing)
    state.update(changes)
    os.makedirs(sc_paths.APP_DIR, exist_ok=True)
    write_text_file(sc_paths.STATE_PATH, json.dumps(state, indent=2))
def run_native(exe, args_list):
    try:
        proc = subprocess.run(
            [exe] + list(args_list),
            capture_output=True,
            text=True,
            errors="replace",
        )
        return proc.returncode, (proc.stdout or "").splitlines()
    except Exception:
        return 1, []
def existing_ancestor(path):
    path = os.path.abspath(path)
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path
def http_head_size(url):
    request = urllib.request.Request(url, method="HEAD")
    request.add_header("User-Agent", "strata-coder")
    with urllib.request.urlopen(request, timeout=15) as response:
        value = response.headers.get("Content-Length")
        return int(value) if value and value.strip().isdigit() else None
def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
def asset_digest_sha256(asset):
    match = re.search(r"sha256[-:\s]*([0-9a-fA-F]{64})", str((asset or {}).get("digest") or ""))
    return match.group(1).lower() if match else None
def _verify_sha256(out_file, expected_sha256, url):
    if not expected_sha256:
        return

    try:
        actual = sha256_of(out_file)
    except OSError as exc:
        raise RuntimeError("could not verify the downloaded file %s (%s)" % (url, exc))

    if actual != expected_sha256:
        try:
            os.remove(out_file)
        except OSError:
            pass
        raise RuntimeError("the download of %s failed its sha256 check; it was removed" % url)
def download_file(url, out_file, expected_sha256=None):
    parent = os.path.dirname(out_file)
    if parent:
        os.makedirs(parent, exist_ok=True)

    local_size = 0
    if os.path.isfile(out_file):
        local_size = os.path.getsize(out_file)

        if expected_sha256:
            try:
                if sha256_of(out_file) == expected_sha256:
                    sc_console.write_info("the file is already fully downloaded")
                    return
            except OSError:
                pass

            sc_console.write_warn("the existing partial file does not match the expected sha256; re-downloading")
            os.remove(out_file)
            local_size = 0
        else:
            try:
                remote_size = http_head_size(url)
                if remote_size and local_size > 0 and remote_size == local_size:
                    sc_console.write_info("the file is already fully downloaded")
                    return
            except Exception:
                pass

    curl = shutil.which("curl.exe" if sc_paths.IS_WINDOWS else "curl") or shutil.which("curl")

    if curl:
        proc = subprocess.run(
            [curl, "-L", "--fail", "--retry", "3", "--retry-delay", "5", "-C", "-",
             "-o", out_file, "-w", "%{http_code}", url],
            capture_output=True, text=True, errors="replace",
        )
        http_code = (proc.stdout or "").strip()

        if proc.returncode == 0:
            _verify_sha256(out_file, expected_sha256, url)
            return

        if proc.returncode == 22 and http_code[-3:] == "416" and local_size > 0:
            sc_console.write_info("the server reports the file is already fully downloaded")
            _verify_sha256(out_file, expected_sha256, url)
            return

        sc_console.write_warn("curl failed with exit code %d; retrying with the built-in downloader" % proc.returncode)
        if os.path.isfile(out_file):
            os.remove(out_file)
    else:
        sc_console.write_warn("curl was not found; the built-in downloader is much slower for large files")

    try:
        request = urllib.request.Request(url)
        request.add_header("User-Agent", "strata-coder")
        with urllib.request.urlopen(request, timeout=600) as response, open(out_file, "wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
    except Exception as exc:
        if os.path.isfile(out_file):
            os.remove(out_file)
        raise RuntimeError("could not download %s (%s)" % (url, exc))

    _verify_sha256(out_file, expected_sha256, url)
def _is_within_directory(base_dir, target_path):
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(target_path)
    try:
        return os.path.commonpath([base_real, target_real]) == base_real
    except ValueError:
        return False
def extract_archive(archive, destination):
    os.makedirs(destination, exist_ok=True)
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                target = os.path.join(destination, member.filename)
                if not _is_within_directory(destination, target):
                    raise RuntimeError("unsafe path in archive: %s" % member.filename)
            zf.extractall(destination)
    else:
        with tarfile.open(archive, "r:*") as tf:
            try:
                tf.extractall(destination, filter="data")
            except TypeError:
                for member in tf.getmembers():
                    target = os.path.join(destination, member.name)
                    if not _is_within_directory(destination, target):
                        raise RuntimeError("unsafe path in archive: %s" % member.name)
                    if member.issym() or member.islnk():
                        link_base = os.path.dirname(target) if member.issym() else destination
                        if not _is_within_directory(destination, os.path.join(link_base, member.linkname)):
                            raise RuntimeError("unsafe link in archive: %s" % member.name)
                tf.extractall(destination)
def get_downloaded_file(url, zip_path, stage, file_filter, expected_sha256=None):
    download_file(url, zip_path, expected_sha256)

    shutil.rmtree(stage, ignore_errors=True)

    try:
        extract_archive(zip_path, stage)
    except Exception as exc:
        shutil.rmtree(stage, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        raise RuntimeError("the archive is damaged (%s); it was removed" % exc)

    staged = find_matching_file(stage, file_filter)

    if not staged:
        shutil.rmtree(stage, ignore_errors=True)
        if os.path.isfile(zip_path):
            os.remove(zip_path)
        raise RuntimeError("%s was not found in the archive" % file_filter)

    return staged
def find_matching_file(root, pattern):
    for current, _dirs, files in os.walk(root):
        for name in files:
            if fnmatch.fnmatch(name, pattern):
                return os.path.join(current, name)
    return None
def get_latest_release(repository, timeout=30, quiet=False):
    try:
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/latest" % repository)
        request.add_header("User-Agent", "strata-coder")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except Exception as exc:
        if not quiet:
            sc_console.write_warn("could not contact GitHub for %s (%s)" % (repository, exc))
        return None
def version_tuple(value):
    return tuple(int(part) for part in re.findall(r"\d+", str(value or "")))
UPDATE_CHECK_SECONDS = 24 * 3600
UPDATES_CACHE_VERSION = 1
UPDATE_REPOSITORIES = (("strata", sc_data.STRATA_REPO), ("coder", sc_data.CODER_REPO))
def check_repo_update(repository, installed_version, cache_field):
    """Quiet once-a-day look for a newer release; returns its tag or None.

    One updates.json under APP_DIR carries every checked repository and they are all
    refreshed in the same pass (even a failed pass is cached), so offline PCs pay at
    most one round of short network attempts per day and never see a warning."""
    if not installed_version or installed_version == "unknown":
        return None

    cache_path = os.path.join(sc_paths.APP_DIR, "updates.json")
    cache = read_json(cache_path)

    if not isinstance(cache, dict) or cache.get("cache") != UPDATES_CACHE_VERSION:
        cache = {}

    try:
        fresh = time.time() - float(cache.get("checked") or 0) < UPDATE_CHECK_SECONDS
    except (TypeError, ValueError):
        fresh = False

    if not fresh:
        cache = {"cache": UPDATES_CACHE_VERSION, "checked": time.time()}

        for field, repo in UPDATE_REPOSITORIES:
            release = get_latest_release(repo, timeout=5, quiet=True)
            tag = (release or {}).get("tag_name")
            cache[field] = tag if is_safe_version(tag) else None

        try:
            write_text_file(cache_path, json.dumps(cache))
        except OSError:
            pass

    latest = cache.get(cache_field)

    if is_safe_version(latest) and version_tuple(latest) > version_tuple(installed_version):
        return latest

    return None
def self_update_code(tag):
    """Move the strata-coder scripts in SC_DIR to release tag; True when files changed.

    A git clone moves with git pull --ff-only, so local edits are never clobbered;
    any other install (a downloaded zip, an offline bundle copy) takes the release
    archive and replaces the top-level .py files."""
    if not is_safe_version(tag):
        sc_console.write_warn("the strata-coder release tag '%s' is not a usable version "
                              "string; skipping the self update" % tag)
        return False

    if os.path.isdir(os.path.join(sc_paths.SC_DIR, ".git")):
        rc, before = run_native("git", ["-C", sc_paths.SC_DIR, "rev-parse", "HEAD"])

        if rc != 0:
            sc_console.write_warn("could not read the git state of %s; keeping the current "
                                  "code" % sc_paths.SC_DIR)
            return False

        rc, _pull_out = run_native("git", ["-C", sc_paths.SC_DIR, "pull", "--ff-only"])

        if rc != 0:
            sc_console.write_warn("git pull --ff-only failed in %s (local edits or a diverged "
                                  "clone); keeping the current code" % sc_paths.SC_DIR)
            return False

        rc, after = run_native("git", ["-C", sc_paths.SC_DIR, "rev-parse", "HEAD"])

        return rc == 0 and after != before

    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, "strata-coder-selfupdate-%s.zip" % tag)
    stage = os.path.join(sc_paths.DOWNLOAD_DIR, "strata-coder-selfupdate")

    try:
        staged = get_downloaded_file(
            "https://github.com/%s/archive/refs/tags/%s.zip" % (sc_data.CODER_REPO, tag),
            zip_path, stage, "strata-coder.py")
    except Exception as exc:
        sc_console.write_warn("could not fetch strata-coder %s (%s); keeping the current "
                              "code" % (tag, exc))
        return False

    source = os.path.dirname(staged)
    changed = False

    for name in sorted(n for n in os.listdir(source) if n.endswith(".py")):
        try:
            shutil.copy2(os.path.join(source, name), os.path.join(sc_paths.SC_DIR, name))
            changed = True
        except OSError as exc:
            sc_console.write_warn("could not replace %s (%s); the self update is "
                                  "incomplete" % (name, exc))

    shutil.rmtree(stage, ignore_errors=True)

    if os.path.isfile(zip_path):
        os.remove(zip_path)

    return changed
def get_release_by_tag(repository, tag):
    try:
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/tags/%s" % (repository, urllib.parse.quote(tag, safe="")))
        request.add_header("User-Agent", "strata-coder")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception:
        return None
SAFE_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
def is_safe_version(version):
    """True when the value can be used safely in folder names, download URLs and image tags."""
    return bool(SAFE_VERSION_RE.match(str(version or "")))
def sanitize_version_tag(value):
    """Strips everything GitHub image tags and download URLs cannot carry from a version."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "", str(value or "")).strip(".")
    return cleaned[:64]
def install_tool_from_release(repo, release, asset_filter, exe_name, dest_exe, stage_name, fail_hint):
    if not release:
        release = get_latest_release(repo)

    if not release:
        sc_console.write_warn("could not install %s; %s" % (repo, fail_hint))
        return None

    assets = release.get("assets", [])
    asset = next((a for a in assets if fnmatch.fnmatch(a.get("name", ""), asset_filter)), None)

    if not asset:
        sc_console.write_warn("%s release %s has no matching x86_64 archive; %s"
                   % (repo, release.get("tag_name", "?"), fail_hint))
        return None

    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, asset["name"])
    stage = os.path.join(sc_paths.APP_DIR, stage_name + "-unpack")

    os.makedirs(sc_paths.DOWNLOAD_DIR, exist_ok=True)

    try:
        staged_exe = get_downloaded_file(asset["browser_download_url"], zip_path, stage, exe_name,
                                         asset_digest_sha256(asset))
    except Exception as exc:
        sc_console.write_warn("could not prepare %s (%s); %s" % (repo, exc, fail_hint))
        return None

    os.makedirs(os.path.dirname(dest_exe), exist_ok=True)
    shutil.move(staged_exe, dest_exe)
    if not sc_paths.IS_WINDOWS:
        try:
            os.chmod(dest_exe, 0o755)
        except OSError:
            pass
    shutil.rmtree(stage, ignore_errors=True)
    if os.path.isfile(zip_path):
        os.remove(zip_path)

    return release
def show_log_tail(path, lines=25):
    if path and os.path.isfile(path):
        sc_console._emit(sc_console.DARKGRAY, "    --- last %d lines of %s ---" % (lines, path))
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read().splitlines()
            for line in content[-lines:]:
                sc_console._emit(None, "    | " + line)
        except Exception:
            pass
