# general-purpose helpers: settings, downloads, archives, GitHub releases

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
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
def network_disabled():
    """The no-network switch: -NoNetwork on (setup.json "noNetwork") or STRATA_CODER_NO_NETWORK=1."""
    if (os.environ.get("STRATA_CODER_NO_NETWORK") or "").strip() == "1":
        return True

    saved = read_json(sc_paths.SETUP_PATH) if os.path.isfile(sc_paths.SETUP_PATH) else None
    return bool((saved or {}).get("noNetwork")) if isinstance(saved, dict) else False


def require_network(what):
    """Stop before a step that needs the network when the no-network switch is on."""
    if network_disabled():
        sc_console.fail("%s needs network access, and the no-network switch is on." % what,
             "Bring it in with an offline bundle (-MakeOffline on a networked PC, then reconstruct.py), "
             "or turn the switch off: scode -NoNetwork off")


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
    if network_disabled():
        raise RuntimeError("the no-network switch is on, so %s is not downloaded" % url)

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
    check_pinned_download(url, zip_path)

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
# ----------------------------------------------------------------------------------------------------
# Download pins (pins.json): every download is checked against a SHA-256 there, and only versions listed
# there are installed or offered by -Update
# ----------------------------------------------------------------------------------------------------

REPO_TOOLS = {"anomalyco/opencode": "opencode", "BurntSushi/ripgrep": "ripgrep", "Niko1221/Strata": "strata"}
GITHUB_ASSET_RE = re.compile(r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/?#]+)$")


def load_pins():
    return load_integrity().load_pins(sc_paths.PINS_PATH)


def unpinned_allowed():
    """STRATA_ALLOW_UNPINNED=1 (Strata's own switch) lets a tester take what pins.json does not pin."""
    if (os.environ.get("STRATA_ALLOW_UNPINNED") or "").strip() != "1":
        return False

    if network_disabled():
        sc_console.fail("STRATA_ALLOW_UNPINNED=1 is refused while the no-network switch is on.",
             "Unset STRATA_ALLOW_UNPINNED, or turn the switch off with: scode -NoNetwork off")

    return True


def check_pinned_file(tool, version, asset, path):
    """Stop unless path's SHA-256 is the one pins.json pins for this tool's version and asset. The file is
    removed on a mismatch, or when nothing is pinned (unless STRATA_ALLOW_UNPINNED=1)."""
    integrity = load_integrity()
    expected = integrity.pinned_hash(load_pins(), tool, version, asset)
    actual = integrity.file_sha256(path)

    if expected and actual == expected:
        sc_console.write_ok("%s matches its pinned SHA-256" % asset)
        return

    if not expected and unpinned_allowed():
        sc_console.write_warn("%s %s is not pinned in pins.json (STRATA_ALLOW_UNPINNED=1): SHA-256 %s"
                   % (tool, asset, actual))
        return

    try:
        os.remove(path)
    except OSError:
        pass

    if expected:
        sc_console.fail("%s does not match its pinned SHA-256 (pinned %s, downloaded %s); it was removed."
             % (asset, expected, actual),
             "Do not use this file. Check the release with its publisher before changing pins.json.")

    sc_console.fail("%s %s (%s) is not pinned in pins.json; it was removed. Its SHA-256 is %s."
         % (tool, version, asset, actual),
         "Check that value against the publisher's release, then add it to pins.json under "
         "%s.versions.%s, and run again." % (tool, version))


def show_pin_hash(path):
    """-PinHash: the values pins.json needs for a file, an archive (also its tree digest) or a folder."""
    integrity = load_integrity()
    path = os.path.abspath(os.path.expanduser(path))

    if os.path.isdir(path):
        sc_console.write_info("tree digest of %s: %s" % (path, integrity.tree_digest(path)))
        return

    if not os.path.isfile(path):
        sc_console.fail("-PinHash: no such file or folder: %s" % path)

    sc_console.write_info("SHA-256 of %s: %s" % (os.path.basename(path), integrity.file_sha256(path)))

    lower = path.lower()

    if lower.endswith((".zip", ".tar.gz", ".tgz", ".tar")):
        stage = os.path.join(sc_paths.APP_DIR, "pin-hash-unpack")
        shutil.rmtree(stage, ignore_errors=True)

        try:
            extract_archive(path, stage)
            entries = [os.path.join(stage, name) for name in os.listdir(stage)]
            inner = entries[0] if len(entries) == 1 and os.path.isdir(entries[0]) else stage
            sc_console.write_info("tree digest of its files (pins.json strata.versions.<tag>.tree): %s"
                       % integrity.tree_digest(inner))
        finally:
            shutil.rmtree(stage, ignore_errors=True)


def github_release(repository, tag):
    try:
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/tags/%s" % (repository, tag))
        request.add_header("User-Agent", "strata-coder")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception as exc:
        sc_console.write_warn("could not contact GitHub for %s %s (%s)" % (repository, tag, exc))
        return None


def get_latest_release(repository):
    """The newest release of a repository that pins.json lists (GitHub's latest only with
    STRATA_ALLOW_UNPINNED=1), or None. Never contacts GitHub while the no-network switch is on."""
    if network_disabled():
        sc_console.write_info("no network (-NoNetwork): not asking GitHub about %s" % repository)
        return None

    tool = REPO_TOOLS.get(repository)
    versions = load_integrity().pinned_versions(load_pins(), tool) if tool else []

    if versions:
        return github_release(repository, versions[-1])

    if not unpinned_allowed():
        sc_console.write_warn("no %s version is pinned in pins.json, so none is downloaded (see README, Download pins)"
                   % (tool or repository))
        return None

    try:
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/latest" % repository)
        request.add_header("User-Agent", "strata-coder")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception as exc:
        sc_console.write_warn("could not contact GitHub for %s (%s)" % (repository, exc))
        return None
def check_pinned_download(url, path):
    """Check a GitHub release asset against pins.json; any other URL counts as unpinned."""
    match = GITHUB_ASSET_RE.match(url)
    tool = REPO_TOOLS.get(match.group(1)) if match else None

    if not match or not tool:
        check_pinned_file("download", "-", os.path.basename(path), path)
        return

    check_pinned_file(tool, match.group(2), match.group(3), path)


def pinned_image_digest(image):
    images = load_pins().get("images")
    value = images.get(image) if isinstance(images, dict) else None

    if isinstance(value, str) and re.match(r"^sha256:[0-9a-f]{64}$", value.strip().lower()):
        return value.strip().lower()

    return None


def pinned_dockerfile(text):
    """A Dockerfile with its FROM image pinned by digest (name:tag@sha256:...)."""
    def pin(match):
        image = match.group(1)
        digest = pinned_image_digest(image)

        if digest:
            return "FROM %s@%s" % (image, digest)

        if unpinned_allowed():
            sc_console.write_warn("base image %s is not pinned in pins.json (STRATA_ALLOW_UNPINNED=1)" % image)
            return match.group(0)

        sc_console.fail("the container base image %s is not pinned in pins.json." % image,
             "Add its registry digest under images (see README, Download pins), or switch isolation off.")

    return re.sub(r"(?m)^FROM (\S+)$", pin, text)


def image_repo_digests(tool, image):
    proc = subprocess.run([tool, "image", "inspect", "--format", "{{json .RepoDigests}}", image],
                          capture_output=True, text=True, errors="replace")

    if proc.returncode != 0:
        return None

    try:
        digests = json.loads((proc.stdout or "").strip() or "[]")
    except ValueError:
        digests = []

    return [str(d).split("@", 1)[-1].lower() for d in (digests or [])]


def ensure_pinned_image(tool, image):
    """Make sure the local image is the pinned one: pulled by digest and tagged, or already present with that
    digest. An image loaded from an offline bundle has no registry digest; reconstruct.py checked its file."""
    digest = pinned_image_digest(image)
    present = image_repo_digests(tool, image)

    if present is not None:
        if digest and digest in present:
            return True
        if not present:
            sc_console.write_info("%s was loaded from an image archive (checked by reconstruct.py)" % image)
            return True
        if not digest and unpinned_allowed():
            return True

    if not digest:
        if unpinned_allowed():
            sc_console.write_warn("%s is not pinned in pins.json (STRATA_ALLOW_UNPINNED=1)" % image)
            return True
        sc_console.fail("the container image %s is not pinned in pins.json." % image,
             "Add its registry digest under images (see README, Download pins), or switch isolation off.")

    if network_disabled():
        sc_console.fail("the container image %s (%s) is not on this PC and the no-network switch is on." % (image, digest),
             "Load it from an offline bundle (reconstruct.py) or turn the switch off.")

    name = image.rsplit(":", 1)[0] if ":" in image.split("/")[-1] else image
    sc_console.write_info("pulling %s@%s" % (name, digest))
    rc, _lines = run_native(tool, ["pull", "%s@%s" % (name, digest)])

    if rc != 0:
        sc_console.fail("could not pull %s@%s." % (name, digest), "Check network access and run the script again.")

    run_native(tool, ["tag", "%s@%s" % (name, digest), image])
    return True


def get_release_by_tag(repository, tag):
    if network_disabled():
        return None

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


def load_integrity():
    """integrity.py (model hashes, API key file, pins), loaded once from beside strata-coder.py."""
    global _INTEGRITY

    if _INTEGRITY is None:
        import importlib.util

        if not os.path.isfile(sc_paths.INTEGRITY_PATH):
            sc_console.fail("integrity.py must sit next to strata-coder.py to check model hashes, keys and pins.",
                            "Restore integrity.py next to strata-coder.py and run again.")

        spec = importlib.util.spec_from_file_location("strata_integrity", sc_paths.INTEGRITY_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _INTEGRITY = module

    return _INTEGRITY


_INTEGRITY = None


def update_setup(changes):
    """Merge changes into setup.json (None removes a key) and return the new contents."""
    current = read_json(sc_paths.SETUP_PATH)
    current = current if isinstance(current, dict) else {}

    for key, value in changes.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value

    os.makedirs(sc_paths.APP_DIR, exist_ok=True)
    write_text_file(sc_paths.SETUP_PATH, json.dumps(current, indent=2))
    return current


def clear_conversation_spill(data_dir):
    """The engine can park conversations (their KV cache, derived from prompt text) in
    <model folder>/conversation-spill. Unless -KeepConversationSpill on, scode empties it when the server
    starts and stops, so nothing derived from a prompt stays on disk between sessions."""
    if not data_dir or (read_json(sc_paths.SETUP_PATH) or {}).get("keepConversationSpill"):
        return

    spill = os.path.join(data_dir, "conversation-spill")

    if not os.path.isdir(spill):
        return

    removed = 0

    for entry in os.listdir(spill):
        if entry == ".lock":
            continue

        path = os.path.join(spill, entry)

        try:
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed += 1
        except OSError:
            pass

    if removed:
        sc_console.write_info("removed %d parked conversation file(s) from %s" % (removed, spill))
