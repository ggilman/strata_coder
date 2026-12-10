# OpenCode and Strata isolation: docker/podman containers, WSL systemd-nspawn
# sandboxes, relays, teardown, and the offline proxy sinkhole for strata-coder

import base64
import fnmatch
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time
import sys
if sys.platform == "win32":
    import winreg
import sc_console
import sc_util
import sc_server
import sc_system
import sc_paths
import sc_data

def stop_strata_servers(on_port=0):
    processes = sc_server.strata_server_processes()

    if on_port > 0:
        processes = [p for p in processes if sc_server.server_port(p) == on_port]

    found = 0

    for process in processes:
        pid = process["pid"]

        if sc_paths.IS_WINDOWS:
            if not sc_server._process_exists_win(pid):
                continue
            if not sc_server._looks_like_strata_server(sc_server._process_command(pid)):
                continue

            found += 1
            rc, _ = sc_util.run_native("taskkill.exe", ["/T", "/F", "/PID", str(pid)])

            if rc == 0:
                sc_console.write_ok("stopped the Strata server (PID %d)" % pid)
            elif rc != 128:
                sc_console.write_warn("could not stop the Strata server (PID %d); taskkill exit code %d" % (pid, rc))
        else:
            try:
                os.kill(pid, 0)
            except OSError:
                continue
            if not sc_server._looks_like_strata_server(sc_server._process_command(pid)):
                continue

            found += 1

            try:
                os.kill(pid, signal.SIGTERM)
                for _ in range(50):
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        break
                    time.sleep(0.1)
                else:
                    os.kill(pid, signal.SIGKILL)
                sc_console.write_ok("stopped the Strata server (PID %d)" % pid)
            except OSError as exc:
                sc_console.write_warn("could not stop the Strata server (PID %d); %s" % (pid, exc))

    found += stop_strata_containers(on_port)
    found += stop_strata_wsl(on_port)

    return found
def _detected_container_port(tool):
    rc_port, port_lines = sc_util.run_native(
        tool, ["inspect", "-f", "{{range .Args}}{{.}} {{end}}", sc_data.STRATA_SANDBOX_CONTAINER])
    if rc_port == 0 and port_lines:
        joined = " ".join(port_lines)
        m = re.search(r"--port\s+(\d+)", joined) or re.search(r"strata-config\.json\s+(\d+)", joined)
        if m:
            port = sc_server._valid_port(m.group(1))
            if port is not None:
                return port

    rc_rel, rel_lines = sc_util.run_native(
        tool, ["inspect", "-f", "{{range .Args}}{{.}} {{end}}", sc_data.STRATA_SANDBOX_HOST_RELAY])
    if rc_rel == 0 and rel_lines:
        joined = " ".join(rel_lines)
        m = re.search(r"tcp-listen:(\d+)", joined)
        if m:
            port = sc_server._valid_port(m.group(1))
            if port is not None:
                return port

    return None
def _safe_wsl_distro_args():
    distro = (os.environ.get(sc_data.WSL_DISTRO_ENV) or "").strip()
    if not distro:
        return []
    if distro.startswith("-") or any(ord(ch) < 32 or ord(ch) == 127 for ch in distro):
        return None
    return ["-d", distro]
def _wsl_extract_strata_port(text):
    raw = str(text or "")
    for pattern in (
        r"--port\s+(\d+)",
        r"launch-strata\.sh['\"\s]+(\d+)",
        r"strata-(?:wsl-strata-)?relay\.py['\"\s]+(?:\S+\s+)?(\d+)",
        r"\s(\d+)\s*;",
    ):
        m = re.search(pattern, raw)
        if m:
            port = sc_server._valid_port(m.group(1))
            if port is not None:
                return port
    return None
def stop_strata_containers(on_port=0):
    found = 0

    for backend in CONTAINER_BACKENDS.values():
        tool = shutil.which(backend["exe"])

        if not tool:
            continue

        if on_port > 0:
            detected_port = _detected_container_port(tool)
            if detected_port is not None and detected_port != on_port:
                continue

        removed_any = False

        for name in (sc_data.STRATA_SANDBOX_CONTAINER, sc_data.STRATA_SANDBOX_HOST_RELAY):
            rc, ids = sc_util.run_native(tool, ["ps", "-aq", "--filter", "name=^%s$" % name])

            if rc == 0 and ids:
                rc_rm, _ = sc_util.run_native(tool, ["rm", "-f", name])

                if rc_rm == 0:
                    removed_any = True

        if removed_any:
            found += 1
            sc_console.write_ok("stopped the Strata %s container (%s)" % (backend["label"], sc_data.STRATA_SANDBOX_CONTAINER))

    return found
def cleanup_sandbox_containers():
    """Remove the OpenCode sandbox container and relay left behind by a crashed or
    taskkilled session. These have fixed names and only this tool ever starts them,
    and -Stop is an explicit stop-everything command, so sweeping them here gives a
    way out of the "another sandboxed OpenCode is already running" error after a
    crash (the session's window is gone, so the usual advice cannot apply)."""
    found = 0

    for backend in CONTAINER_BACKENDS.values():
        tool = shutil.which(backend["exe"])

        if not tool:
            continue

        for name in (sc_data.SANDBOX_CONTAINER, sc_data.SANDBOX_RELAY):
            rc, ids = sc_util.run_native(tool, ["ps", "-aq", "--filter", "name=^%s$" % name], timeout=60)

            if rc == 0 and ids:
                rc_rm, _ = sc_util.run_native(tool, ["rm", "-f", name], timeout=60)

                if rc_rm == 0:
                    found += 1
                    sc_console.write_ok("stopped the leftover %s sandbox container (%s)"
                                        % (backend["label"], name))

    return found
def cleanup_stale_scratch(min_age_seconds=120):
    """Remove key-bearing scratch files left behind by a hard-killed session. The WSL
    extras files carry the API key and the sandbox config and are deleted only in the
    launcher's finally block; a taskkilled run orphans them on disk until the next
    startup sweep.

    Only files older than min_age_seconds are removed: a file written seconds ago
    may belong to a run that is mid-startup right now (the launcher writes the
    extras, then starts the container); sweeping it would start that container
    without the sinkhole environment. A genuinely orphaned file simply gets swept
    by the run after next."""
    cutoff = time.time() - min_age_seconds

    for name in ("extras.txt", "strata-extras.txt"):
        path = os.path.join(sc_paths.WSL_DIR, name)
        try:
            if (os.path.isfile(path) and not sc_console._is_symlink_or_reparse(path)
                    and os.path.getmtime(path) < cutoff):
                os.remove(path)
        except OSError:
            pass


def stop_strata_wsl(on_port=0):
    if not sc_paths.IS_WINDOWS:
        return 0

    wsl = wsl_exe()

    if not wsl:
        return 0

    distro_args = _safe_wsl_distro_args()
    if distro_args is None:
        return 0
    found = 0

    try:
        was_active = False
        for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
            proc = subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "is-active", unit],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=sc_util.no_window_flags(),
            )
            if (proc.stdout or "").strip() == "active":
                was_active = True

        if was_active and on_port > 0:
            proc_cat = subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_UNIT],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=sc_util.no_window_flags(),
            )
            detected_port = _wsl_extract_strata_port(proc_cat.stdout)
            if detected_port is None:
                proc_rel = subprocess.run(
                    [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_RELAY_UNIT],
                    capture_output=True, text=True, errors="replace", timeout=15,
                    creationflags=sc_util.no_window_flags(),
                )
                detected_port = _wsl_extract_strata_port(proc_rel.stdout)
            if detected_port is not None and detected_port != on_port:
                return 0

        for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
            subprocess.run(
                [wsl] + distro_args + ["-u", "root", "--", "systemctl", "stop", unit],
                capture_output=True, text=True, errors="replace", timeout=15,
                creationflags=sc_util.no_window_flags(),
            )

        subprocess.run(
            [wsl] + distro_args + ["-u", "root", "--", "machinectl", "terminate", sc_data.WSL_STRATA_MACHINE],
            capture_output=True, text=True, errors="replace", timeout=15,
            creationflags=sc_util.no_window_flags(),
        )

        if was_active:
            found += 1
            sc_console.write_ok("stopped the WSL Strata container (%s)" % sc_data.WSL_STRATA_UNIT)
    except Exception:
        pass

    return found
def isolated_strata_ports():
    ports = []

    for backend in CONTAINER_BACKENDS.values():
        tool = shutil.which(backend["exe"])
        if not tool:
            continue

        rc, ids = sc_util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_CONTAINER])
        rc_rel, rel_ids = sc_util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_HOST_RELAY])
        if (rc == 0 and ids) or (rc_rel == 0 and rel_ids):
            p = _detected_container_port(tool)
            if p is not None and p not in ports:
                ports.append(p)

    if sc_paths.IS_WINDOWS:
        wsl = wsl_exe()
        distro_args = _safe_wsl_distro_args()
        if wsl and distro_args is not None:
            try:
                is_active = False
                for unit in (sc_data.WSL_STRATA_UNIT, sc_data.WSL_STRATA_RELAY_UNIT):
                    proc = subprocess.run(
                        [wsl] + distro_args + ["-u", "root", "--", "systemctl", "is-active", unit],
                        capture_output=True, text=True, errors="replace", timeout=15,
                        creationflags=sc_util.no_window_flags(),
                    )
                    if (proc.stdout or "").strip() == "active":
                        is_active = True
                        break
                if is_active:
                    proc_cat = subprocess.run(
                        [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_UNIT],
                        capture_output=True, text=True, errors="replace", timeout=15,
                        creationflags=sc_util.no_window_flags(),
                    )
                    p = _wsl_extract_strata_port(proc_cat.stdout)
                    if p is None:
                        proc_rel = subprocess.run(
                            [wsl] + distro_args + ["-u", "root", "--", "systemctl", "show", "-p", "ExecStart", sc_data.WSL_STRATA_RELAY_UNIT],
                            capture_output=True, text=True, errors="replace", timeout=15,
                            creationflags=sc_util.no_window_flags(),
                        )
                        p = _wsl_extract_strata_port(proc_rel.stdout)
                    if p is not None and p not in ports:
                        ports.append(p)
            except Exception:
                pass

    return ports
OFFLINE_PROXY_URL = "http://127.0.0.1:9"
OFFLINE_NO_PROXY = "127.0.0.1,localhost"
SINKHOLE_PROXY_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
def without_sinkhole_proxy(env):
    # Strata's own setup downloads the engine and the model, so isolation must
    # never reach it, not even through an inherited environment (e.g. scode
    # started from inside an isolated OpenCode session). Only the dead-proxy
    # sinkhole values are dropped; a real corporate proxy stays in place.
    return {key: value for key, value in env.items()
            if not ((key.upper() in SINKHOLE_PROXY_NAMES and value == OFFLINE_PROXY_URL)
                    or (key.upper() == "NO_PROXY" and value == OFFLINE_NO_PROXY))}
def offline_permission_block():
    bash_rules = {"*": "allow"}

    for command in sc_data.OFFLINE_DENY_COMMANDS:
        bash_rules[command] = "deny"
        bash_rules[command + " *"] = "deny"

    return {"webfetch": "deny", "websearch": "deny", "bash": bash_rules}
