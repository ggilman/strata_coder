# Strata server probing and process management for strata-coder

import ctypes
import json
import os
import re
import socket
import subprocess
import time
import urllib
import urllib.error
import urllib.request
import sc_data
import sc_util
from sc_paths import IS_WINDOWS

_MAX_RESPONSE_BYTES = 1024 * 1024
_MAX_CMDLINE_BYTES = 65536
_STILL_ACTIVE = 259


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirects are not permitted", headers, fp)


_LOCAL_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirectHandler(),
)


def _valid_port(server_port):
    if isinstance(server_port, bool):
        return None
    try:
        port = int(server_port)
    except (TypeError, ValueError, OverflowError):
        return None
    if sc_data.PORT_MIN <= port <= sc_data.PORT_MAX:
        return port
    return None


def _valid_pid(pid):
    if isinstance(pid, bool):
        return None
    try:
        val = int(pid)
    except (TypeError, ValueError, OverflowError):
        return None
    if 0 < val <= 0x7FFFFFFF:
        return val
    return None


def _read_json_bounded(response):
    raw = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ValueError("response body exceeds maximum allowed size")
    return json.loads(raw.decode("utf-8", errors="replace"))


def strata_health(server_port):
    port = _valid_port(server_port)
    if port is None:
        return None
    try:
        request = urllib.request.Request("http://127.0.0.1:%d/health" % port)
        with _LOCAL_OPENER.open(request, timeout=5) as response:
            health = _read_json_bounded(response)
        if isinstance(health, dict) and health.get("service") == "strata":
            return health
    except Exception:
        pass
    return None


def strata_models(server_port):
    port = _valid_port(server_port)
    if port is None:
        return []
    try:
        request = urllib.request.Request("http://127.0.0.1:%d/v1/models" % port)
        with _LOCAL_OPENER.open(request, timeout=10) as response:
            body = _read_json_bounded(response)
        if not isinstance(body, dict):
            return []
        data = body.get("data")
        if not isinstance(data, list):
            return []
        return [m for m in data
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
    port = _valid_port(server_port)
    if port is None:
        return False, "invalid server port: %r" % (server_port,), None
    if not model_id or not str(model_id).strip():
        return False, "invalid model id", None

    body = json.dumps({
        "model": str(model_id),
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "temperature": 0,
        "max_tokens": 4,
        "stream": False,
    }).encode("utf-8")

    try:
        request = urllib.request.Request(
            "http://127.0.0.1:%d/v1/chat/completions" % port,
            data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        request.add_header("Authorization", "Bearer local")
        with _LOCAL_OPENER.open(request, timeout=180) as response:
            return True, None, _read_json_bounded(response)
    except Exception as exc:
        return False, str(exc), None


def port_in_use(server_port):
    port = _valid_port(server_port)
    if port is None:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def strata_server_processes():
    processes = []

    if IS_WINDOWS:
        script = (
            "Get-CimInstance Win32_Process -Filter "
            "\"Name = 'python.exe' OR Name = 'pythonw.exe' OR Name = 'python3.exe'\" "
            "| ForEach-Object { "
            "$c = ($_.CommandLine -replace '[\\r\\n]+', ' '); "
            "\"$($_.ProcessId)`t$c\" }"
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=sc_util.no_window_flags(),
            )
            for line in (proc.stdout or "").splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2 and parts[0].strip().isdigit():
                    pid = _valid_pid(parts[0].strip())
                    if pid is not None:
                        processes.append({"pid": pid, "command": parts[1]})
        except Exception:
            pass
    else:
        try:
            entries = os.listdir("/proc")
        except OSError:
            entries = []
        for entry in entries:
            if not entry.isdigit():
                continue
            pid = _valid_pid(entry)
            if pid is None:
                continue
            try:
                with open("/proc/%d/cmdline" % pid, "rb") as handle:
                    raw = handle.read(_MAX_CMDLINE_BYTES)
                command = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
                if command:
                    processes.append({"pid": pid, "command": command})
            except OSError:
                continue

    return [p for p in processes if _looks_like_strata_server(p["command"])]


def _looks_like_strata_server(command):
    if not isinstance(command, str) or not command:
        return False
    return (bool(re.search(r"(?:^|[\s\"'/\\])server\.py(?:$|[\s\"'])", command))
            and bool(re.search(r"--engine(?:=|\s+)[\"']?strata\b", command)))


def _process_command(pid):
    """the current command line of a pid, or None when it is gone (guards against a pid
    that died and was reused between enumeration and the kill attempt)"""
    valid_pid = _valid_pid(pid)
    if valid_pid is None:
        return None

    if IS_WINDOWS:
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_Process -Filter "
                 "\"ProcessId = %d AND (Name = 'python.exe' OR Name = 'pythonw.exe' OR Name = 'python3.exe')\") | "
                 "ForEach-Object { ($_.CommandLine -replace '[\\r\\n]+', ' ') }" % valid_pid],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=sc_util.no_window_flags(),
            )
            return (proc.stdout or "").strip() or None
        except Exception:
            return None

    try:
        with open("/proc/%d/cmdline" % valid_pid, "rb") as handle:
            raw = handle.read(_MAX_CMDLINE_BYTES)
        return raw.replace(b"\0", b" ").decode("utf-8", "replace").strip() or None
    except OSError:
        return None


def server_port(process):
    if not isinstance(process, dict):
        return sc_data.DEFAULT_PORT
    command = process.get("command")
    if not isinstance(command, str):
        return sc_data.DEFAULT_PORT
    match = re.search(r"--port(?:=|\s+)[\"']?(\d+)", command)
    if match:
        port = _valid_port(match.group(1))
        if port is not None:
            return port
    return sc_data.DEFAULT_PORT


def _process_exists_win(pid):
    if not IS_WINDOWS:
        return False
    valid_pid = _valid_pid(pid)
    if valid_pid is None:
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    try:
        handle = ctypes.windll.kernel32.OpenProcess(
            ctypes.c_uint32(PROCESS_QUERY_LIMITED_INFORMATION), False, ctypes.c_uint32(valid_pid))
        if handle:
            try:
                exit_code = ctypes.c_uint32()
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == _STILL_ACTIVE
                return True
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass
    return False


def wait_strata_ready(process, server_port, check_alive=None):
    port = _valid_port(server_port)
    if port is None:
        return False
    deadline = time.time() + sc_data.LOAD_MINUTES * 60

    while time.time() < deadline:
        if strata_ready(port):
            return True

        if process:
            if hasattr(process, "poll"):
                if process.poll() is not None:
                    return False
            elif isinstance(process, dict) and process.get("pid") is not None:
                if _process_command(process.get("pid")) is None:
                    return False
        elif check_alive is not None:
            if not check_alive():
                return False
        elif not strata_server_processes() and not port_in_use(port):
            return False

        time.sleep(3)

    return False
