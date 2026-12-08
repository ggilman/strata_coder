# compliance helpers: model hashes in state.json, the metadata-only request log, prompt-retention warnings

import json
import os
import time
import urllib.request

import sc_cli
import sc_console
import sc_paths
import sc_server
import sc_util


# ----------------------------------------------------------------------------------------------------
# Model hashes in state.json (Wingman reads model_id, sha256 and shards)
# ----------------------------------------------------------------------------------------------------

def _hash_progress():
    shown = {}

    def progress(path, done, total):
        step = int(done * 10 / total) if total else 10
        if shown.get(path) != step:
            shown[path] = step
            if step in (0, 5, 10):
                sc_console.write_info("hashing %s: %d%%" % (os.path.basename(path), step * 10))

    return progress


def record_model_hashes(strata_root, tag, model_id=None):
    """Hash every file of the configured model and record it in state.json, after Strata's setup has verified
    the files. Returns the record, or None when the config names no GGUF files."""
    integrity = sc_util.load_integrity()
    config = sc_util.read_json(os.path.join(strata_root, "strata-%s.json" % tag)) or {}
    paths = integrity.model_files(config, strata_root)

    if not paths:
        sc_console.write_warn("the model config names no GGUF files; no model hash was recorded")
        return None

    total_gb = sum(os.path.getsize(p) for p in paths if os.path.isfile(p)) / (1024 ** 3)
    sc_console.write_info("recording the model's SHA-256 (%d file(s), %.1f GB; this can take a few minutes)"
               % (len(paths), total_gb))

    check = integrity.check_model(paths, None, force=True, progress=_hash_progress())

    if check.missing:
        sc_console.fail("model file(s) missing after setup: %s" % ", ".join(check.missing),
             "Run the script again so Strata's setup downloads and verifies them.")

    record = integrity.model_record(model_id or config.get("model_name") or tag, check.shards)
    save_model_record(record)
    sc_console.write_ok("model SHA-256 recorded: %s" % record["sha256"])
    return record


def verify_model_at_start(strata_root, tag, force=False):
    """Before the server starts: compare each model file's size and modified time with state.json and hash
    again any that changed (every one with -Verify). Stops on a mismatch or a missing file. A model with no
    record yet (installed before hashes were recorded) is hashed now and becomes the record."""
    integrity = sc_util.load_integrity()
    config = sc_util.read_json(os.path.join(strata_root, "strata-%s.json" % tag)) or {}
    paths = integrity.model_files(config, strata_root)

    if not paths:
        sc_console.write_warn("the model config names no GGUF files; the model hash cannot be checked")
        return

    state = sc_util.read_json(sc_paths.STATE_PATH) or {}

    if not integrity.has_baseline(state, paths):
        sc_console.write_info("no model hash is recorded for these files yet")
        record_model_hashes(strata_root, tag, state.get("model_id"))
        return

    if force:
        sc_console.write_info("-Verify: hashing every model file again")

    check = integrity.check_model(paths, state, force=force, progress=_hash_progress())

    if check.missing:
        sc_console.fail("model file(s) missing: %s" % ", ".join(check.missing),
             "Run the script again without the server running so Strata's setup restores them.")

    if check.mismatched:
        for path, recorded, now in check.mismatched:
            sc_console._emit(sc_console.RED,"         %s: recorded %s, now %s" % (path, recorded, now))
        sc_console.fail("the model files changed since they were verified; the server was not started.",
             "Delete the changed file(s) and run the script again: Strata's setup downloads them "
             "again and checks each one against its pinned SHA-256.")

    record = integrity.model_record(state.get("model_id") or config.get("model_name") or tag, check.shards,
                                    integrity.utc_now() if (force or check.hashed) else state.get("verified_at"))
    save_model_record(record)

    if check.hashed:
        sc_console.write_ok("model hash checked: %d file(s) hashed again, all match" % len(check.hashed))
    else:
        sc_console.write_ok("model hash checked (sizes and times unchanged): %s" % record["sha256"][:16])


REQUEST_LOG_POLL_SECONDS = 15


def request_log_on(saved=None):
    saved = sc_util.read_json(sc_paths.SETUP_PATH) if saved is None else saved
    return not (isinstance(saved, dict) and saved.get("requestLog") is False)


def start_request_log(port, client):
    """Start the metadata-only request logger beside the server (one per PC; it ends with the server)."""
    if not request_log_on():
        return

    try:
        sc_cli.spawn_detached_gui(sc_paths.SCRIPT_PATH, None, ["-RequestLogWorker", str(port), "-RequestLogClient", client])
        sc_console.write_info("request log (metadata only): %s" % sc_paths.REQUEST_LOG_PATH)
    except OSError as exc:
        sc_console.write_warn("the request log could not be started (%s)" % exc)


def run_request_log_worker(port, client):
    """Poll the server's request history (GET /metrics?requests=all: counts and times, no text) and append
    each finished request to logs/requests.jsonl. Ends when the server stops answering."""
    integrity = sc_util.load_integrity()
    os.makedirs(sc_paths.LOG_DIR, exist_ok=True)

    try:
        lock = sc_console.lock_file(os.path.join(sc_paths.LOG_DIR, ".request-log.lock"))
    except OSError:
        return

    seen = integrity.seen_from_log(sc_paths.REQUEST_LOG_PATH)
    misses = 0

    try:
        while misses < 4:
            health = sc_server.strata_health(port)

            if not health:
                misses += 1
                time.sleep(REQUEST_LOG_POLL_SECONDS)
                continue

            misses = 0

            try:
                request = sc_server.add_api_key(urllib.request.Request(
                    "http://127.0.0.1:%d/metrics?requests=all" % port))
                with urllib.request.urlopen(request, timeout=10) as response:
                    metrics = json.load(response)
            except Exception:
                metrics = None

            entries = integrity.new_request_entries(metrics, seen, health.get("model"), client)

            if entries:
                with open(sc_paths.REQUEST_LOG_PATH, "a", encoding="utf-8", newline="\n") as handle:
                    for entry in entries:
                        handle.write(json.dumps(entry) + "\n")

            time.sleep(REQUEST_LOG_POLL_SECONDS)
    finally:
        sc_console.unlock_file(lock)


def warn_prompt_retention(strata_config):
    """Strata keeps prompt text only in its API monitor, in memory, and only when the config turns it on."""
    if isinstance(strata_config, dict) and strata_config.get("api_monitor"):
        sc_console.write_warn("this Strata config turns on the API monitor (\"api_monitor\"), which keeps the last 100 "
                   "prompts and answers in the server's memory; remove it from the config to keep none")


def save_model_record(record):
    state = sc_util.read_json(sc_paths.STATE_PATH)
    state = state if isinstance(state, dict) else {}
    # a split model has no single file: Wingman would hash only model_path's file
    state.pop("model_path", None)
    state.update(record)
    os.makedirs(sc_paths.APP_DIR, exist_ok=True)
    sc_util.write_text_file(sc_paths.STATE_PATH, json.dumps(state, indent=2))
