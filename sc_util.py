# general-purpose helpers: settings, downloads, archives, GitHub releases

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
import urllib.parse
import urllib.request

import sc_console
import sc_data
import sc_paths


def read_json(path):
    if not path:
        return None
    try:
        if sc_console._is_symlink_or_reparse(path) or not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            return json.load(handle)
    except Exception as exc:
        sc_console.write_warn("could not parse %s (%s); ignoring its contents" % (path, exc))
        return None
def write_text_file(path, text):
    if sc_console._is_symlink_or_reparse(path):
        raise OSError("refusing to write through symlink or reparse point: %s" % path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
        if sc_console._is_symlink_or_reparse(parent):
            raise OSError("refusing to write in symlinked directory: %s" % parent)
    if sc_console._is_symlink_or_reparse(path):
        raise OSError("refusing to write through symlink or reparse point: %s" % path)
    with open(path, "w", encoding="utf-8", errors="replace", newline="\n") as handle:
        handle.write(text)
def update_profile_block(path, begin, end, block, strip_pattern=None):
    """Replace (or add) the marked block in a profile file; True when written,
    False when refused or the write failed (a warning is printed either way)."""
    if sc_console._is_symlink_or_reparse(path):
        sc_console.write_warn("refusing to update symlinked profile file: %s" % path)
        return False
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
        if sc_console._is_symlink_or_reparse(parent):
            sc_console.write_warn("refusing to update profile in symlinked directory: %s" % parent)
            return False

    text = ""
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
    except OSError as exc:
        sc_console.write_warn("could not read %s (%s)" % (path, exc))
        return False

    pattern = r"(?ms)^[ \t]*" + re.escape(begin) + r".*?^[ \t]*" + re.escape(end) + r"[ \t]*\r?\n?"
    text = re.sub(pattern, "", text)

    if strip_pattern:
        text = re.sub(strip_pattern, "", text, flags=re.MULTILINE)

    if text and not text.endswith("\n"):
        text += "\n"

    try:
        with open(path, "w", encoding="utf-8", errors="replace", newline="\n") as handle:
            handle.write(text + block + "\n")
        return True
    except OSError as exc:
        sc_console.write_warn("could not update %s (%s)" % (path, exc))
        return False
def get_int_setting(value, fallback):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
def saved_isolation(saved):
    """The isolation value of a saved setup.json. Older files stored the offline/sandbox
    booleans instead, so those are migrated: sandbox true was Docker, offline true was local."""
    data = saved if isinstance(saved, dict) else {}
    value = str(data.get("isolation") or "").strip().lower()

    if value in sc_data.ISOLATION_CHOICES:
        if value == "wsl" and not sc_paths.IS_WINDOWS:
            return "none"
        return value

    if data.get("sandbox") is True:
        return "docker"

    if data.get("offline") is True:
        return "local"

    return "none"
def saved_strata_isolation(saved):
    """The Strata server isolation value of a saved setup.json ('local' applies only to OpenCode)."""
    data = saved if isinstance(saved, dict) else {}
    value = str(data.get("strataIsolation") or "").strip().lower()

    if value in sc_data.STRATA_ISOLATION_CHOICES:
        if value == "wsl" and not sc_paths.IS_WINDOWS:
            return "none"
        return value

    return "none"
def default_model_folder(saved):
    """The model folder default: saved setup.json, else Strata's last data_dir if it
    still exists, else the ai-models default."""
    if isinstance(saved, dict) and saved.get("dataDir"):
        return str(saved["dataDir"])

    prior = read_json(sc_paths.STRATA_SETTINGS_PATH)

    if isinstance(prior, dict) and prior.get("data_dir"):
        try:
            if os.path.exists(str(prior["data_dir"])):
                return str(prior["data_dir"])
        except OSError:
            pass

    return os.path.join(os.path.expanduser("~"), "ai-models", "models")
def saved_setup_port(saved=None):
    """The server port saved in setup.json, or the default port."""
    if saved is None:
        saved = read_json(sc_paths.SETUP_PATH)

    data = saved if isinstance(saved, dict) else {}
    port = get_int_setting(data.get("port"), 0)
    return port if 0 < port <= 65535 else sc_data.DEFAULT_PORT
def default_bundle_folder():
    return os.path.join(os.path.expanduser("~"), "Documents", "strata-offline-bundle")
def save_state(changes):
    state = {}
    existing = read_json(sc_paths.STATE_PATH)
    if isinstance(existing, dict):
        state.update(existing)
    if isinstance(changes, dict):
        state.update(changes)
    try:
        os.makedirs(sc_paths.APP_DIR, exist_ok=True)
        write_text_file(sc_paths.STATE_PATH, json.dumps(state, indent=2))
    except OSError as exc:
        sc_console.write_warn("could not save state to %s (%s)" % (sc_paths.STATE_PATH, exc))
def no_window_flags():
    """Windows creationflags that keep a spawned console tool from flashing a
    window. Callers running detached (the setup GUI child has no console) would
    otherwise get a brief console flash for every probe. Ignored when the parent
    already owns a console, so CLI callers keep their current behavior."""
    flags = 0
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        flags |= subprocess.CREATE_NO_WINDOW
    return flags
# every spawned console tool gets an overall timeout: a wedged driver, a hung docker
# CLI, or a stalled network call must not freeze strata-coder forever. Callers that
# know better (probes, git) pass a tighter value.
NATIVE_TIMEOUT = 600
def run_native(exe, args_list, timeout=NATIVE_TIMEOUT):
    try:
        proc = subprocess.run(
            [exe] + list(args_list),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=no_window_flags(),
            timeout=timeout,
        )
        return proc.returncode, (proc.stdout or "").splitlines()
    except subprocess.TimeoutExpired:
        sc_console.write_warn("%s did not finish within %d seconds; giving up on it" % (exe, timeout))
        return 124, []
    except Exception:
        return 1, []
def existing_ancestor(path):
    if not path:
        return ""
    try:
        path = os.path.abspath(str(path))
        while path and not os.path.exists(path):
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
        return path
    except OSError:
        return ""
def _safe_remove(path):
    if not path:
        return
    try:
        if os.path.isfile(path) or os.path.islink(path):
            os.remove(path)
    except OSError:
        pass
def _validate_http_url(url):
    text = str(url or "").strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("unsupported or unsafe URL scheme: %s" % url)
    return text
class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_http_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)
def _urlopen(request, timeout=30):
    _validate_http_url(request.full_url)
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    return opener.open(request, timeout=timeout)
def http_head_size(url):
    url = _validate_http_url(url)
    request = urllib.request.Request(url, method="HEAD")
    request.add_header("User-Agent", "strata-coder")
    with _urlopen(request, timeout=15) as response:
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

    expected = str(expected_sha256).strip().lower()
    try:
        actual = sha256_of(out_file)
    except OSError as exc:
        _safe_remove(out_file)
        raise RuntimeError("could not verify the downloaded file %s (%s)" % (url, exc))

    if actual != expected:
        _safe_remove(out_file)
        raise RuntimeError("the download of %s failed its sha256 check; it was removed" % url)