def set_offline_proxy_sinkhole():
    saved = {}

    for group in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        value = OFFLINE_NO_PROXY if group == "NO_PROXY" else OFFLINE_PROXY_URL

        existing = {}
        for key in list(os.environ):
            if key.upper() == group:
                existing[key] = os.environ[key]
                del os.environ[key]

        saved[group] = existing
        os.environ[group] = value
        os.environ[group.lower()] = value

    return saved
def clear_offline_proxy_sinkhole(saved):
    for group, existing in saved.items():
        for key in list(os.environ):
            if key.upper() == group.upper():
                del os.environ[key]
        for key, value in existing.items():
            os.environ[key] = value
CONTAINER_BACKENDS = {
    "docker": {"exe": "docker", "label": "Docker", "host_gateway": not sc_paths.IS_WINDOWS,
               "noun": "Docker Desktop",
               "hint": "Start Docker Desktop (it is installed by an administrator) and run the script again"},
    "podman": {"exe": "podman", "label": "Podman", "host_gateway": True,
               "noun": "the Podman machine",
               "hint": "start Podman first: on Windows run 'podman machine start'; "
                       "on Linux start the podman service"},
}
def offline_proxy_pairs(no_proxy):
    """the dead-proxy environment every sandboxed OpenCode session inherits, as
    (name, value) pairs. One definition for every backend: adding a proxy variable
    here applies to docker, podman and WSL at once - a variable a container honors
    but the sinkhole forgets to set would be a security regression."""
    return [("HTTP_PROXY", OFFLINE_PROXY_URL), ("HTTPS_PROXY", OFFLINE_PROXY_URL),
            ("ALL_PROXY", OFFLINE_PROXY_URL),
            ("http_proxy", OFFLINE_PROXY_URL), ("https_proxy", OFFLINE_PROXY_URL),
            ("all_proxy", OFFLINE_PROXY_URL),
            ("NO_PROXY", no_proxy), ("no_proxy", no_proxy)]


def container_ready(backend):
    tool = shutil.which(backend["exe"])

    if not tool:
        return None, "the %s command was not found" % backend["exe"]

    try:
        proc = subprocess.run([tool, "info", "--format", "{{.ServerVersion}}"],
                              capture_output=True, text=True, errors="replace", timeout=30)
    except subprocess.TimeoutExpired:
        return None, "the %s service did not answer within 30 seconds" % backend["exe"]
    except Exception as exc:
        return None, str(exc)

    if proc.returncode:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return None, detail[0] if detail else "the %s service is not running" % backend["exe"]

    try:
        os_proc = subprocess.run([tool, "info", "--format", "{{.OSType}}"],
                                 capture_output=True, text=True, errors="replace", timeout=30)
    except Exception:
        os_proc = None

    os_type = ((os_proc.stdout if os_proc else "") or "").strip().lower()

    if os_type and os_type != "linux":
        return None, ("%s is running in Windows container mode, but the sandbox image is "
                      "linux-based; switch %s to Linux containers"
                      % (backend["exe"], backend["label"]))

    return tool, (proc.stdout or "").strip()
def fail_no_container(backend, detail):
    sc_console.fail("the %s isolation is on but %s is not usable: %s"
         % (backend["label"], backend["label"], detail),
         "%s, or turn isolation off with: scode -Setup -Isolation none" % backend["hint"])
SANDBOX_RESERVED_MOUNTS = {
    "bin", "boot", "dev", "etc", "home", "lib", "lib64", "media", "mnt", "opt",
    "proc", "projects", "root", "run", "sbin", "srv", "strata", "strata-engine",
    "strata-engine-bin", "strata-run", "sys", "tmp", "usr", "var", "workspace",
}
def sandbox_mount_path(project_dir):
    name = os.path.basename((project_dir or "").rstrip("\\/"))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-")[:128]

    if not name:
        return "/workspace"

    return "/projects/%s" % name if name.lower() in SANDBOX_RESERVED_MOUNTS else "/%s" % name
def _validate_bind_host_path(host_path, label="folder"):
    if not host_path or not isinstance(host_path, str):
        sc_console.fail("the %s path for sandbox mounting is empty or invalid." % label)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in host_path):
        sc_console.fail("the %s path contains control characters and cannot be mounted: %r" % (label, host_path))
    abs_path = os.path.abspath(host_path)
    if os.path.dirname(abs_path) == abs_path:
        sc_console.fail(
            "refusing to bind-mount the filesystem root into the sandbox: %s" % abs_path,
            "Choose a project or model subfolder rather than the root of a drive.",
        )
    _, tail = os.path.splitdrive(abs_path) if sc_paths.IS_WINDOWS else ("", abs_path)
    if ":" in tail:
        sc_console.fail(
            "the %s path contains ':' and cannot be safely bind-mounted into a container: %s" % (label, abs_path),
            "Rename or move the folder so its path does not contain ':'.",
        )
    return abs_path
def _nspawn_escape_bind_path(posix_path):
    return str(posix_path).replace("\\", "\\\\").replace(":", "\\:")
def host_gateway_arguments(backend):
    """engines without a built-in host.docker.internal inside containers get the host-gateway
    mapping (podman everywhere; docker only on plain Linux engines, Docker Desktop is native)."""
    if backend.get("host_gateway"):
        return ["--add-host", "host.docker.internal:host-gateway"]
    return []
def sandbox_host_bind_args(backend, tool):
    """the --host argument for a host-side Strata server that a sandboxed OpenCode must reach.
    On plain Linux Docker the server binds only to the sandbox bridge's gateway (which is what
    host.docker.internal resolves to inside the container), so the unauthenticated API never
    sits on every LAN interface; every other engine keeps 0.0.0.0."""
    if sc_paths.IS_WINDOWS or backend.get("exe") != "docker":
        return ["--host", "0.0.0.0"]

    rc, lines = sc_util.run_native(tool, ["network", "inspect", "-f",
                                  "{{range .IPAM.Config}}{{.Gateway}}{{end}}", sc_data.SANDBOX_NETWORK])
    gateway = (lines[0] or "").strip() if rc == 0 and lines else ""

    if re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", gateway):
        return ["--host", gateway]

    return ["--host", "0.0.0.0"]
def sandbox_network_is_internal(tool):
    try:
        proc = subprocess.run([tool, "network", "inspect", sc_data.SANDBOX_NETWORK],
                              capture_output=True, text=True, errors="replace", timeout=30)
    except Exception:
        return False

    if proc.returncode:
        return False

    try:
        info = json.loads(proc.stdout or "[]")
    except ValueError:
        return False

    if isinstance(info, dict):
        info = [info]

    return bool(info) and bool(info[0].get("internal"))
# container names this tool owns; a running one of these belongs to a live run and
# must never be removed as a side effect of repairing the sandbox network
_SANDBOX_OWNED_CONTAINERS = frozenset((
    sc_data.SANDBOX_CONTAINER,
    sc_data.SANDBOX_RELAY,
    sc_data.STRATA_SANDBOX_CONTAINER,
    sc_data.STRATA_SANDBOX_HOST_RELAY,
))


def ensure_sandbox_network(tool):
    if sandbox_network_is_internal(tool):
        return

    rc, _lines = sc_util.run_native(tool, ["network", "inspect", sc_data.SANDBOX_NETWORK])

    if rc == 0:
        rc, container_ids = sc_util.run_native(tool, ["ps", "-aq", "--filter", "network=%s" % sc_data.SANDBOX_NETWORK])

        if container_ids:
            # recreating the network means removing every attached container; a
            # RUNNING strata-coder container (a live server or sandboxed session)
            # belongs to someone else's run and must not be torn down silently -
            # name it and refuse, with the recovery command, instead. Stopped
            # owned containers are the crash leftovers this path should clean, so
            # only running ones trigger the guard.
            rc_run, running_ids = sc_util.run_native(
                tool, ["ps", "-q", "--filter", "network=%s" % sc_data.SANDBOX_NETWORK])
            busy = []

            if rc_run == 0 and running_ids:
                rc_names, name_lines = sc_util.run_native(
                    tool, ["inspect", "-f", "{{.Names}}"] + list(running_ids))
                names = [n.strip() for n in (name_lines or []) if n.strip()] if rc_names == 0 else []
                busy = [n for n in names if n in _SANDBOX_OWNED_CONTAINERS]

            if busy:
                sc_console.fail(
                    "the sandbox network %s is not internal, but a running strata-coder "
                    "container (%s) is attached to it; recreating the network would stop it."
                    % (sc_data.SANDBOX_NETWORK, ", ".join(busy)),
                    "Stop it first: scode -Stop, then run this script again.")

            sc_util.run_native(tool, ["rm", "-f"] + list(container_ids))

        sc_util.run_native(tool, ["network", "rm", sc_data.SANDBOX_NETWORK])

    proc = subprocess.run([tool, "network", "create", "--internal", sc_data.SANDBOX_NETWORK],
                          capture_output=True, text=True, errors="replace", timeout=60)

    if proc.returncode and not sandbox_network_is_internal(tool):
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        sc_console.fail("could not create the internal sandbox network (%s)." % (detail[0] if detail else "unknown error"),
             "Run '%s network create --internal %s' manually and try again."
             % (os.path.basename(tool), sc_data.SANDBOX_NETWORK))
def sandbox_image_tag(version):
    return "%s:%s-%s" % (sc_data.SANDBOX_IMAGE, sc_util.sanitize_version_tag(version) or "latest",
                         sc_data.SANDBOX_IMAGE_REVISION)
def sandbox_opencode_version():
    state_json = sc_util.read_json(sc_paths.STATE_PATH)

    if isinstance(state_json, dict) and state_json.get("OpenCodeVersion"):
        return sc_util.sanitize_version_tag(state_json["OpenCodeVersion"])

    release = sc_util.get_latest_release("anomalyco/opencode")

    return sc_util.sanitize_version_tag(release["tag_name"]) if release else ""
