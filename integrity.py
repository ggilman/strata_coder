"""integrity.py - model hashes, API key, download pins and bundle hashes for strata-coder.

Stdlib only, no imports from strata-coder.py, so the pieces can be tested on their own.
strata-coder.py loads this file with load_integrity().

The model record written into state.json is the format Wingman reads
(packages/opencode/src/genai/strata.ts in Wingman):

    "model_id":    the id the server lists at GET /v1/models
    "sha256":      one digest for the whole model: the file's SHA-256 for a model in one file,
                   else the SHA-256 of one line per shard, "<shard sha256>  <file name>\\n",
                   in file-name order
    "shards":      [{"path": absolute, "size": bytes, "sha256": hex, "mtime": seconds}]
    "verified_at": UTC time of the last full hash, ISO 8601
"""

import hashlib
import json
import os
import re
import secrets
import subprocess
import time

IS_WINDOWS = os.name == "nt"

CHUNK = 8 * 1024 * 1024

# The config flags of a Strata model config (strata-<tag>.json "args") that name the model's GGUF files.
MODEL_FILE_FLAGS = ("--native", "--ple-gguf", "--native-dense-gguf", "--embd-gguf")

SPLIT_RE = re.compile(r"^(?P<stem>.+)-(?P<part>\d{5})-of-(?P<count>\d{5})\.gguf$", re.IGNORECASE)

HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ----------------------------------------------------------------------------------------------------
# Hashing
# ----------------------------------------------------------------------------------------------------

def file_sha256(path, progress=None):
    """The SHA-256 of a file, hex. progress(done_bytes, total_bytes) is called every chunk when given."""
    digest = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0

    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)

    return digest.hexdigest()


def shards_digest(shards):
    """One digest for a model: shards is [(file name, sha256)]. One file: its own SHA-256. Several: the SHA-256
    of "<sha256>  <file name>\\n" per shard (two spaces, the name without its folder), in file-name order."""
    items = [(os.path.basename(name), sha.lower()) for name, sha in shards]

    if len(items) == 1:
        return items[0][1]

    lines = "".join("%s  %s\n" % (sha, name) for name, sha in sorted(items, key=lambda item: item[0]))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def tree_digest(folder):
    """A digest for a folder's files that does not depend on how an archive packed them: the SHA-256 of
    "<sha256>  <relative path>\\n" per file, '/' separators, in path order."""
    entries = []

    for current, dirs, files in os.walk(folder):
        dirs.sort()
        for name in files:
            full = os.path.join(current, name)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            entries.append((rel, file_sha256(full)))

    lines = "".join("%s  %s\n" % (sha, rel) for rel, sha in sorted(entries))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------------------------------
# The model's files and their record in state.json (items 1 and 2)
# ----------------------------------------------------------------------------------------------------

def _config_arg(config, flag):
    args = config.get("args") if isinstance(config, dict) else None

    if not isinstance(args, list):
        return None

    for index, value in enumerate(args[:-1]):
        if value == flag:
            following = args[index + 1]
            return following if isinstance(following, str) and following else None

    return None


def model_files(config, root=None):
    """The absolute paths of the GGUF files a Strata model config serves from, with every shard of a split
    model (name-00001-of-0000N.gguf ...), in file-name order. Missing shards are still listed, so a check
    reports them."""
    if not isinstance(config, dict):
        return []

    cwd = config.get("cwd") or root or ""
    found = []

    for flag in MODEL_FILE_FLAGS:
        raw = _config_arg(config, flag)

        if not raw or not raw.lower().endswith(".gguf"):
            continue

        path = os.path.expanduser(raw)

        if not os.path.isabs(path):
            path = os.path.join(cwd, path) if cwd else path

        path = os.path.abspath(path)
        found.append(path)

        match = SPLIT_RE.match(os.path.basename(path))

        if match:
            count = int(match.group("count"))
            folder = os.path.dirname(path)

            for part in range(1, count + 1):
                found.append(os.path.join(folder, "%s-%05d-of-%05d.gguf" % (match.group("stem"), part, count)))

    unique = []
    seen = set()

    for path in found:
        key = os.path.normcase(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)

    return sorted(unique, key=lambda p: os.path.basename(p).lower())


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def recorded_shards(state):
    """The shards state.json records, keyed by normalized path."""
    shards = (state or {}).get("shards") if isinstance(state, dict) else None
    out = {}

    if not isinstance(shards, list):
        return out

    for entry in shards:
        if (isinstance(entry, dict) and isinstance(entry.get("path"), str)
                and isinstance(entry.get("sha256"), str) and HEX64.match(entry["sha256"].lower())):
            out[os.path.normcase(os.path.abspath(entry["path"]))] = entry

    return out