def download_file(url, out_file, expected_sha256=None):
    url = _validate_http_url(url)
    expected_norm = str(expected_sha256).strip().lower() if expected_sha256 else None
    if sc_console._is_symlink_or_reparse(out_file):
        raise RuntimeError("refusing to download into symlink or reparse point: %s" % out_file)
    parent = os.path.dirname(out_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
        if sc_console._is_symlink_or_reparse(parent):
            raise RuntimeError("refusing to download into symlinked directory: %s" % parent)

    remote_size = None
    if os.path.isfile(out_file):
        try:
            local_size = os.path.getsize(out_file)
        except OSError:
            local_size = 0

        if expected_norm:
            try:
                if sha256_of(out_file) == expected_norm:
                    sc_console.write_info("the file is already fully downloaded")
                    return
            except OSError:
                pass

            sc_console.write_warn("the existing file does not match the expected sha256; re-downloading")
            _safe_remove(out_file)
        else:
            try:
                remote_size = http_head_size(url)
                if remote_size and local_size > 0 and remote_size == local_size:
                    sc_console.write_info("the file is already fully downloaded")
                    return
            except Exception:
                pass

    # Two runs downloading the same target at once (e.g. -MakeOffline beside scode)
    # would share one .part file and interleave their writes into a torn result.
    # The shared .part name stays - it is what lets an interrupted download resume
    # on the next run - so the write is serialized with a per-target lock instead.
    lock_path = out_file + ".part.lock"
    try:
        download_lock = sc_console.lock_file(lock_path)
    except OSError:
        sc_console.write_info("another download is already writing %s; waiting for it to finish"
                              % os.path.basename(out_file))
        download_lock = sc_console.lock_file_blocking(lock_path)

    try:
        # the other run may have finished the download while this one waited on
        # the lock; re-check before starting a second full transfer
        if os.path.isfile(out_file):
            complete = False
            if expected_norm:
                try:
                    complete = sha256_of(out_file) == expected_norm
                except OSError:
                    complete = False
            elif remote_size:
                try:
                    complete = os.path.getsize(out_file) == remote_size
                except OSError:
                    complete = False
            if complete:
                sc_console.write_info("the file is already fully downloaded")
                return

        _download_into_tmp(url, out_file, expected_norm, remote_size)
    finally:
        sc_console.unlock_file(download_lock)


def _open_download_tmp(path):
    """Open the .part for writing with O_NOFOLLOW where the platform has it: a
    .part swapped for a symlink between the check above and this open is refused
    by the kernel instead of followed."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    return os.fdopen(os.open(path, flags, 0o600), "wb")


def _download_into_tmp(url, out_file, expected_norm, remote_size):
    tmp_file = out_file + ".part"
    if sc_console._is_symlink_or_reparse(tmp_file):
        _safe_remove(tmp_file)
    tmp_size = 0
    if os.path.isfile(tmp_file):
        try:
            tmp_size = os.path.getsize(tmp_file)
        except OSError:
            tmp_size = 0

    curl = shutil.which("curl.exe" if sc_paths.IS_WINDOWS else "curl") or shutil.which("curl")

    # a 20+ GB download must not look like a hang: show curl's progress bar on a
    # terminal, and keep non-terminal runs quiet (the meter would spam the log)
    show_progress = bool(getattr(sys.stdout, "isatty", lambda: False)())

    if curl:
        curl_args = [curl, "-L", "--proto", "=http,https", "--proto-redir", "=http,https",
                     "--fail", "--retry", "3", "--retry-delay", "5", "--connect-timeout", "20",
                     "-C", "-", "-o", tmp_file, "-w", "%{http_code}"]
        # every option must come BEFORE the "--" URL terminator: a flag appended
        # after it is treated as a second URL, not an option
        if show_progress:
            curl_args.append("--progress-bar")
        else:
            curl_args[1:1] = ["-sS"]
        curl_args += ["--", url]
        # stdout stays a pipe (it carries the -w http code); stderr is inherited so
        # the progress bar is visible while the download runs
        proc = subprocess.run(
            curl_args,
            stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", errors="replace",
        )
        http_code = (proc.stdout or "").strip()

        if proc.returncode == 0 or (proc.returncode == 22 and http_code[-3:] == "416" and tmp_size > 0):
            if proc.returncode == 22:
                sc_console.write_info("the server reports the file is already fully downloaded")
            _verify_sha256(tmp_file, expected_norm, url)
            try:
                final_size = os.path.getsize(tmp_file)
            except OSError as exc:
                _safe_remove(tmp_file)
                raise RuntimeError("could not inspect downloaded file %s (%s)" % (url, exc))
            if not expected_norm and remote_size and final_size != remote_size:
                _safe_remove(tmp_file)
                raise RuntimeError("incomplete download of %s (%d of %d bytes)" % (url, final_size, remote_size))
            os.replace(tmp_file, out_file)
            return

        sc_console.write_warn("curl failed with exit code %d; retrying with the built-in downloader" % proc.returncode)
        _safe_remove(tmp_file)
    else:
        sc_console.write_warn("curl was not found; the built-in downloader is much slower for large files")
        _safe_remove(tmp_file)

    try:
        request = urllib.request.Request(url)
        request.add_header("User-Agent", "strata-coder")
        # _urlopen is the first context manager so a failed connection never
        # creates the file descriptor at all
        with _urlopen(request, timeout=600) as response, _open_download_tmp(tmp_file) as handle:
            cl_header = response.headers.get("Content-Length")
            total_size = int(cl_header.strip()) if cl_header and cl_header.strip().isdigit() else (remote_size or 0)
            downloaded = 0
            last_beat = 0.0
            digest = hashlib.sha256() if expected_norm else None
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                if digest is not None:
                    # hash while streaming so verification adds no second full read
                    digest.update(chunk)
                downloaded += len(chunk)
                now = time.time()
                if show_progress and total_size > 0 and now - last_beat >= 0.25:
                    last_beat = now
                    sys.stdout.write("\r  %3d%%  %.2f/%.2f GB"
                                     % (min(100, downloaded * 100 // total_size),
                                        downloaded / (1024.0 ** 3),
                                        total_size / (1024.0 ** 3)))
                    sys.stdout.flush()
            if show_progress:
                sys.stdout.write("\n")
                sys.stdout.flush()
            if total_size > 0 and downloaded != total_size:
                raise RuntimeError("incomplete download (%d of %d bytes)" % (downloaded, total_size))
    except Exception as exc:
        if show_progress:
            try:
                sys.stdout.write("\n")
                sys.stdout.flush()
            except Exception:
                pass
        _safe_remove(tmp_file)
        raise RuntimeError("could not download %s (%s)" % (url, exc))

    if digest is not None:
        if digest.hexdigest() != expected_norm:
            _safe_remove(tmp_file)
            raise RuntimeError("the download of %s failed its sha256 check; it was removed" % url)
    else:
        _verify_sha256(tmp_file, expected_norm, url)
    try:
        os.replace(tmp_file, out_file)
    except OSError as exc:
        _safe_remove(tmp_file)
        raise RuntimeError("could not finalize download of %s (%s)" % (url, exc))
def _is_within_directory(base_dir, target_path):
    try:
        base_real = os.path.realpath(os.path.abspath(base_dir))
        target_real = os.path.realpath(os.path.abspath(target_path))
        return os.path.commonpath([base_real, target_real]) == base_real
    except (ValueError, OSError):
        return False
def _validate_archive_member_path(destination, member_name):
    raw = str(member_name or "")
    if not raw or "\x00" in raw:
        raise RuntimeError("unsafe path in archive: %r" % member_name)
    if raw.startswith(("/", "\\")) or os.path.isabs(raw):
        raise RuntimeError("unsafe absolute path in archive: %s" % raw)
    drive, _tail = os.path.splitdrive(raw)
    if drive or ":" in raw.replace("\\", "/").split("/")[0]:
        raise RuntimeError("unsafe drive path in archive: %s" % raw)
    parts = re.split(r"[/\\]+", raw)
    if ".." in parts:
        raise RuntimeError("unsafe traversal path in archive: %s" % raw)
    clean_parts = [p for p in parts if p and p != "."]
    if not clean_parts:
        return destination
    target = os.path.join(destination, *clean_parts)
    if not _is_within_directory(destination, target):
        raise RuntimeError("unsafe path outside destination in archive: %s" % raw)
    return target
def extract_archive(archive, destination):
    if sc_console._is_symlink_or_reparse(destination):
        raise RuntimeError("refusing to extract into symlink or reparse point: %s" % destination)
    os.makedirs(destination, exist_ok=True)
    for current, dirs, files in os.walk(destination, followlinks=False):
        for name in list(dirs) + list(files):
            if sc_console._is_symlink_or_reparse(os.path.join(current, name)):
                raise RuntimeError("refusing to extract into directory containing symlinks: %s" % destination)
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                _validate_archive_member_path(destination, member.filename)
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode not in (0, 0o040000, 0o100000):
                    raise RuntimeError("unsafe special file or symlink in archive: %s" % member.filename)
            zf.extractall(destination)
    else:
        with tarfile.open(archive, "r:*") as tf:
            members = tf.getmembers()
            for member in members:
                _validate_archive_member_path(destination, member.name)
                if (member.issym() or member.islnk() or member.isfifo()
                        or member.ischr() or member.isblk() or member.isdev()
                        or not (member.isfile() or member.isdir())):
                    raise RuntimeError("unsafe special file or link in archive: %s" % member.name)
            try:
                tf.extractall(destination, members=members, filter="data")
            except TypeError:
                tf.extractall(destination, members=members)
def get_downloaded_file(url, zip_path, stage, file_filter, expected_sha256=None):
    download_file(url, zip_path, expected_sha256)

    shutil.rmtree(stage, ignore_errors=True)

    try:
        extract_archive(zip_path, stage)
    except Exception as exc:
        shutil.rmtree(stage, ignore_errors=True)
        _safe_remove(zip_path)
        raise RuntimeError("the archive is damaged (%s); it was removed" % exc)

    staged = find_matching_file(stage, file_filter)

    if not staged:
        shutil.rmtree(stage, ignore_errors=True)
        _safe_remove(zip_path)
        raise RuntimeError("%s was not found in the archive" % file_filter)

    return staged
def find_matching_file(root, pattern):
    if not root or sc_console._is_symlink_or_reparse(root):
        return None
    for current, _dirs, files in os.walk(root, followlinks=False):
        _dirs[:] = [d for d in _dirs if not sc_console._is_symlink_or_reparse(os.path.join(current, d))]
        for name in files:
            candidate = os.path.join(current, name)
            if sc_console._is_symlink_or_reparse(candidate):
                continue
            if fnmatch.fnmatch(name, pattern) and _is_within_directory(root, candidate):
                return candidate
    return None
SAFE_REPO_RE = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\Z")
_MAX_API_RESPONSE_BYTES = 10 * 1024 * 1024
def _validate_repository(repository):
    repo = str(repository or "").strip()
    if not SAFE_REPO_RE.match(repo) or ".." in repo:
        raise ValueError("invalid repository name: %r" % repository)
    return repo
def get_latest_release(repository, timeout=30, quiet=False):
    try:
        repo = _validate_repository(repository)
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/latest" % repo)
        request.add_header("User-Agent", "strata-coder")
        with _urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read(_MAX_API_RESPONSE_BYTES + 1)
            if len(raw_bytes) > _MAX_API_RESPONSE_BYTES:
                raise RuntimeError("GitHub release response exceeds size limit")
            raw = raw_bytes.decode("utf-8", errors="replace")
            return json.loads(raw)
    except Exception as exc:
        if not quiet:
            sc_console.write_warn("could not contact GitHub for %s (%s)" % (repository, exc))
        return None
def version_tuple(value):
    return tuple(int(part) for part in re.findall(r"\d+", str(value or "")))

def same_release_version(a, b):
    """True when two version strings name the same release. GitHub tags sometimes
    carry a 'v' prefix while a recorded version may not, so every update check
    compares the numeric parts instead of the raw strings - an exact-string check
    reports 'update available' forever when only the prefix differs."""
    ta = version_tuple(a)
    return bool(ta) and ta == version_tuple(b)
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
            tag = (release or {}).get("tag_name") if isinstance(release, dict) else None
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

        rc, _pull_out = run_native("git", ["-C", sc_paths.SC_DIR, "pull", "--ff-only"], timeout=900)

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

    try:
        entries = sorted(n for n in os.listdir(source) if n.endswith(".py"))
    except OSError:
        entries = []

    for name in entries:
        src_py = os.path.join(source, name)
        dst_py = os.path.join(sc_paths.SC_DIR, name)
        if sc_console._is_symlink_or_reparse(src_py) or sc_console._is_symlink_or_reparse(dst_py):
            sc_console.write_warn("refusing to replace symlinked file %s during self update" % name)
            continue
        try:
            shutil.copy2(src_py, dst_py)
            changed = True
        except OSError as exc:
            sc_console.write_warn("could not replace %s (%s); the self update is "
                                  "incomplete" % (name, exc))

    shutil.rmtree(stage, ignore_errors=True)
    _safe_remove(zip_path)

    return changed
def get_release_by_tag(repository, tag):
    try:
        repo = _validate_repository(repository)
        request = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/tags/%s" % (repo, urllib.parse.quote(str(tag or ""), safe="")))
        request.add_header("User-Agent", "strata-coder")
        with _urlopen(request, timeout=30) as response:
            raw_bytes = response.read(_MAX_API_RESPONSE_BYTES + 1)
            if len(raw_bytes) > _MAX_API_RESPONSE_BYTES:
                raise RuntimeError("GitHub release response exceeds size limit")
            raw = raw_bytes.decode("utf-8", errors="replace")
            return json.loads(raw)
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

    if not isinstance(release, dict):
        sc_console.write_warn("could not install %s; %s" % (repo, fail_hint))
        return None

    assets = release.get("assets")
    if not isinstance(assets, list):
        assets = []
    asset = next((a for a in assets if isinstance(a, dict) and fnmatch.fnmatch(str(a.get("name") or ""), asset_filter)), None)

    if not asset:
        sc_console.write_warn("%s release %s has no matching x86_64 archive; %s"
                   % (repo, release.get("tag_name", "?"), fail_hint))
        return None

    asset_name = os.path.basename(str(asset.get("name") or ""))
    download_url = str(asset.get("browser_download_url") or "")
    if not asset_name or asset_name in (".", "..") or not download_url:
        sc_console.write_warn("invalid release asset metadata for %s; %s" % (repo, fail_hint))
        return None

    zip_path = os.path.join(sc_paths.DOWNLOAD_DIR, asset_name)
    stage = os.path.join(sc_paths.APP_DIR, sanitize_version_tag(stage_name) + "-unpack")

    os.makedirs(sc_paths.DOWNLOAD_DIR, exist_ok=True)

    try:
        staged_exe = get_downloaded_file(download_url, zip_path, stage, exe_name,
                                         asset_digest_sha256(asset))
    except Exception as exc:
        sc_console.write_warn("could not prepare %s (%s); %s" % (repo, exc, fail_hint))
        return None

    try:
        dest_dir = os.path.dirname(dest_exe)
        if dest_dir:
            os.makedirs(dest_dir, exist_ok=True)
            if sc_console._is_symlink_or_reparse(dest_dir):
                raise OSError("refusing to install into symlinked directory: %s" % dest_dir)
        if sc_console._is_symlink_or_reparse(dest_exe):
            raise OSError("refusing to overwrite symlink or reparse point: %s" % dest_exe)
        try:
            os.replace(staged_exe, dest_exe)
        except OSError:
            shutil.move(staged_exe, dest_exe)
        if not sc_paths.IS_WINDOWS:
            try:
                os.chmod(dest_exe, 0o755)
            except OSError:
                pass
    except OSError as exc:
        shutil.rmtree(stage, ignore_errors=True)
        _safe_remove(zip_path)
        sc_console.write_warn("could not install %s to %s (%s); %s" % (repo, dest_exe, exc, fail_hint))
        return None

    shutil.rmtree(stage, ignore_errors=True)
    _safe_remove(zip_path)

    return release
def show_log_tail(path, lines=25):
    if path and not sc_console._is_symlink_or_reparse(path) and os.path.isfile(path):
        sc_console._emit(sc_console.DARKGRAY, "    --- last %d lines of %s ---" % (lines, path))
        try:
            with open(path, "rb") as handle:
                try:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    handle.seek(max(0, size - 65536), os.SEEK_SET)
                except OSError:
                    pass
                raw = handle.read(65536).decode("utf-8", errors="replace")
            content = raw.splitlines()
            for line in content[-lines:]:
                sc_console._emit(None, "    | " + sc_console._clean_server_text(line))
        except Exception:
            pass