def stage_sandbox_binaries(version, avx2):
    build = os.path.join(sc_paths.SANDBOX_DIR, "build")
    os.makedirs(build, exist_ok=True)
    if sc_console._is_symlink_or_reparse(sc_paths.SANDBOX_DIR) or sc_console._is_symlink_or_reparse(build):
        raise RuntimeError("refusing to stage sandbox binaries in symlinked directory: %s" % build)

    version = sc_util.sanitize_version_tag(version)
    stamp_value = "%s %s" % (version, "" if avx2 is None else str(bool(avx2)))
    stamp_path = os.path.join(sc_paths.SANDBOX_DIR, "build-version")
    try:
        with open(stamp_path, encoding="utf-8") as handle:
            stale = handle.read().strip() != stamp_value
    except OSError:
        stale = True

    build_opencode = os.path.join(build, "opencode")
    if sc_console._is_symlink_or_reparse(build_opencode) or (stale and version and os.path.isfile(build_opencode)):
        try:
            os.remove(build_opencode)
        except OSError:
            pass

    if not os.path.isfile(build_opencode):
        if not version:
            raise RuntimeError("could not determine the OpenCode release version")
        asset = "opencode-linux-x64-baseline.tar.gz" if avx2 is False \
            else "opencode-linux-x64.tar.gz"
        url = "https://github.com/anomalyco/opencode/releases/download/%s/%s" % (version, asset)
        expected_sha = None
        tag_release = sc_util.get_release_by_tag("anomalyco/opencode", version) if sc_util.is_safe_version(version) else None
        tag_asset = next((a for a in (tag_release or {}).get("assets", [])
                          if a.get("name") == asset), None)

        if tag_asset:
            url = tag_asset["browser_download_url"]
            expected_sha = sc_util.asset_digest_sha256(tag_asset)

        staged = sc_util.get_downloaded_file(url, os.path.join(sc_paths.DOWNLOAD_DIR, asset),
                                     os.path.join(sc_paths.SANDBOX_DIR, "unpack-opencode"), "opencode",
                                     expected_sha)
        if sc_console._is_symlink_or_reparse(build_opencode):
            raise RuntimeError("refusing to overwrite symlinked sandbox opencode binary")
        shutil.move(staged, build_opencode)
        if not sc_paths.IS_WINDOWS:
            try:
                os.chmod(build_opencode, 0o755)
            except OSError:
                pass
        shutil.rmtree(os.path.join(sc_paths.SANDBOX_DIR, "unpack-opencode"), ignore_errors=True)

    build_rg = os.path.join(build, "rg")
    if sc_console._is_symlink_or_reparse(build_rg):
        try:
            os.remove(build_rg)
        except OSError:
            pass

    if not os.path.isfile(build_rg):
        release = sc_util.get_latest_release("BurntSushi/ripgrep")
        asset = next((a for a in (release or {}).get("assets", [])
                      if fnmatch.fnmatch(os.path.basename(str(a.get("name") or "")),
                                         "ripgrep-*-x86_64-unknown-linux-musl.tar.gz")),
                     None)

        if not asset:
            sc_console.fail("the ripgrep release does not contain a linux-musl build.",
                 "Check network access and run the script again.")

        rg_asset_name = os.path.basename(str(asset.get("name") or ""))
        if not rg_asset_name or rg_asset_name in (".", ".."):
            sc_console.fail("the ripgrep release asset name is invalid.")

        staged = sc_util.get_downloaded_file(asset["browser_download_url"],
                                     os.path.join(sc_paths.DOWNLOAD_DIR, rg_asset_name),
                                     os.path.join(sc_paths.SANDBOX_DIR, "unpack-rg"), "rg",
                                     sc_util.asset_digest_sha256(asset))
        if sc_console._is_symlink_or_reparse(build_rg):
            raise RuntimeError("refusing to overwrite symlinked sandbox rg binary")
        shutil.move(staged, build_rg)
        if not sc_paths.IS_WINDOWS:
            try:
                os.chmod(build_rg, 0o755)
            except OSError:
                pass
        shutil.rmtree(os.path.join(sc_paths.SANDBOX_DIR, "unpack-rg"), ignore_errors=True)

    sc_util.write_text_file(stamp_path, stamp_value + "\n")
    sc_util.write_text_file(os.path.join(build, "Dockerfile"), sc_data.SANDBOX_DOCKERFILE)

    return build
def try_load_cached_image(tool, tag, tar_filename, ref_prefix=None):
    tar_path = os.path.join(sc_paths.SANDBOX_DIR, "images", tar_filename)
    if not os.path.isfile(tar_path):
        return None

    sc_console.write_info("loading pre-built container image from %s" % tar_filename)
    proc = subprocess.run([tool, "load", "-i", tar_path],
                          capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        return None

    rc, _lines = sc_util.run_native(tool, ["image", "inspect", tag])
    if rc == 0:
        return tag

    if ref_prefix:
        rc, tags = sc_util.run_native(tool, ["image", "ls", "--filter", "reference=%s" % ref_prefix,
                                     "--format", "{{.Repository}}:{{.Tag}}"])
        for found in tags:
            if found and "<none>" not in found:
                return found

    return None
def prune_old_sandbox_images(tool, keep_tag):
    rc, tags = sc_util.run_native(tool, ["image", "ls", "--filter", "reference=%s" % sc_data.SANDBOX_IMAGE,
                                 "--format", "{{.Repository}}:{{.Tag}}"])

    for old_tag in tags:
        if old_tag and old_tag != keep_tag:
            sc_util.run_native(tool, ["rmi", old_tag])
def ensure_sandbox_image(backend, tool, avx2):
    version = sandbox_opencode_version()
    tag = sandbox_image_tag(version)

    rc, _lines = sc_util.run_native(tool, ["image", "inspect", tag])

    if rc == 0:
        sc_console.write_skip("sandbox image is already built (%s)" % tag)
        prune_old_sandbox_images(tool, tag)
        return tag

    loaded_tag = try_load_cached_image(tool, tag, "opencode-sandbox.tar", ref_prefix=sc_data.SANDBOX_IMAGE)
    if loaded_tag:
        sc_console.write_ok("loaded pre-built sandbox image (%s)" % loaded_tag)
        prune_old_sandbox_images(tool, loaded_tag)
        return loaded_tag

    if not version:
        rc, tags = sc_util.run_native(tool, ["image", "ls", "--filter", "reference=%s" % sc_data.SANDBOX_IMAGE,
                                     "--format", "{{.Repository}}:{{.Tag}}"])
        for found in tags:
            if found and "<none>" not in found:
                sc_console.write_skip("using existing sandbox image (%s)" % found)
                return found

    sc_console.write_info("staging the linux OpenCode and ripgrep binaries for the sandbox image")

    try:
        build = stage_sandbox_binaries(version, avx2)
    except Exception as exc:
        sc_console.fail("the sandbox image inputs could not be prepared (%s)." % exc,
             "Check network access and run the script again.")

    sc_console.write_info("building the sandbox image %s "
               "(the first build downloads the debian base and the toolchain, so it can take a few minutes)" % tag)
    proc = subprocess.run([tool, "build", "-t", tag, build],
                          capture_output=True, text=True, errors="replace", timeout=3600)

    if proc.returncode:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-4:]
        sc_console.fail("the sandbox image build failed (%s)." % " | ".join(tail),
             "Check that %s is running and try again." % backend.get("noun", backend["label"]))

    prune_old_sandbox_images(tool, tag)

    return tag
def sandbox_models_reachable(backend, tool, tag, url, api_key=None):
    arguments = (
        ["run", "--rm", "--network", sc_data.SANDBOX_NETWORK] + host_gateway_arguments(backend) +
        ["--entrypoint", "wget", tag, "-q", "-O", "-"]
    )
    if api_key:
        arguments.append("--header=Authorization: Bearer %s" % api_key)
    arguments.append(url)
    rc, _lines = sc_util.run_native(tool, arguments)

    return rc == 0
def start_sandbox_relay(backend, tool, port):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        return False

    sc_util.run_native(tool, ["rm", "-f", sc_data.SANDBOX_RELAY])

    rc, _lines = sc_util.run_native(tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
    if rc != 0:
        try_load_cached_image(tool, sc_data.SANDBOX_RELAY_IMAGE, "sandbox-relay.tar")

    rc, lines = sc_util.run_native(tool, [
        "run", "-d", "--rm", "--name", sc_data.SANDBOX_RELAY,
        "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL"] + host_gateway_arguments(backend) +
        [sc_data.SANDBOX_RELAY_IMAGE,
         "tcp-listen:%d,fork,reuseaddr" % sc_data.SANDBOX_RELAY_PORT,
         "tcp-connect:host.docker.internal:%d" % valid_port])

    if rc != 0:
        return False

    rc, _lines = sc_util.run_native(tool, ["network", "connect", sc_data.SANDBOX_NETWORK, sc_data.SANDBOX_RELAY])

    if rc != 0:
        sc_util.run_native(tool, ["rm", "-f", sc_data.SANDBOX_RELAY])
        return False

    return True
def sandbox_config_content(open_code_json, base_url, port):
    config = json.loads(open_code_json)

    try:
        config["provider"]["strata"]["options"]["baseURL"] = "%s:%d/v1" % (base_url, int(port))
    except (KeyError, TypeError, ValueError):
        pass

    return json.dumps(config, indent=2)
def run_opencode_sandbox(isolation, tag, port, open_code_json):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the sandbox: %r" % (port,))
    port = valid_port

    backend = CONTAINER_BACKENDS[isolation]
    tool, detail = container_ready(backend)

    if not tool:
        fail_no_container(backend, detail)

    rc, running = sc_util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.SANDBOX_CONTAINER])

    if running:
        sc_console.fail("another sandboxed OpenCode is already running in container '%s'." % sc_data.SANDBOX_CONTAINER,
             "Close that session's window first; sandboxed OpenCode instances share one container name. "
             "If that window no longer exists (the session crashed), remove the leftover container with: scode -Stop")

    sc_util.run_native(tool, ["rm", "-f", sc_data.SANDBOX_CONTAINER])

    if sc_paths.IS_WINDOWS and sc_paths.PROJECT_DIR.startswith("\\\\"):
        sc_console.fail("the %s sandbox cannot mount the current folder: %s" % (backend["label"], sc_paths.PROJECT_DIR),
             "%s cannot bind-mount network shares; cd to a local drive folder and run again."
             % backend["label"])

    project_host_path = _validate_bind_host_path(sc_paths.PROJECT_DIR, "project folder")

    relay_started = False
    base_url = "http://host.docker.internal"
    probe_port = port
    api_key = sc_server.load_api_key()

    if sandbox_models_reachable(backend, tool, tag,
                                "http://%s:%d/v1/models" % (sc_data.STRATA_SANDBOX_CONTAINER, port),
                                api_key):
        base_url = "http://%s" % sc_data.STRATA_SANDBOX_CONTAINER
        probe_port = port
    elif not sandbox_models_reachable(backend, tool, tag, "http://host.docker.internal:%d/v1/models" % port,
                                      api_key):
        sc_console.write_info("the internal network resolves no outside names (normal); "
                   "routing the model connection through the socat relay")

        if not start_sandbox_relay(backend, tool, port):
            sc_console.fail("the sandbox relay container could not be started.",
                 "Check that %s can pull %s and run the script again, "
                 "or turn isolation off with: scode -Setup -Isolation none"
                 % (backend["exe"], sc_data.SANDBOX_RELAY_IMAGE))

        relay_started = True
        base_url = "http://%s" % sc_data.SANDBOX_RELAY
        probe_port = sc_data.SANDBOX_RELAY_PORT

        if not sandbox_models_reachable(backend, tool, tag,
                                        "http://%s:%d/v1/models" % (sc_data.SANDBOX_RELAY, sc_data.SANDBOX_RELAY_PORT),
                                        api_key):
            sc_util.run_native(tool, ["rm", "-f", sc_data.SANDBOX_RELAY])
            sc_console.fail("the Strata server refused the sandboxed connection through the relay.",
                 "A server started before the sandbox was turned on listens only on 127.0.0.1 and lacks the "
                 "relay host allowance; run: scode -Stop, then run this script again.")

    sandbox_json = sandbox_config_content(open_code_json, base_url, probe_port)

    no_proxy = "127.0.0.1,localhost,host.docker.internal,%s,%s" % (sc_data.SANDBOX_RELAY, sc_data.STRATA_SANDBOX_CONTAINER)

    mount = sandbox_mount_path(project_host_path)
    arguments = [
        tool, "run", "--rm", "-it", "--name", sc_data.SANDBOX_CONTAINER,
        "--network", sc_data.SANDBOX_NETWORK,
        "--hostname", "strata-sandbox",
        "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL",
        "-v", "%s:%s" % (project_host_path, mount),
        "-w", mount,
        "-e", "OPENCODE_CONFIG_DIR=/tmp/strata-opencode-config",
        "-e", "OPENCODE_CONFIG_CONTENT=" + sandbox_json,
    ]

    for name, value in offline_proxy_pairs(no_proxy):
        arguments += ["-e", "%s=%s" % (name, value)]

    arguments += host_gateway_arguments(backend)

    if sc_paths.IS_WINDOWS:
        arguments += ["-v", "%s:/home/sandbox" % sc_data.SANDBOX_HOME_VOLUME]
    else:
        # on Linux the container must run as the host user or the mounted project
        # files are not writable; each uid gets its own home volume for sessions
        uid_gid = "%d:%d" % (os.getuid(), os.getgid())
        home_volume = "%s-%d" % (sc_data.SANDBOX_HOME_VOLUME, os.getuid())
        # a large home directory can take a while to chown; the 600 s run_native
        # default would kill it mid-way and leave mixed ownership
        chown_rc, _chown_lines = sc_util.run_native(
            tool, ["run", "--rm", "--user", "0:0", "-v", "%s:/home/sandbox" % home_volume,
                   "--entrypoint", "chown", tag, "-R", uid_gid, "/home/sandbox"],
            timeout=3600)
        if chown_rc != 0:
            sc_console.write_warn("the sandbox home volume could not be fully prepared (exit %d); "
                                  "file permissions inside the sandbox may be wrong" % chown_rc)
        arguments += ["--user", uid_gid, "-v", "%s:/home/sandbox" % home_volume]

    arguments += [tag, "--standalone"]

    sc_console.write_info("project folder mounted at %s (read-write)" % mount)

    try:
        subprocess.run(arguments)
    finally:
        sc_console.reset_terminal_mouse()

        if relay_started:
            sc_util.run_native(tool, ["rm", "-f", sc_data.SANDBOX_RELAY])