def has_baseline(state, paths):
    """True when state.json records a hash for exactly these files."""
    recorded = recorded_shards(state)
    return bool(paths) and set(recorded) == {os.path.normcase(os.path.abspath(p)) for p in paths}


class ModelCheck(object):
    def __init__(self):
        self.shards = []          # [{"path", "size", "sha256", "mtime"}]
        self.missing = []         # paths that are gone
        self.mismatched = []      # (path, recorded sha256, sha256 now)
        self.hashed = []          # paths hashed this time (the rest matched by size and modified time)

    @property
    def ok(self):
        return not self.missing and not self.mismatched


def check_model(paths, state=None, force=False, progress=None):
    """Hash the model's files against the record in state.json. A file whose size and modified time match the
    record keeps its recorded hash; any other file (or every file, with force) is hashed again. A file whose
    hash differs from the record is a mismatch. With no record for a file, its hash becomes the record."""
    recorded = recorded_shards(state)
    result = ModelCheck()

    for path in paths:
        key = os.path.normcase(os.path.abspath(path))

        if not os.path.isfile(path):
            result.missing.append(path)
            continue

        stat = os.stat(path)
        before = recorded.get(key)
        same_file = (before is not None and before.get("size") == stat.st_size
                     and _same_mtime(before.get("mtime"), stat.st_mtime))

        if same_file and not force:
            sha = before["sha256"].lower()
        else:
            sha = file_sha256(path, (lambda done, total, p=path: progress(p, done, total)) if progress else None)
            result.hashed.append(path)

            if before is not None and before["sha256"].lower() != sha:
                result.mismatched.append((path, before["sha256"].lower(), sha))

        result.shards.append({"path": os.path.abspath(path), "size": stat.st_size, "sha256": sha,
                              "mtime": stat.st_mtime})

    return result


def _same_mtime(recorded, now):
    try:
        return abs(float(recorded) - float(now)) < 0.001
    except (TypeError, ValueError):
        return False


def model_record(model_id, shards, verified_at=None):
    """The state.json keys for a model whose files were all hashed (check_model(...).shards)."""
    shards = sorted(shards, key=lambda s: os.path.basename(s["path"]).lower())
    return {
        "model_id": model_id,
        "sha256": shards_digest([(s["path"], s["sha256"]) for s in shards]),
        "shards": [{"path": s["path"], "size": s["size"], "sha256": s["sha256"], "mtime": s.get("mtime")}
                   for s in shards],
        "verified_at": verified_at or utc_now(),
    }


# ----------------------------------------------------------------------------------------------------
# Files only this user can read (the API key)
# ----------------------------------------------------------------------------------------------------

def restrict_to_owner(path):
    """Owner-only access: chmod 600, or on Windows an ACL with no inherited entries and full control for the
    current user only. Returns (ok, detail)."""
    if not IS_WINDOWS:
        try:
            os.chmod(path, 0o600)
            return True, ""
        except OSError as exc:
            return False, str(exc)

    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    account = ("%s\\%s" % (domain, user)) if domain and user else user

    if not account:
        return False, "USERNAME is not set"

    try:
        proc = subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", "%s:(F)" % account],
                              capture_output=True, text=True, errors="replace")
    except OSError as exc:
        return False, str(exc)

    if proc.returncode != 0:
        return False, ((proc.stderr or "") + (proc.stdout or "")).strip()

    return True, ""


