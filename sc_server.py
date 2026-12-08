# Strata server probing and process management for strata-coder

import ctypes
import json
import os
import re
import socket
import subprocess
import time
import urllib
import sc_console
import sc_data
import sc_paths
import sc_util
from sc_paths import IS_WINDOWS

def api_key_file(saved=None):
    """Where the server's API key lives: the file setup.json's api_key_file names, else <app dir>/api-key."""
    saved = sc_util.read_json(sc_paths.SETUP_PATH) if saved is None else saved
    path = (saved or {}).get("api_key_file") if isinstance(saved, dict) else None
    return path if isinstance(path, str) and path.strip() else sc_paths.API_KEY_PATH


def client_api_key():
    """The key scode's own requests send: $STRATA_API_KEY, else the key file, else None (no key)."""
    from_env = (os.environ.get("STRATA_API_KEY") or "").strip()

    if from_env and from_env.lower() != "none":
        return from_env

    return sc_util.load_integrity().read_key_file(api_key_file())


def add_api_key(request):
    key = client_api_key()
    request.add_header("Authorization", "Bearer " + (key or "local"))
    return request


def api_key_required(saved):
    return bool((saved or {}).get("requireApiKey")) if isinstance(saved, dict) else False


def prepare_api_key(saved, must=False, why=""):
    """The key the server will require, generated owner-only on first use, or None when the key is off.
    setup.json records the key file's path (api_key_file), never the key."""
    if not (must or api_key_required(saved)):
        return None

    path = api_key_file(saved)

    try:
        key, created = sc_util.load_integrity().ensure_api_key(path)
    except OSError as exc:
        sc_console.fail("could not create the API key file %s (%s)." % (path, exc))

    if created:
        sc_console.write_ok("API key created: %s (readable by this user only)" % path)

    if why:
        sc_console.write_info("the server requires the API key: %s" % why)

    if (sc_util.read_json(sc_paths.SETUP_PATH) or {}).get("api_key_file") != path:
        sc_util.update_setup({"api_key_file": path})

    return key


def strata_health(server_port):
    try:
        request = urllib.request.Request("http://127.0.0.1:%d/health" % server_port)
        with urllib.request.urlopen(request, timeout=5) as response:
            health = json.load(response)
        if isinstance(health, dict) and health.get("service") == "strata":
            return health
    except Exception:
        pass
    return None
def strata_models(server_port):
    try:
        request = add_api_key(urllib.request.Request("http://127.0.0.1:%d/v1/models" % server_port))
        with urllib.request.urlopen(request, timeout=10) as response:
            body = json.load(response)
        if not isinstance(body, dict):
            return []
        return [m for m in (body.get("data") or [])
                if isinstance(m, dict) and m.get("id") and str(m["id"]).strip()]
    except Exception:
        return []
def strata_ready(server_port):
    health = strata_health(server_port)
    if not health:
        return False
    if health.get("loaded"):
        return True
    return len(strata_models(server_port)) > 0
def strata_chat_completion(server_port, model_id):
    body = json.dumps({
        "model": model_id,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "temperature": 0,
        "max_tokens": 4,
        "stream": False,
    }).encode("utf-8")

    try:
        request = urllib.request.Request(
            "http://127.0.0.1:%d/v1/chat/completions" % server_port,
            data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        add_api_key(request)
        with urllib.request.urlopen(request, timeout=180) as response:
            return True, None, json.load(response)
    except Exception as exc:
        return False, str(exc), None
def port_in_use(server_port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1)
    try:
        return sock.connect_ex(("127.0.0.1", server_port)) == 0
    finally:
        sock.close()
def strata_server_processes():
    processes = []

    if IS_WINDOWS:
        script = (
            "Get-CimInstance Win32_Process -Filter \"Name = 'python.exe' OR Name = 'pythonw.exe'\" "
            "| ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, errors="replace",
            )
            for line in (proc.stdout or "").splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2 and parts[0].strip().isdigit():
                    processes.append({"pid": int(parts[0]), "command": parts[1]})
        except Exception:
            pass
    else:
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open("/proc/%s/cmdline" % entry, "rb") as handle:
                    command = handle.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
                if command:
                    processes.append({"pid": int(entry), "command": command})
            except OSError:
                continue

    return [p for p in processes if _looks_like_strata_server(p["command"])]
def _looks_like_strata_server(command):
    return (bool(command)
            and bool(re.search(r"server\.py", command))
            and bool(re.search(r"--engine\s+\"?strata", command)))
def _process_command(pid):
    """the current command line of a pid, or None when it is gone (guards against a pid
    that died and was reused between enumeration and the kill attempt)"""
    if IS_WINDOWS:
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_Process -Filter \"ProcessId = %d\") | "
                 "ForEach-Object { $_.CommandLine }" % pid],
                capture_output=True, text=True, errors="replace",
            )
            return (proc.stdout or "").strip() or None
        except Exception:
            return None

    try:
        with open("/proc/%d/cmdline" % pid, "rb") as handle:
            return handle.read().replace(b"\0", b" ").decode("utf-8", "replace").strip() or None
    except OSError:
        return None
def server_port(process):
    match = re.search(r"--port\s+\"?(\d+)", process["command"])
    return int(match.group(1)) if match else sc_data.DEFAULT_PORT
def _process_exists_win(pid):
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(
        ctypes.c_uint32(PROCESS_QUERY_LIMITED_INFORMATION), False, ctypes.c_uint32(pid))
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    return False
def wait_strata_ready(process, server_port, check_alive=None):
    deadline = time.time() + sc_data.LOAD_MINUTES * 60

    while time.time() < deadline:
        if strata_ready(server_port):
            return True

        if process:
            if process.poll() is not None:
                return False
        elif check_alive is not None:
            if not check_alive():
                return False
        elif not strata_server_processes():
            return False

        time.sleep(3)

    return False