WSL_HOST_PACKAGES = ("systemd-container", "debootstrap", "python3")
def wsl_exe():
    return shutil.which("wsl") or shutil.which("wsl.exe")
def wsl_wslpath(win_path):
    drive, rest = os.path.splitdrive(os.path.abspath(win_path))
    if not drive:
        return rest.replace("\\", "/")
    return "/mnt/%s%s" % (drive[0].lower(), rest.replace("\\", "/"))
def wsl_sh_escape(value):
    text = str(value).replace("\0", "")
    return text.replace("'", "'\"'\"'")
def wsl_wslpath_quoted(win_path):
    return wsl_sh_escape(wsl_wslpath(win_path))
def wsl_admin_lines(wsl, args_list):
    """wsl.exe management output (-l, --status) is UTF-16LE unless WSL_UTF8=1 is set; command output inside a distro is UTF-8."""
    try:
        proc = subprocess.run([wsl] + list(args_list), capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        # a wedged wsl.exe must not freeze the run; callers treat rc != 0 as "not usable"
        return 124, []
    raw = proc.stdout or b""

    if raw.startswith(b"\xff\xfe") or b"\x00" in raw:
        text = raw.decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")

    lines = [line.replace("\ufeff", "").strip() for line in text.splitlines()]
    return proc.returncode, [line for line in lines if line]
# wsl.exe can hang (a known failure mode of the platform); every call below is bounded.
# wsl_run_script carries long installs (apt, debootstrap), so it gets a generous cap.
WSL_SCRIPT_TIMEOUT = 1800
def wsl_run_script(wsl, distro, script, tag, as_root=True, timeout=WSL_SCRIPT_TIMEOUT):
    safe_tag = re.sub(r"[^A-Za-z0-9._-]", "_", str(tag or "script")).strip("._-") or "script"
    path = os.path.join(sc_paths.WSL_DIR, "%s.sh" % safe_tag)
    sc_util.write_text_file(path, script)
    command = [wsl, "-d", distro] + (["-u", "root"] if as_root else []) + \
              ["--", "bash", "-c", "tr -d '\\r' < '%s' | bash -s" % wsl_wslpath_quoted(path)]
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            command, 124, "",
            "the WSL script '%s' did not finish within %d seconds" % (tag, timeout))
def wsl_tail(proc):
    return " | ".join((((proc.stderr or "") + (proc.stdout or "")).strip().splitlines() or [""])[-3:])
def wsl_ready():
    """Locate a usable WSL 2 distro: the default one (or STRATA_WSL_DISTRO), running WSL 2 with
    systemd as init. Returns a (handle, detail) pair like container_ready."""
    wsl = wsl_exe()

    if not wsl:
        return None, "the wsl command was not found (install WSL on Windows with: wsl --install)"

    rc, lines = wsl_admin_lines(wsl, ["-l", "-v"])

    if rc or len(lines) < 2:
        return None, "no WSL distribution is installed (install one with: wsl --install -d Ubuntu)"

    distros = {}
    default_name = ""

    for line in lines[1:]:
        parts = line.split()

        if len(parts) < 3:
            continue

        name_parts = parts[:-2]

        if name_parts and name_parts[0] == "*":
            name_parts = name_parts[1:]
            default_name = " ".join(name_parts)

        if name_parts:
            distros[" ".join(name_parts)] = parts[-1]

    names = sorted(distros)

    if not names:
        return None, "no usable WSL distribution was found in: wsl -l -v"

    pick = (os.environ.get(sc_data.WSL_DISTRO_ENV) or "").strip()

    if pick and pick not in distros:
        return None, ("the distro named by %s (%s) is not installed; installed: %s"
                      % (sc_data.WSL_DISTRO_ENV, pick, ", ".join(names)))

    distro = pick or default_name

    if not distro:
        return None, "could not tell which WSL distribution is the default (set %s to pick one)" % sc_data.WSL_DISTRO_ENV

    if distros.get(distro) != "2":
        return None, ("%s runs WSL 1; the sandbox needs WSL 2 (convert with: wsl --set-version \"%s\" 2)"
                      % (distro, distro))

    try:
        proc = subprocess.run([wsl, "-d", distro, "--", "ps", "-p", "1", "-o", "comm="],
                              capture_output=True, text=True, errors="replace", timeout=30)
    except subprocess.TimeoutExpired:
        return None, ("the WSL distro '%s' did not answer within 30 seconds; "
                      "try: wsl --shutdown, then run the script again" % distro)

    if (proc.stdout or "").strip() != "systemd":
        return None, ("%s does not run systemd as init; the sandbox needs it (add systemd=true to "
                      "/etc/wsl.conf inside %s, then run: wsl --shutdown)" % (distro, distro))

    return {"wsl": wsl, "distro": distro}, "%s (WSL %s)" % (distro, distros.get(distro))
def fail_no_wsl(detail):
    sc_console.fail("the WSL isolation is on but WSL is not usable: %s" % detail,
         "Fix that first (see above), or turn isolation off with: scode -Setup -Isolation none")
def wsl_is_mirrored(wsl, distro):
    proc = wsl_run_script(wsl, distro, "ip addr show lo | grep -q 10.255.255.254", "mirror", as_root=False)
    return proc.returncode == 0
def ensure_wsl_packages(wsl, distro):
    script = ("missing=''; for p in %s; do dpkg -s \"$p\" >/dev/null 2>&1 || missing=\"$missing $p\"; done; "
              "if [ -n \"$missing\" ]; then export DEBIAN_FRONTEND=noninteractive; "
              "apt-get update -qq || true; apt-get install -y -qq $missing || true; fi; "
              "for p in $missing; do dpkg -s \"$p\" >/dev/null 2>&1 || { echo \"still missing: $p\"; exit 1; }; done"
              % " ".join(WSL_HOST_PACKAGES))
    proc = wsl_run_script(wsl, distro, script, "packages")

    if proc.returncode:
        sc_console.fail("the WSL sandbox tools (systemd-container, debootstrap, python3) are not installed "
             "in %s and could not be installed (%s)." % (distro, wsl_tail(proc) or "unknown error"),
             "Install them by hand inside %s with: sudo apt install systemd-container debootstrap python3 "
             "and run the script again." % distro)
def wsl_rootfs_stamp(wsl, distro):
    proc = wsl_run_script(wsl, distro, "cat '%s/.strata-stamp' 2>/dev/null || true" % sc_data.WSL_ROOTFS, "stamp")
    return (proc.stdout or "").strip()
def ensure_wsl_rootfs(wsl, distro, avx2):
    version = sandbox_opencode_version()
    stamp = "%s-%s" % (version, sc_data.SANDBOX_IMAGE_REVISION)

    if wsl_rootfs_stamp(wsl, distro) == stamp:
        sc_console.write_skip("WSL sandbox rootfs is already built (opencode %s)" % version)
        return

    sc_console.write_info("staging the linux OpenCode and ripgrep binaries for the WSL sandbox")

    try:
        build = stage_sandbox_binaries(version, avx2)
    except Exception as exc:
        sc_console.fail("the WSL sandbox inputs could not be prepared (%s)." % exc,
             "Check network access and run the script again.")

    stage = wsl_wslpath_quoted(build)
    packages = " ".join(["ca-certificates", "wget", "socat"] + sc_data.SANDBOX_APT_PACKAGES)

    script = (
        "set -e\n"
        "if [ \"$(cat '%(rootfs)s/.strata-stamp' 2>/dev/null || true)\" != \"%(stamp)s\" ]; then\n"
        "  rm -rf '%(rootfs)s'\n"
        "fi\n"
        "if [ ! -x '%(rootfs)s/bin/sh' ]; then\n"
        "  debootstrap --variant=minbase --include=socat,ca-certificates %(suite)s '%(rootfs)s' %(mirror)s\n"
        "fi\n"
        "export DEBIAN_FRONTEND=noninteractive\n"
        "chroot '%(rootfs)s' apt-get update -qq\n"
        "chroot '%(rootfs)s' apt-get install -y -qq --no-install-recommends %(packages)s\n"
        "id=$(chroot '%(rootfs)s' id -u %(user)s 2>/dev/null || echo '')\n"
        "if [ -z \"$id\" ]; then chroot '%(rootfs)s' useradd -m %(user)s; fi\n"
        "cp '%(stage)s/opencode' '%(rootfs)s/usr/local/bin/opencode'\n"
        "cp '%(stage)s/rg' '%(rootfs)s/usr/local/bin/rg'\n"
        "chmod +x '%(rootfs)s/usr/local/bin/opencode' '%(rootfs)s/usr/local/bin/rg'\n"
        "mkdir -p '%(home)s'\n"
        "uid=$(chroot '%(rootfs)s' id -u %(user)s)\n"
        "chown -R \"$uid:$uid\" '%(home)s'\n"
        "echo '%(stamp)s' > '%(rootfs)s/.strata-stamp'\n"
    ) % {"rootfs": sc_data.WSL_ROOTFS, "stamp": stamp, "suite": sc_data.WSL_DEBIAN_SUITE, "mirror": sc_data.WSL_DEBIAN_MIRROR,
         "packages": packages, "user": sc_data.WSL_SANDBOX_USER, "stage": stage, "home": sc_data.WSL_HOME}

    sc_console.write_info("building the WSL sandbox rootfs in %s "
               "(the first build downloads the debian base and the toolchain, so it can take a few minutes)"
               % sc_data.WSL_ROOTFS)
    proc = wsl_run_script(wsl, distro, script, "rootfs")

    if proc.returncode:
        sc_console.fail("the WSL sandbox rootfs build failed (%s)." % (wsl_tail(proc) or "unknown error"),
             "Check network access inside %s (try: wsl -d %s) and run the script again." % (distro, distro))

    sc_console.write_ok("WSL sandbox rootfs built (opencode %s)" % version)