def write_private_file(path, text):
    """Create path readable by its owner only, then write text into it (the ACL is set while it is empty)."""
    parent = os.path.dirname(path)

    if parent:
        os.makedirs(parent, exist_ok=True)

    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    handle = os.open(path, flags, 0o600)
    os.close(handle)

    ok, detail = restrict_to_owner(path)

    if not ok:
        try:
            os.remove(path)
        except OSError:
            pass
        raise OSError("could not limit %s to its owner (%s)" % (path, detail))

    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read_key_file(path):
    """The key in a key file: its first line, trimmed, or None."""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            line = handle.readline().strip()
        return line or None
    except OSError:
        return None


def new_api_key():
    """A random key: 48 random bytes, URL-safe base64 (64 characters)."""
    return secrets.token_urlsafe(48)


def ensure_api_key(path):
    """The key in path, generated (owner-only) when there is none. Returns (key, created)."""
    key = read_key_file(path)

    if key:
        return key, False

    key = new_api_key()
    write_private_file(path, key + "\n")
    return key, True


# ----------------------------------------------------------------------------------------------------
# Download pins (item 6)
# ----------------------------------------------------------------------------------------------------

def load_pins(path):
    """The lock table (pins.json), {} when the file is missing or unreadable."""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def pinned_versions(pins, tool):
    """The versions the lock table lists for a tool, newest last (by numeric parts)."""
    entries = ((pins.get(tool) or {}).get("versions") or {}) if isinstance(pins.get(tool), dict) else {}
    return sorted(entries, key=version_key)


def version_key(version):
    return [int(part) if part.isdigit() else part for part in re.split(r"[.\-+]", str(version).lstrip("v"))]


def pinned_hash(pins, tool, version, asset):
    """The SHA-256 the lock table pins for a tool's release asset, or None (unknown, or left empty)."""
    versions = ((pins.get(tool) or {}).get("versions") or {}) if isinstance(pins.get(tool), dict) else {}
    entry = versions.get(version) or versions.get(str(version).lstrip("v")) or versions.get("v" + str(version).lstrip("v"))

    if not isinstance(entry, dict):
        return None

    value = entry.get(asset)

    if isinstance(value, str) and HEX64.match(value.strip().lower()):
        return value.strip().lower()

    return None


# ----------------------------------------------------------------------------------------------------
# The request log: metadata only (item 8)
# ----------------------------------------------------------------------------------------------------

# the only fields copied from the server's request history (GET /metrics?requests=all): counts and times,
# never text, so nothing a later server adds to a record can reach the log
REQUEST_FIELDS = ("prompt_tokens", "output_tokens", "duration_s")


def request_key(record):
    return "%s|%s" % (record.get("id"), record.get("time"))


def iso_time(seconds):
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(seconds)))
    except (TypeError, ValueError):
        return None


def new_request_entries(metrics, seen, model, client):
    """Log lines for the finished requests in a /metrics answer not yet in seen (updated in place):
    time, model, client, token counts, duration and status (the server's finish reason)."""
    records = metrics.get("requests") if isinstance(metrics, dict) else None
    out = []

    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue

        key = request_key(record)

        if key in seen:
            continue

        seen.add(key)
        entry = {"time": iso_time(record.get("time")), "id": record.get("id"), "key": key, "model": model,
                 "client": client}

        for field in REQUEST_FIELDS:
            value = record.get(field)
            entry[field] = value if isinstance(value, (int, float)) else None

        finish = record.get("finish")
        entry["status"] = finish if isinstance(finish, str) and len(finish) <= 32 else None
        entry["_t"] = record.get("time") if isinstance(record.get("time"), (int, float)) else 0
        out.append(entry)

    out.sort(key=lambda e: e["_t"])

    for entry in out:
        del entry["_t"]

    return out


def seen_from_log(path, limit=2000):
    """The keys of the last entries in a request log, so a restarted logger does not repeat them."""
    seen = set()

    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()[-limit:]
    except OSError:
        return seen

    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue

        if isinstance(entry, dict) and entry.get("key"):
            seen.add(entry["key"])

    return seen


# ----------------------------------------------------------------------------------------------------
# Wingman's manifest (item 5)
# ----------------------------------------------------------------------------------------------------

def wingman_manifest(model_id, sha256):
    """strata-manifest.json in Wingman's format: { "models": { "<model_id>": "<sha256>" } }."""
    return {"models": {model_id: sha256}}