def wsl_push_runtime_files(wsl, distro):
    relay_path = os.path.join(sc_paths.WSL_DIR, "relay.py")
    sc_util.write_text_file(relay_path, sc_data.WSL_RELAY_PY)
    launcher_path = os.path.join(sc_paths.WSL_DIR, "launcher.sh")
    sc_util.write_text_file(launcher_path, sc_data.WSL_LAUNCHER_SH)
    probe_path = os.path.join(sc_paths.WSL_DIR, "probe.sh")
    sc_util.write_text_file(probe_path, sc_data.WSL_PROBE_SH)
    wrapper = sc_data.WSL_NSPAWN_WRAPPER % {"rootfs": sc_data.WSL_ROOTFS, "relay": sc_data.WSL_RELAY_DIR,
                                    "extras": sc_data.WSL_EXTRAS_PATH}
    wrapper_path = os.path.join(sc_paths.WSL_DIR, "nspawn-wrapper.sh")
    sc_util.write_text_file(wrapper_path, wrapper)

    script = (
        "set -e\n"
        "mkdir -p '%(script_dir)s'\n"
        "chmod 700 '%(script_dir)s'\n"
        "tr -d '\\r' < '%(relay)s' > '%(script_dir)s/strata-wsl-relay.py'\n"
        "chmod 600 '%(script_dir)s/strata-wsl-relay.py'\n"
        "tr -d '\\r' < '%(wrapper)s' > '%(nspawn)s'\n"
        "chmod 700 '%(nspawn)s'\n"
        "rm -f '%(extras)s'\n"
        "mkdir -p '%(relay_dir)s'\n"
        "chmod 700 '%(relay_dir)s'\n"
        "mkdir -p '%(rootfs)s%(script_dir)s'\n"
        "tr -d '\\r' < '%(launcher)s' > '%(rootfs)s%(launcher_in)s'\n"
        "tr -d '\\r' < '%(probe)s' > '%(rootfs)s%(probe_in)s'\n"
        "chmod +x '%(rootfs)s%(launcher_in)s' '%(rootfs)s%(probe_in)s'\n"
        "uid=$(chroot '%(rootfs)s' id -u %(user)s)\n"
        "mkdir -p '%(home)s'\n"
        "chown \"$uid:$uid\" '%(home)s'\n"
    ) % {"relay": wsl_wslpath_quoted(relay_path), "wrapper": wsl_wslpath_quoted(wrapper_path),
         "nspawn": sc_data.WSL_NSPAWN_SCRIPT, "relay_dir": sc_data.WSL_RELAY_DIR, "script_dir": sc_data.WSL_SCRIPT_DIR,
         "extras": sc_data.WSL_EXTRAS_PATH,
         "launcher": wsl_wslpath_quoted(launcher_path), "probe": wsl_wslpath_quoted(probe_path),
         "launcher_in": sc_data.WSL_LAUNCHER_PATH, "probe_in": sc_data.WSL_PROBE_PATH,
         "rootfs": sc_data.WSL_ROOTFS, "user": sc_data.WSL_SANDBOX_USER, "home": sc_data.WSL_HOME}

    proc = wsl_run_script(wsl, distro, script, "runtime")

    if proc.returncode:
        sc_console.fail("the WSL sandbox runtime files could not be prepared (%s)." % (wsl_tail(proc) or "unknown error"))
def wsl_stop_relay(wsl, distro):
    try:
        subprocess.run([wsl, "-d", distro, "-u", "root", "--", "systemctl", "stop", sc_data.WSL_RELAY_UNIT],
                       capture_output=True, text=True, errors="replace", timeout=30)
    except Exception:
        pass
def wsl_relay_active(wsl, distro):
    try:
        proc = subprocess.run([wsl, "-d", distro, "-u", "root", "--",
                               "systemctl", "is-active", sc_data.WSL_RELAY_UNIT],
                              capture_output=True, text=True, errors="replace", timeout=30)
    except Exception:
        return False
    return (proc.stdout or "").strip() == "active"
def wsl_start_relay(wsl, distro, port):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the WSL model relay: %r" % (port,))
    wsl_stop_relay(wsl, distro)
    proc = subprocess.run([wsl, "-d", distro, "-u", "root", "--",
                           "systemd-run", "--collect", "--unit", sc_data.WSL_RELAY_UNIT,
                           "python3", "%s/strata-wsl-relay.py" % sc_data.WSL_SCRIPT_DIR, sc_data.WSL_RELAY_DIR, str(valid_port)],
                          capture_output=True, text=True, errors="replace", timeout=60)

    if proc.returncode:
        sc_console.fail("the WSL model relay could not be started (%s)." % (wsl_tail(proc) or "unknown error"),
             "Check that python3 is installed inside %s and run the script again." % distro)

    wait = wsl_run_script(wsl, distro,
                          "for i in $(seq 1 20); do [ -S '%s/relay.sock' ] && exit 0; sleep 0.5; done; exit 1"
                          % sc_data.WSL_RELAY_DIR, "relaywait")

    if wait.returncode:
        wsl_stop_relay(wsl, distro)
        sc_console.fail("the WSL model relay started but never created its socket in %s." % sc_data.WSL_RELAY_DIR,
             "Run 'journalctl -u %s' inside %s to see why it stopped, then try again."
             % (sc_data.WSL_RELAY_UNIT, distro))
def wsl_nspawn_base(wsl, distro):
    return [wsl, "-d", distro, "-u", "root", "--", "bash", sc_data.WSL_NSPAWN_SCRIPT]
def wsl_models_reachable(wsl, distro, port, api_key=None):
    probe = wsl_nspawn_base(wsl, distro) + [sc_data.WSL_PROBE_PATH, str(port)] + ([api_key] if api_key else [])
    try:
        proc = subprocess.run(probe, capture_output=True, text=True, errors="replace", timeout=120)
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0
def wsl_write_extras(wsl, distro, extras):
    path = os.path.join(sc_paths.WSL_DIR, "extras.txt")
    body = "".join("%s\n" % base64.b64encode(item.encode("utf-8")).decode("ascii") for item in extras)
    sc_util.write_text_file(path, body)
    script = "mkdir -p '%s'\nchmod 700 '%s'\ntr -d '\\r' < '%s' > '%s'\nchmod 600 '%s'\n" % (
        sc_data.WSL_SCRIPT_DIR, sc_data.WSL_SCRIPT_DIR, wsl_wslpath_quoted(path), sc_data.WSL_EXTRAS_PATH, sc_data.WSL_EXTRAS_PATH
    )
    try:
        proc = wsl_run_script(wsl, distro, script, "extras")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

    if proc.returncode:
        sc_console.fail("the WSL sandbox mount options could not be prepared (%s)." % (wsl_tail(proc) or "unknown error"))
def run_opencode_wsl(handle, port, open_code_json):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the WSL sandbox: %r" % (port,))
    port = valid_port

    wsl, distro = handle["wsl"], handle["distro"]

    if sc_paths.IS_WINDOWS and sc_paths.PROJECT_DIR.startswith("\\\\"):
        sc_console.fail("the WSL sandbox cannot mount the current folder: %s" % sc_paths.PROJECT_DIR,
             "WSL cannot bind-mount network shares; cd to a local drive folder and run again.")

    project_host_path = _validate_bind_host_path(sc_paths.PROJECT_DIR, "project folder")

    if wsl_relay_active(wsl, distro):
        sc_console.fail("another sandboxed OpenCode is already running through the WSL relay.",
             "Close that session's window first; WSL-sandboxed OpenCode instances share one relay. "
             "If that window no longer exists (the session crashed), stop the leftover relay with: scode -Stop")

    wsl_push_runtime_files(wsl, distro)
    wsl_start_relay(wsl, distro, port)

    try:
        if not wsl_models_reachable(wsl, distro, port, sc_server.load_api_key()):
            sc_console.fail("the WSL sandbox could not reach the Strata endpoint through the relay.",
                 "the WSL sandbox needs mirrored networking so WSL shares the Windows loopback: put "
                 "[wsl2] and networkingMode=mirrored into %USERPROFILE%\\.wslconfig, run wsl --shutdown, "
                 "and try again (with NAT-mode WSL the Hyper-V firewall blocks WSL-to-Windows connections)")

        mount = sandbox_mount_path(project_host_path)
        sandbox_json = sandbox_config_content(open_code_json, "http://127.0.0.1", port)

        no_proxy = "127.0.0.1,localhost"
        extras = ["--bind=%s:%s" % (_nspawn_escape_bind_path(wsl_wslpath(project_host_path)), mount),
                  "--bind=%s:/home/sandbox" % sc_data.WSL_HOME]

        for name, value in (("OPENCODE_CONFIG_DIR", "/tmp/strata-opencode-config"),
                            ("OPENCODE_CONFIG_CONTENT", sandbox_json)):
            extras.append("--setenv=%s=%s" % (name, value))

        for name, value in offline_proxy_pairs(no_proxy):
            extras.append("--setenv=%s=%s" % (name, value))

        wsl_write_extras(wsl, distro, extras)

        arguments = wsl_nspawn_base(wsl, distro) + [sc_data.WSL_LAUNCHER_PATH, str(port), mount]

        sc_console.write_info("project folder mounted at %s (read-write)" % mount)
        rc = subprocess.run(arguments).returncode

        if rc:
            sc_console.write_warn("the WSL container exited with code %d" % rc)
    finally:
        sc_console.reset_terminal_mouse()
        wsl_stop_relay(wsl, distro)
        subprocess.run([wsl, "-d", distro, "-u", "root", "--", "rm", "-f", sc_data.WSL_EXTRAS_PATH],
                       capture_output=True, text=True, errors="replace")
def strata_sandbox_image_tag(strata_version):
    return "%s:%s-%s" % (sc_data.STRATA_SANDBOX_IMAGE, sc_util.sanitize_version_tag(strata_version) or "latest",
                         sc_data.STRATA_SANDBOX_IMAGE_REVISION)
def prune_old_strata_sandbox_images(tool, keep_tag):
    rc, tags = sc_util.run_native(tool, ["image", "ls", "--filter", "reference=%s" % sc_data.STRATA_SANDBOX_IMAGE,
                                 "--format", "{{.Repository}}:{{.Tag}}"])

    for old_tag in tags:
        if old_tag and old_tag != keep_tag:
            sc_util.run_native(tool, ["rmi", old_tag])
def ensure_strata_sandbox_image(backend, tool, strata_version):
    tag = strata_sandbox_image_tag(strata_version)

    rc, _lines = sc_util.run_native(tool, ["image", "inspect", tag])

    if rc == 0:
        sc_console.write_skip("Strata sandbox image is already built (%s)" % tag)
        prune_old_strata_sandbox_images(tool, tag)
        return tag

    loaded_tag = try_load_cached_image(tool, tag, "strata-sandbox.tar", ref_prefix=sc_data.STRATA_SANDBOX_IMAGE)
    if loaded_tag:
        sc_console.write_ok("loaded pre-built Strata sandbox image (%s)" % loaded_tag)
        prune_old_strata_sandbox_images(tool, loaded_tag)
        return loaded_tag

    build = os.path.join(sc_paths.SANDBOX_DIR, "strata-build")
    os.makedirs(build, exist_ok=True)
    sc_util.write_text_file(os.path.join(build, "Dockerfile"), sc_data.STRATA_SANDBOX_DOCKERFILE)

    sc_console.write_info("building the Strata sandbox image %s "
               "(the first build downloads the debian base and Python runtime packages)" % tag)
    proc = subprocess.run([tool, "build", "-t", tag, build],
                          capture_output=True, text=True, errors="replace", timeout=3600)

    if proc.returncode:
        tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-4:]
        sc_console.fail("the Strata sandbox image build failed (%s)." % " | ".join(tail),
             "Check that %s is running and try again." % backend.get("noun", backend["label"]))

    prune_old_strata_sandbox_images(tool, tag)
    return tag
def _parse_config_component_shape(strata_config):
    if not isinstance(strata_config, dict):
        return None, "strata"
    exe = str(strata_config.get("exe") or "").strip()
    if not exe.startswith("component:"):
        return None, "strata"
    spec = exe[len("component:"):].strip()
    comp_name, _, program = spec.partition("/")
    comp_name = comp_name.strip()
    program = program.strip()
    if program.lower().endswith(".exe"):
        program = program[:-4]
    req_bin = program if program else "strata"
    if comp_name in ("", "strata-engine"):
        return None, req_bin
    if comp_name == "strata-inkling":
        return "inkling2", (program or "strata-inkling")
    if comp_name.startswith("strata-"):
        shape = comp_name[len("strata-"):].replace("-", "_")
        if shape and re.match(r"^[a-z][a-z0-9_]{1,21}[a-z0-9]$", shape) and "__" not in shape:
            default_bin = {"hy4": "strata-hy4", "inkling2": "strata-inkling", "ling32": "strata-ling32"}.get(shape, "strata")
            return shape, (program or default_bin)
    return None, req_bin
def find_linux_strata_engine_dir(strata_root, strata_config=None):
    shape, req_bin = _parse_config_component_shape(strata_config)
    comp_dir = sc_system.strata_components_dir()

    if not sc_paths.IS_WINDOWS and not shape:
        native_dir = os.path.join(strata_root, "engine")
        if os.path.isfile(os.path.join(native_dir, req_bin)):
            return native_dir

    if not shape:
        linux_dir = os.path.join(strata_root, "engine-linux")
        if os.path.isfile(os.path.join(linux_dir, req_bin)):
            return linux_dir

    search_roots = []
    if shape:
        if strata_root:
            search_roots.append(os.path.join(strata_root, "engine-feed", "shapes", shape, "engine"))
        if not sc_paths.IS_WINDOWS and comp_dir:
            search_roots.append(os.path.join(comp_dir, "shapes", shape, "engine"))
    else:
        if strata_root:
            search_roots.append(os.path.join(strata_root, "engine-feed", "engine"))
        if not sc_paths.IS_WINDOWS and comp_dir:
            search_roots.append(os.path.join(comp_dir, "engine"))

    for feed_engine_dir in search_roots:
        if not os.path.isdir(feed_engine_dir):
            continue
        candidates = sorted(
            glob.glob(os.path.join(feed_engine_dir, "*-linux-x86_64-*")),
            key=lambda p: os.path.getmtime(p),
            reverse=True,
        )
        for cand in candidates:
            if (os.path.isfile(os.path.join(cand, req_bin))
                    and os.path.isfile(os.path.join(cand, "strata"))
                    and sc_system.is_component_package_intact(cand)):
                return cand

    return None
def ensure_linux_strata_engine(strata_root, strata_config=None):
    sc_system.prune_broken_strata_components(strata_root)
    existing = find_linux_strata_engine_dir(strata_root, strata_config)
    if existing:
        sc_console.write_skip("Linux Strata engine is ready (%s)" % existing)
        return existing

    python = sc_system.venv_python(strata_root)
    if not os.path.isfile(python):
        sc_console.fail("Strata Python environment was not found: %s" % python)

    shape, req_bin = _parse_config_component_shape(strata_config)
    sc_console.write_info("fetching the Linux x86_64 Strata engine for container isolation from the signed feed")

    fetch_script = (
        "import os, shutil, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, %r)\n"
        "from strata_cli import update_cmd\n"
        "from strata_control import engine_component as ec, feed as feedmod, shape_engine, signing, updater\n"
        "root = Path(%r)\n"
        "shape = %r\n"
        "store = root / 'engine-feed'\n"
        "store.mkdir(parents=True, exist_ok=True)\n"
        "state = updater.State(store)\n"
        "hw = dict(updater.detect_hardware(os.environ))\n"
        "hw['platform'] = 'linux-x86_64'\n"
        "hw['backend'] = 'cuda'\n"
        "trusted = signing.load_trusted_keys()\n"
        "source = os.environ.get(update_cmd.ENV_FEED) or state.data.get('feed_source') or update_cmd.DEFAULT_FEED\n"
        "ctx = updater.Context(components=store, source=source, trusted=trusted, hardware=hw, environ=dict(os.environ))\n"
        "feed = updater.open_feed(ctx, state)\n"
        "pool = list(feed.shape_engine(shape)) if shape else list(feed.engine)\n"
        "pkg, reasons = feedmod.select_engine(pool, hw)\n"
        "if pkg is None:\n"
        "    raise SystemExit('no linux-x86_64 engine in feed: ' + '; '.join(reasons))\n"
        "if shape:\n"
        "    dest = store / 'shapes' / shape / 'engine' / updater.folder_name(pkg)\n"
        "else:\n"
        "    dest = store / 'engine' / updater.folder_name(pkg)\n"
        "if not (dest / 'strata').is_file():\n"
        "    dl_kind = ('shape:' + shape) if shape else 'engine'\n"
        "    archive = updater._download(ctx, dl_kind, pkg.url, pkg.size, pkg.sha256, pkg.label, feed)\n"
        "    if shape:\n"
        "        stage_root, comp = shape_engine.stage_shape(ctx, feed, shape, pkg, archive)\n"
        "    else:\n"
        "        stage_root, comp = updater.stage_engine(ctx, feed, pkg, archive)\n"
        "    dest.parent.mkdir(parents=True, exist_ok=True)\n"
        "    if dest.exists():\n"
        "        shutil.rmtree(dest, ignore_errors=True)\n"
        "    shutil.move(str(comp.root), str(dest))\n"
        "    shutil.rmtree(stage_root, ignore_errors=True)\n"
        "print(str(dest))\n"
    ) % (strata_root, strata_root, shape)

    proc = subprocess.run([python, "-c", fetch_script],
                          cwd=strata_root, capture_output=True, text=True, errors="replace")

    if proc.returncode != 0:
        detail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-3:]
        sc_console.fail("could not acquire the Linux Strata engine for container isolation (%s)."
             % (" | ".join(detail) if detail else "unknown error"),
             "Check network access or switch Strata isolation to none with: scode -Setup -StrataIsolation none")

    engine_dir = find_linux_strata_engine_dir(strata_root, strata_config)
    if not engine_dir:
        sc_console.fail("the Linux Strata engine download completed, but the %r binary was not found." % req_bin)

    sc_console.write_ok("Linux Strata engine ready: %s" % engine_dir)
    return engine_dir
def _norm_host_path(path_value):
    return os.path.normcase(os.path.abspath(path_value))
def _is_under_dir(child, parent):
    norm_child = _norm_host_path(child)
    norm_parent = _norm_host_path(parent)
    if norm_child == norm_parent:
        return True
    prefix = norm_parent.rstrip("\\/") + os.sep
    return norm_child.startswith(prefix)
def _rel_posix_path(child, parent):
    try:
        rel = os.path.relpath(os.path.abspath(child), os.path.abspath(parent))
    except ValueError:
        return None
    posix_rel = rel.replace("\\", "/")
    if posix_rel == ".." or posix_rel.startswith("../"):
        return None
    return posix_rel
STRATA_CONFIG_PATH_FLAGS = frozenset((
    "--native", "--pack", "--ple-gguf", "--native-dense-gguf",
    "--embd-gguf", "--expert-profile", "--mtp", "--q4-mtp", "--model", "--tokenizer",
))
def prepare_isolated_strata_config(strata_root, tag, strata_config, engine_dir, runtime_dir, log_in_container):
    os.makedirs(runtime_dir, exist_ok=True)
    safe_tag = sc_util.sanitize_version_tag(tag) or "default"

    cfg_cwd = strata_config.get("cwd") or strata_root
    extra_dirs = []

    def _resolve_candidate(candidate, is_known_path=False):
        if not candidate or not isinstance(candidate, str):
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
            return None
        expanded = os.path.expanduser(candidate)
        if os.path.isabs(expanded):
            return os.path.abspath(expanded) if os.path.exists(expanded) else None
        if not is_known_path:
            return None
        rel_resolved = os.path.abspath(os.path.join(cfg_cwd, expanded))
        return rel_resolved if os.path.exists(rel_resolved) else None

    def _register_dir(abs_cand):
        if _is_under_dir(abs_cand, strata_root) or _is_under_dir(abs_cand, engine_dir):
            return
        mount_root = abs_cand if os.path.isdir(abs_cand) else os.path.dirname(abs_cand)
        if os.path.dirname(mount_root) == mount_root:
            return
        for existing_root in extra_dirs:
            if _is_under_dir(mount_root, existing_root):
                return
        retained = [r for r in extra_dirs if not _is_under_dir(r, mount_root)]
        extra_dirs[:] = retained + [mount_root]

    def _map_path(candidate, is_known_path=False):
        abs_cand = _resolve_candidate(candidate, is_known_path=is_known_path)
        if not abs_cand:
            return candidate
        if _is_under_dir(abs_cand, strata_root):
            rel = _rel_posix_path(abs_cand, strata_root)
            if rel is not None:
                return "/strata" if rel == "." else "/strata/" + rel
        if _is_under_dir(abs_cand, engine_dir):
            rel = _rel_posix_path(abs_cand, engine_dir)
            if rel is not None:
                return "/strata-engine" if rel == "." else "/strata-engine/" + rel

        for idx, existing_root in enumerate(extra_dirs):
            if _is_under_dir(abs_cand, existing_root):
                rel = _rel_posix_path(abs_cand, existing_root)
                if rel is not None:
                    base = "/strata-models-%d" % idx
                    return base if rel == "." else base + "/" + rel

        _register_dir(abs_cand)
        for idx, existing_root in enumerate(extra_dirs):
            if _is_under_dir(abs_cand, existing_root):
                rel = _rel_posix_path(abs_cand, existing_root)
                if rel is not None:
                    base = "/strata-models-%d" % idx
                    return base if rel == "." else base + "/" + rel
        return candidate

    # First pass to find canonical parent directories for external paths
    raw_args = list(strata_config.get("args") or [])
    raw_tokenizer = strata_config.get("tokenizer")
    if isinstance(raw_tokenizer, str) and raw_tokenizer:
        cand = _resolve_candidate(raw_tokenizer, is_known_path=True)
        if cand:
            _register_dir(cand)

    raw_qwen4_mtp = strata_config.get("qwen4_mtp")
    if isinstance(raw_qwen4_mtp, str) and raw_qwen4_mtp:
        cand = _resolve_candidate(raw_qwen4_mtp, is_known_path=True)
        if cand:
            _register_dir(cand)

    for idx, item in enumerate(raw_args):
        if not isinstance(item, str):
            continue
        if "=" in item:
            opt_name, opt_val = item.split("=", 1)
            if opt_name in STRATA_CONFIG_PATH_FLAGS:
                cand = _resolve_candidate(opt_val, is_known_path=True)
                if cand:
                    _register_dir(cand)
                continue
        prev = str(raw_args[idx - 1]) if idx > 0 else ""
        is_flag_val = prev in STRATA_CONFIG_PATH_FLAGS
        cand = _resolve_candidate(item, is_known_path=is_flag_val)
        if cand:
            _register_dir(cand)

    # Re-map with consolidated extra_dirs
    rewritten = dict(strata_config)
    raw_exe = str(strata_config.get("exe") or "")
    use_q4_lite = ("strata-q4-lite" in raw_exe
                   and os.path.isfile(os.path.join(engine_dir, "strata-q4-lite")))
    rewritten["exe"] = "/strata-engine/strata-q4-lite" if use_q4_lite else "/strata-engine/strata"
    rewritten["cwd"] = "/strata"
    rewritten["lib_dirs"] = ["/strata-engine"]
    rewritten["log"] = log_in_container

    if isinstance(raw_tokenizer, str) and raw_tokenizer:
        rewritten["tokenizer"] = _map_path(raw_tokenizer, is_known_path=True)

    if isinstance(raw_qwen4_mtp, str) and raw_qwen4_mtp:
        rewritten["qwen4_mtp"] = _map_path(raw_qwen4_mtp, is_known_path=True)

    mapped_args = []
    for idx, item in enumerate(raw_args):
        if isinstance(item, str) and "=" in item:
            opt_name, opt_val = item.split("=", 1)
            if opt_name in STRATA_CONFIG_PATH_FLAGS:
                mapped_args.append("%s=%s" % (opt_name, _map_path(opt_val, is_known_path=True)))
                continue
        prev = str(raw_args[idx - 1]) if idx > 0 else ""
        is_flag_val = prev in STRATA_CONFIG_PATH_FLAGS
        mapped_args.append(_map_path(item, is_known_path=is_flag_val) if isinstance(item, str) else item)
    rewritten["args"] = mapped_args

    config_filename = "strata-%s-isolated.json" % safe_tag
    host_config_path = os.path.join(runtime_dir, config_filename)
    sc_util.write_text_file(host_config_path, json.dumps(rewritten, indent=2))

    mounts = [
        (_validate_bind_host_path(strata_root, "Strata folder"), "/strata", True),
        (_validate_bind_host_path(engine_dir, "Strata engine folder"), "/strata-engine", True),
        (_validate_bind_host_path(runtime_dir, "Strata runtime folder"), "/strata-run", False),
    ]
    for idx, host_dir in enumerate(extra_dirs):
        mounts.append((_validate_bind_host_path(host_dir, "model folder"), "/strata-models-%d" % idx, True))

    return "/strata-run/" + config_filename, mounts
def start_strata_host_relay(tool, port):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        return False

    sc_util.run_native(tool, ["rm", "-f", sc_data.STRATA_SANDBOX_HOST_RELAY])

    rc, _lines = sc_util.run_native(tool, ["image", "inspect", sc_data.SANDBOX_RELAY_IMAGE])
    if rc != 0:
        try_load_cached_image(tool, sc_data.SANDBOX_RELAY_IMAGE, "sandbox-relay.tar")

    rc, _lines = sc_util.run_native(tool, [
        "run", "-d", "--rm", "--name", sc_data.STRATA_SANDBOX_HOST_RELAY,
        "--security-opt", "no-new-privileges",
        "-p", "127.0.0.1:%d:%d" % (valid_port, valid_port),
        sc_data.SANDBOX_RELAY_IMAGE,
        "tcp-listen:%d,fork,reuseaddr" % valid_port,
        "tcp-connect:%s:%d" % (sc_data.STRATA_SANDBOX_CONTAINER, valid_port),
    ])

    if rc != 0:
        return False

    rc, _lines = sc_util.run_native(tool, ["network", "connect", sc_data.SANDBOX_NETWORK, sc_data.STRATA_SANDBOX_HOST_RELAY])

    if rc != 0:
        sc_util.run_native(tool, ["rm", "-f", sc_data.STRATA_SANDBOX_HOST_RELAY])
        return False

    return True
def start_strata_container_server(backend_name, image_tag, strata_root, tag, strata_config, port, server_log):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the Strata container: %r" % (port,))
    port = valid_port

    backend = CONTAINER_BACKENDS[backend_name]
    tool, detail = container_ready(backend)

    if not tool:
        fail_no_container(backend, detail)

    stop_strata_containers()

    engine_dir = ensure_linux_strata_engine(strata_root, strata_config)
    runtime_dir = os.path.join(sc_paths.SANDBOX_DIR, "strata-run")
    container_cfg_path, mounts = prepare_isolated_strata_config(
        strata_root, tag, strata_config, engine_dir, runtime_dir, "/strata-run/engine.log"
    )

    allowed_hosts = "%s,%s,%s,host.docker.internal,localhost,127.0.0.1" % (
        sc_data.STRATA_SANDBOX_CONTAINER, sc_data.STRATA_SANDBOX_HOST_RELAY, sc_data.SANDBOX_RELAY
    )

    arguments = [
        tool, "run", "--rm", "--name", sc_data.STRATA_SANDBOX_CONTAINER,
        "--network", sc_data.SANDBOX_NETWORK,
        "--hostname", sc_data.STRATA_SANDBOX_CONTAINER,
        "--security-opt", "no-new-privileges",
        "--gpus", "all",
        "--shm-size", "16g",
        "-e", "STRATA_ALLOWED_HOSTS=" + allowed_hosts,
    ]

    # the server reads $STRATA_API_KEY and requires it on every /v1 endpoint
    api_key = sc_server.load_api_key()

    if api_key:
        arguments += ["-e", "STRATA_API_KEY=" + api_key]

    for host_path, container_path, read_only in mounts:
        spec = "%s:%s%s" % (host_path, container_path, ":ro" if read_only else "")
        arguments += ["-v", spec]

    arguments += [
        image_tag,
        "sh", "-c",
        "cp /strata-engine/strata /tmp/strata && chmod +x /tmp/strata && "
        "if [ -f /strata-engine/strata-q4-lite ]; then cp /strata-engine/strata-q4-lite /tmp/strata-q4-lite && chmod +x /tmp/strata-q4-lite; fi && "
        "if [ -f /strata-engine/strata-vision ]; then cp /strata-engine/strata-vision /tmp/strata-vision && chmod +x /tmp/strata-vision; fi && "
        "sed -e 's|\"/strata-engine/strata-q4-lite\"|\"/tmp/strata-q4-lite\"|g' -e 's|\"/strata-engine/strata\"|\"/tmp/strata\"|g' \"$1\" > /tmp/strata-config.json && "
        "export LD_LIBRARY_PATH=/strata-engine:${LD_LIBRARY_PATH:-} && "
        "exec python3 /strata/serve/server.py --engine strata --config /tmp/strata-config.json --port \"$2\" --host 0.0.0.0",
        "strata-container-init",
        container_cfg_path,
        str(port),
    ]

    popen_kwargs = {}
    if sc_paths.IS_WINDOWS:
        flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            flags |= subprocess.CREATE_NO_WINDOW
        if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        popen_kwargs["creationflags"] = flags
    else:
        popen_kwargs["start_new_session"] = True

    log_handle = open(server_log, "wb")
    try:
        server_process = subprocess.Popen(
            arguments,
            cwd=strata_root,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            **popen_kwargs
        )
    finally:
        log_handle.close()

    # Wait briefly for the container to be created so the host relay can resolve it on sc_data.SANDBOX_NETWORK
    for _ in range(30):
        if server_process.poll() is not None:
            break
        rc, ids = sc_util.run_native(tool, ["ps", "-q", "--filter", "name=^%s$" % sc_data.STRATA_SANDBOX_CONTAINER])
        if rc == 0 and ids:
            break
        time.sleep(0.5)

    if server_process.poll() is not None:
        stop_strata_containers()
        return server_process

    if not start_strata_host_relay(tool, port):
        stop_strata_containers()
        try:
            server_process.terminate()
            server_process.wait(timeout=5)
        except Exception:
            pass
        sc_console.fail("could not start the Strata container host relay (%s) on port %d."
             % (sc_data.STRATA_SANDBOX_HOST_RELAY, port),
             "Check that port %d is free and %s can run %s."
             % (port, backend["label"], sc_data.SANDBOX_RELAY_IMAGE))

    return server_process
def ensure_wsl_strata_rootfs(wsl, distro, avx2):
    ensure_wsl_rootfs(wsl, distro, avx2)

    check = wsl_run_script(
        wsl, distro,
        "chroot '%s' python3 -c 'import numpy, jinja2, regex, yaml, tqdm, requests, PIL, psutil, certifi, urllib3' >/dev/null 2>&1"
        % sc_data.WSL_ROOTFS,
        "strata-deps-check",
    )
    if check.returncode == 0:
        sc_console.write_skip("WSL Strata Python runtime packages are already installed in the rootfs")
        return

    sc_console.write_info("installing Python runtime packages for Strata inside the WSL sandbox rootfs")
    install_script = (
        "set -e\n"
        "chroot '%(rootfs)s' apt-get update\n"
        "chroot '%(rootfs)s' env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "
        "python3 python3-numpy python3-jinja2 python3-regex python3-yaml python3-tqdm "
        "python3-requests python3-pil python3-psutil python3-markupsafe python3-certifi "
        "python3-urllib3 python3-idna python3-charset-normalizer libgomp1 libatomic1 libnuma1 zlib1g socat\n"
    ) % {"rootfs": sc_data.WSL_ROOTFS}

    proc = wsl_run_script(wsl, distro, install_script, "strata-deps-install")
    if proc.returncode:
        sc_console.fail("could not install Strata Python dependencies inside the WSL rootfs (%s)."
             % (wsl_tail(proc) or "unknown error"),
             "Check network access inside %s and run the script again." % distro)

    sc_console.write_ok("WSL Strata runtime packages installed in the sandbox rootfs")
def wsl_push_strata_runtime_files(wsl, distro, extras):
    os.makedirs(sc_paths.WSL_DIR, exist_ok=True)
    rev_relay_path = os.path.join(sc_paths.WSL_DIR, "strata-reverse-relay.py")
    sc_util.write_text_file(rev_relay_path, sc_data.WSL_STRATA_REVERSE_RELAY_PY)

    strata_launcher_path = os.path.join(sc_paths.WSL_DIR, "launch-strata.sh")
    sc_util.write_text_file(strata_launcher_path, sc_data.WSL_STRATA_LAUNCHER_SH)

    nspawn_wrapper = (
        "#!/bin/bash\n"
        "set -e\n"
        "export SYSTEMD_NSPAWN_UNIFIED_HIERARCHY=1\n"
        "extra=()\n"
        "if [ -f '%(extras)s' ]; then\n"
        "    while IFS= read -r line; do\n"
        "        [ -n \"$line\" ] && extra+=(\"$(printf '%%s' \"$line\" | base64 -d)\")\n"
        "    done < '%(extras)s'\n"
        "fi\n"
        "for dev in /dev/dxg /dev/nvidiactl /dev/nvidia-uvm /dev/nvidia-uvm-tools /dev/nvidia[0-9]*; do\n"
        "    [ -e \"$dev\" ] && extra+=(\"--bind=$dev\")\n"
        "done\n"
        "[ -d /usr/lib/wsl ] && extra+=(\"--bind-ro=/usr/lib/wsl:/usr/lib/wsl\")\n"
        "exec systemd-nspawn --quiet --directory=%(rootfs)s --machine=%(machine)s "
        "--register=no --private-network --bind=%(relay)s:%(relay)s \"${extra[@]}\" -- \"$@\"\n"
    ) % {
        "rootfs": sc_data.WSL_ROOTFS,
        "machine": sc_data.WSL_STRATA_MACHINE,
        "relay": sc_data.WSL_RELAY_DIR,
        "extras": sc_data.WSL_STRATA_EXTRAS_PATH,
    }
    wrapper_path = os.path.join(sc_paths.WSL_DIR, "strata-nspawn-wrapper.sh")
    sc_util.write_text_file(wrapper_path, nspawn_wrapper)

    extras_path = os.path.join(sc_paths.WSL_DIR, "strata-extras.txt")
    extras_body = "".join("%s\n" % base64.b64encode(item.encode("utf-8")).decode("ascii") for item in extras)
    sc_util.write_text_file(extras_path, extras_body)

    script = (
        "set -e\n"
        "mkdir -p '%(script_dir)s'\n"
        "chmod 700 '%(script_dir)s'\n"
        "tr -d '\\r' < '%(rev_relay)s' > '%(script_dir)s/strata-wsl-strata-relay.py'\n"
        "chmod 600 '%(script_dir)s/strata-wsl-strata-relay.py'\n"
        "tr -d '\\r' < '%(wrapper)s' > '%(nspawn)s'\n"
        "chmod 700 '%(nspawn)s'\n"
        "tr -d '\\r' < '%(extras_src)s' > '%(extras_dst)s'\n"
        "chmod 600 '%(extras_dst)s'\n"
        "mkdir -p '%(relay_dir)s'\n"
        "chmod 700 '%(relay_dir)s'\n"
        "mkdir -p '%(rootfs)s%(script_dir)s'\n"
        "tr -d '\\r' < '%(launcher)s' > '%(rootfs)s%(launcher_in)s'\n"
        "chmod +x '%(rootfs)s%(launcher_in)s'\n"
    ) % {
        "rev_relay": wsl_wslpath_quoted(rev_relay_path),
        "wrapper": wsl_wslpath_quoted(wrapper_path),
        "nspawn": sc_data.WSL_STRATA_NSPAWN_SCRIPT,
        "extras_src": wsl_wslpath_quoted(extras_path),
        "extras_dst": sc_data.WSL_STRATA_EXTRAS_PATH,
        "relay_dir": sc_data.WSL_RELAY_DIR,
        "rootfs": sc_data.WSL_ROOTFS,
        "script_dir": sc_data.WSL_SCRIPT_DIR,
        "launcher": wsl_wslpath_quoted(strata_launcher_path),
        "launcher_in": sc_data.WSL_STRATA_LAUNCHER_PATH,
    }

    try:
        proc = wsl_run_script(wsl, distro, script, "strata-runtime")
    finally:
        try:
            os.remove(extras_path)
        except OSError:
            pass
    if proc.returncode:
        sc_console.fail("the WSL Strata sandbox runtime files could not be prepared (%s)."
             % (wsl_tail(proc) or "unknown error"))
def wsl_stop_strata_relay(wsl, distro):
    try:
        subprocess.run([wsl, "-d", distro, "-u", "root", "--", "systemctl", "stop", sc_data.WSL_STRATA_RELAY_UNIT],
                       capture_output=True, text=True, errors="replace", timeout=15)
    except Exception:
        pass
def wsl_start_strata_relay(wsl, distro, port):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the WSL Strata relay: %r" % (port,))
    wsl_stop_strata_relay(wsl, distro)
    proc = subprocess.run([
        wsl, "-d", distro, "-u", "root", "--",
        "systemd-run", "--collect", "--unit", sc_data.WSL_STRATA_RELAY_UNIT,
        "python3", "%s/strata-wsl-strata-relay.py" % sc_data.WSL_SCRIPT_DIR, sc_data.WSL_RELAY_DIR, str(valid_port),
    ], capture_output=True, text=True, errors="replace", timeout=60)

    if proc.returncode:
        sc_console.fail("the WSL Strata reverse relay could not be started (%s)." % (wsl_tail(proc) or "unknown error"),
             "Check that port %d is free inside WSL (%s) and run the script again." % (valid_port, distro))

    # a single sleep + is-active check can false-fail on a slow disk and misses a
    # relay that dies a second later: poll for a few seconds and require the unit
    # to stay active, so both a slow start and an immediate exit are handled
    ever_active = False
    still_active = False

    for _attempt in range(12):
        time.sleep(0.5)
        active = False
        try:
            active_proc = subprocess.run(
                [wsl, "-d", distro, "-u", "root", "--",
                 "systemctl", "is-active", sc_data.WSL_STRATA_RELAY_UNIT],
                capture_output=True, text=True, errors="replace", timeout=15,
            )
            active = (active_proc.stdout or "").strip() == "active"
        except Exception:
            pass

        if active:
            ever_active = True
            still_active = True
        elif ever_active:
            still_active = False
            break

    if not still_active:
        wsl_stop_strata_relay(wsl, distro)
        detail = ("it exited shortly after starting" if ever_active
                  else "it never became active")
        sc_console.fail("the WSL Strata reverse relay %s (port %d may already be in use)." % (detail, valid_port),
             "Check that port %d is free inside WSL (%s) and run the script again." % (valid_port, distro))
def start_strata_wsl_server(handle, strata_root, tag, strata_config, port, server_log):
    valid_port = sc_server._valid_port(port)
    if valid_port is None:
        sc_console.fail("invalid server port for the WSL Strata server: %r" % (port,))
    port = valid_port

    wsl, distro = handle["wsl"], handle["distro"]

    stop_strata_wsl()

    safe_tag = sc_util.sanitize_version_tag(tag) or "default"
    engine_dir = ensure_linux_strata_engine(strata_root, strata_config)
    runtime_dir = os.path.join(sc_paths.WSL_DIR, "strata-run")
    container_cfg_path, mounts = prepare_isolated_strata_config(
        strata_root, safe_tag, strata_config, engine_dir, runtime_dir, "/strata-run/engine.log"
    )

    stage_engine_script = (
        "set -e\n"
        "mkdir -p '%(rootfs)s/strata-engine-bin'\n"
        "cp -f '%(eng)s/'* '%(rootfs)s/strata-engine-bin/' 2>/dev/null || true\n"
        "chmod +x '%(rootfs)s/strata-engine-bin/strata'\n"
        "[ -f '%(rootfs)s/strata-engine-bin/strata-q4-lite' ] && chmod +x '%(rootfs)s/strata-engine-bin/strata-q4-lite' || true\n"
        "[ -f '%(rootfs)s/strata-engine-bin/strata-vision' ] && chmod +x '%(rootfs)s/strata-engine-bin/strata-vision' || true\n"
        "[ -x '%(rootfs)s/strata-engine-bin/strata' ]\n"
    ) % {"rootfs": sc_data.WSL_ROOTFS, "eng": wsl_wslpath_quoted(engine_dir)}
    proc = wsl_run_script(wsl, distro, stage_engine_script, "stage-strata-engine")
    if proc.returncode:
        sc_console.fail("could not stage the Linux Strata engine into the WSL sandbox (%s)."
             % (wsl_tail(proc) or "unknown error"))

    # Point exe and lib_dirs to /strata-engine-bin inside rootfs so bind-mounted drvfs noexec/chmod never blocks execution
    rewritten_path = os.path.join(runtime_dir, "strata-%s-isolated.json" % safe_tag)
    rewritten_cfg = sc_util.read_json(rewritten_path) or {}
    if rewritten_cfg.get("exe") == "/strata-engine/strata-q4-lite":
        rewritten_cfg["exe"] = "/strata-engine-bin/strata-q4-lite"
    else:
        rewritten_cfg["exe"] = "/strata-engine-bin/strata"
    rewritten_cfg["lib_dirs"] = ["/strata-engine-bin", "/usr/lib/wsl/lib"]
    sc_util.write_text_file(rewritten_path, json.dumps(rewritten_cfg, indent=2))

    extras = [
        "--setenv=LD_LIBRARY_PATH=/strata-engine-bin:/usr/lib/wsl/lib",
        "--setenv=PATH=/usr/lib/wsl/lib:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv=STRATA_ALLOWED_HOSTS=localhost,127.0.0.1,host.docker.internal,%s" % sc_data.SANDBOX_RELAY,
    ]

    # the server reads $STRATA_API_KEY and requires it on every /v1 endpoint
    api_key = sc_server.load_api_key()

    if api_key:
        extras.append("--setenv=STRATA_API_KEY=%s" % api_key)

    for host_path, container_path, read_only in mounts:
        if container_path == "/strata-engine":
            continue
        flag = "--bind-ro" if read_only else "--bind"
        extras.append("%s=%s:%s" % (flag, _nspawn_escape_bind_path(wsl_wslpath(host_path)), container_path))

    wsl_push_strata_runtime_files(wsl, distro, extras)
    wsl_start_strata_relay(wsl, distro, port)

    popen_kwargs = {}
    if sc_paths.IS_WINDOWS:
        flags = 0
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            flags |= subprocess.CREATE_NO_WINDOW
        if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        popen_kwargs["creationflags"] = flags
    else:
        popen_kwargs["start_new_session"] = True

    log_handle = open(server_log, "wb")
    try:
        server_process = subprocess.Popen(
            [wsl, "-d", distro, "-u", "root", "--",
             "systemd-run", "--wait", "--pipe", "--collect", "--unit", sc_data.WSL_STRATA_UNIT,
             "bash", sc_data.WSL_STRATA_NSPAWN_SCRIPT, sc_data.WSL_STRATA_LAUNCHER_PATH, str(port), container_cfg_path],
            cwd=strata_root,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            **popen_kwargs
        )
    except Exception:
        wsl_stop_strata_relay(wsl, distro)
        raise
    finally:
        log_handle.close()

    return server_process
