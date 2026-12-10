# the interactive face of strata-coder: prompts, menus, aliases, and the
# detached-GUI glue

import codecs
import ctypes
import importlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
import sc_console
import sc_data
import sc_paths
import sc_sandbox
import sc_system
import sc_util

if sys.platform == "win32":
    import msvcrt
    import winreg
else:
    import select
    import termios
    import tty

def _win_process_map():
    if not sc_paths.IS_WINDOWS:
        return {}
    try:
        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if snap == ctypes.c_void_p(-1).value or snap == -1 or snap == 0:
            return {}
        h_snap = ctypes.c_void_p(snap)
        try:
            class _PROCESSENTRY32W(ctypes.Structure):
                _fields_ = [
                    ("dwSize", ctypes.c_uint32),
                    ("cntUsage", ctypes.c_uint32),
                    ("th32ProcessID", ctypes.c_uint32),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", ctypes.c_uint32),
                    ("cntThreads", ctypes.c_uint32),
                    ("th32ParentProcessID", ctypes.c_uint32),
                    ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", ctypes.c_uint32),
                    ("szExeFile", ctypes.c_wchar * 260),
                ]

            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            procs = {}
            if kernel32.Process32FirstW(h_snap, ctypes.byref(entry)):
                while True:
                    procs[int(entry.th32ProcessID)] = (
                        str(entry.szExeFile or "").strip().lower(),
                        int(entry.th32ParentProcessID),
                    )
                    if not kernel32.Process32NextW(h_snap, ctypes.byref(entry)):
                        break
            return procs
        finally:
            kernel32.CloseHandle(h_snap)
    except Exception:
        return {}

def get_calling_shell():
    if os.environ.get("MSYSTEM"):
        return "bash"

    if not sc_paths.IS_WINDOWS:
        wanted = ("bash", "zsh", "sh", "dash", "ksh", "fish")
        pid = os.getpid()
        visited = set()
        for _ in range(6):
            if pid <= 1 or pid in visited:
                break
            visited.add(pid)
            try:
                with open("/proc/%d/stat" % pid, "r", encoding="utf-8", errors="replace") as handle:
                    raw_stat = handle.read()
                if ") " not in raw_stat:
                    break
                fields = raw_stat.rsplit(") ", 1)[1].split()
                if len(fields) < 2:
                    break
                ppid = int(fields[1])
                with open("/proc/%d/comm" % pid, "r", encoding="utf-8", errors="replace") as handle:
                    name = handle.read().strip().lower().lstrip("-")
                if name in wanted:
                    return "zsh" if name == "zsh" else "bash"
                if ppid <= 1 or ppid == pid:
                    break
                pid = ppid
            except (OSError, IndexError, ValueError):
                break

        shell = os.path.basename(os.environ.get("SHELL") or "").strip().lower().lstrip("-")
        if shell in wanted:
            return "zsh" if shell == "zsh" else "bash"
        return "bash"

    procs = _win_process_map()
    if procs:
        my_pid = os.getpid()
        pid = my_pid
        visited = set()
        for _ in range(8):
            if pid <= 0 or pid in visited or pid not in procs:
                break
            visited.add(pid)
            name, ppid = procs[pid]
            if name in ("bash.exe", "sh.exe"):
                return "bash"
            if name == "cmd.exe":
                return "cmd"
            if name in ("powershell.exe", "pwsh.exe") and pid != my_pid:
                return "powershell"
            if ppid <= 0 or ppid == pid:
                break
            pid = ppid

    try:
        my_pid = os.getpid()
        pid = my_pid
        visited = set()
        for _ in range(6):
            if pid <= 0 or pid in visited:
                break
            visited.add(pid)
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_Process -Filter \"ProcessId = %d\") | "
                 "ForEach-Object { $_.Name + \"`t\" + $_.ParentProcessId }" % int(pid)],
                capture_output=True, text=True, errors="replace", timeout=5,
                creationflags=sc_util.no_window_flags(),
            )
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if "\t" in ln]
            if not lines:
                break
            parts = lines[-1].split("\t")
            name = parts[0].strip().lower()
            if name in ("bash.exe", "sh.exe"):
                return "bash"
            if name == "cmd.exe":
                return "cmd"
            if name in ("powershell.exe", "pwsh.exe") and pid != my_pid:
                return "powershell"
            if len(parts) < 2 or not parts[1].strip().isdigit():
                break
            pid = int(parts[1].strip())
    except Exception:
        pass

    return "cmd"

def _has_control_chars(value):
    text = str(value or "")
    return any(ord(ch) < 32 or (0x7F <= ord(ch) <= 0x9F) for ch in text)

def _bash_block():
    python_cmd = sys.executable
    script_cmd = sc_paths.SCRIPT_PATH
    if sc_paths.IS_WINDOWS:
        python_cmd = python_cmd.replace("\\", "/")
        script_cmd = script_cmd.replace("\\", "/")

    printf_off = "".join(seq.replace("\x1b", "\\033") for seq in sc_console.mouse_off_sequences())

    lines = [
        "# BEGIN strata-coder scode",
        "SCODE_PY=%s" % shlex.quote(python_cmd),
        "SCODE_CMD=%s" % shlex.quote(script_cmd),
        "unset -f scode 2>/dev/null",
        "scode() {",
        '    "$SCODE_PY" "$SCODE_CMD" "$@"',
        "    local rc=$?",
        '    printf "%s" 2>/dev/null >/dev/tty' % printf_off,
        "    return $rc",
        "}",
        "# END strata-coder scode",
    ]
    return "\n".join(lines)
def _ps_quote(value):
    text = str(value)
    # only the ASCII quote delimits a PowerShell single-quoted string; doubling
    # curly quotes would insert extra characters and corrupt any path containing
    # one (e.g. a OneDrive folder named "Projects’24")
    text = text.replace("'", "''")
    return "'" + text + "'"
def _strip_legacy_block(path, begin, end):
    if sc_console._is_symlink_or_reparse(path) or not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8", errors="surrogateescape") as handle:
            text = handle.read()
    except OSError:
        return
    pattern = r"(?ms)^[ \t]*" + re.escape(begin) + r".*?^[ \t]*" + re.escape(end) + r"[ \t]*\r?\n?"
    new_text = re.sub(pattern, "", text)
    if new_text != text:
        if sc_console._is_symlink_or_reparse(path):
            return
        try:
            with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as handle:
                handle.write(new_text)
        except OSError:
            pass
def install_scode_alias(shell):
    """Add the scode alias to the shell's profile; returns (ok, reason). reason is
    "" on success and explains a skipped install otherwise, so GUI callers (whose
    console output goes nowhere) can show the user what happened."""
    shell = (shell or "").strip().lower()
    if shell not in ("bash", "zsh", "powershell", "cmd"):
        return False, "unknown alias target '%s' (valid: cmd, powershell, bash, zsh)" % shell

    sc_console.write_info("adding the scode shortcut to " + shell)

    if _has_control_chars(sys.executable) or _has_control_chars(sc_paths.SCRIPT_PATH):
        sc_console.write_warn("the scode shortcut for %s was skipped: the Python or script path contains "
                   "control characters" % shell)
        return False, "the Python or script path contains control characters"

    if shell in ("bash", "zsh"):
        home = os.environ.get("HOME") or os.path.expanduser("~")
        if _has_control_chars(home):
            sc_console.write_warn("the scode shortcut for %s was skipped: HOME contains control characters" % shell)
            return False, "HOME contains control characters"

        if shell == "bash":
            profile_file = os.path.join(home, ".bash_profile" if sc_paths.IS_WINDOWS else ".bashrc")
        else:
            profile_file = os.path.join(home, ".zshrc")

        begin = "# BEGIN strata-coder scode"
        end = "# END strata-coder scode"

        _strip_legacy_block(profile_file, "# BEGIN strata-coder s2code", "# END strata-coder s2code")
        if not sc_util.update_profile_block(profile_file, begin, end, _bash_block(), r"^[ \t]*alias (scode|s2code)=.*\r?\n?"):
            return False, "the profile file %s could not be written" % profile_file
        sc_console.write_ok("updated the scode function in " + profile_file)
        return True, ""
    elif shell == "powershell":
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "$PROFILE.CurrentUserCurrentHost"],
                capture_output=True, text=True, errors="replace", timeout=10,
                creationflags=sc_util.no_window_flags(),
            )
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
            profile_file = lines[-1] if (proc.returncode == 0 and lines) else ""
        except Exception:
            profile_file = ""

        if not profile_file or _has_control_chars(profile_file) or not os.path.isabs(profile_file):
            return False, "could not locate the PowerShell profile to add scode"

        begin = "# >>> strata-coder scode >>>"
        end = "# <<< strata-coder scode <<<"
        block = "\n".join([
            begin,
            "function scode { & %s %s @args }" % (_ps_quote(sys.executable), _ps_quote(sc_paths.SCRIPT_PATH)),
            end,
        ])

        _strip_legacy_block(profile_file, "# >>> strata-coder s2code >>>", "# <<< strata-coder s2code <<<")
        if not sc_util.update_profile_block(profile_file, begin, end, block):
            return False, "the PowerShell profile %s could not be written" % profile_file
        sc_console.write_ok("updated the scode function in " + profile_file)
        return True, ""
    elif shell == "cmd":
        user_profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        macro_dir = os.path.join(user_profile, "bin")
        macro_file = os.path.join(macro_dir, "cmd_macros.doskey")

        cmd_paths = (sys.executable, sc_paths.SCRIPT_PATH, macro_file)
        if any('"' in p for p in cmd_paths):
            sc_console.write_warn("the scode shortcut for cmd was skipped: a path contains a \" character, "
                       "which DOSKEY macros cannot hold")
            return False, "a path contains a quote character, which DOSKEY macros cannot hold"

        if any(_has_control_chars(p) or any(ch in p for ch in "&|<>^%!$") for p in cmd_paths):
            sc_console.write_warn("the scode shortcut for cmd was skipped: a path contains special CMD or "
                       "DOSKEY characters (& | < > ^ % ! $)")
            return False, "a path contains special CMD or DOSKEY characters"

        enc = _oem_encoding()
        try:
            for p in cmd_paths:
                p.encode(enc)
        except UnicodeEncodeError:
            sc_console.write_warn("the scode shortcut for cmd was skipped: a path contains characters outside "
                       "the console OEM code page (%s)" % enc)
            return False, "a path contains characters outside the console code page (%s)" % enc

        os.makedirs(macro_dir, exist_ok=True)
        if sc_console._is_symlink_or_reparse(macro_dir) or sc_console._is_symlink_or_reparse(macro_file):
            sc_console.write_warn("the scode shortcut for cmd was skipped: %s is a symlink or reparse point" % macro_file)
            return False, "%s is a symlink or reparse point" % macro_file

        lines = []
        if os.path.isfile(macro_file):
            try:
                with open(macro_file, "r", encoding=enc, errors="replace") as handle:
                    lines = [ln for ln in handle.read().splitlines()
                             if not re.match(r"^\s*(scode|s2code)=", ln)]
            except OSError:
                pass

        lines.append('scode="%s" "%s" $*' % (sys.executable, sc_paths.SCRIPT_PATH))

        if sc_console._is_symlink_or_reparse(macro_file):
            sc_console.write_warn("the scode shortcut for cmd was skipped: %s is a symlink or reparse point" % macro_file)
            return False, "%s is a symlink or reparse point" % macro_file
        with open(macro_file, "w", encoding=enc, newline="") as handle:
            handle.write("\r\n".join(lines) + "\r\n")
        sc_console.write_ok("updated the DOSKEY macro: " + macro_file)

        loader = 'doskey /macrofile="%s"' % macro_file
        try:
            key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                     r"Software\Microsoft\Command Processor", 0,
                                     winreg.KEY_READ | winreg.KEY_WRITE)
            try:
                try:
                    old, _ = winreg.QueryValueEx(key, "AutoRun")
                except OSError:
                    old = None

                old_str = str(old).replace("\r", " ").replace("\n", " ").strip() if isinstance(old, str) else ""
                if not old_str:
                    new = loader
                elif macro_file.lower() in old_str.lower():
                    new = old_str
                else:
                    new = old_str + " & " + loader

                winreg.SetValueEx(key, "AutoRun", 0, winreg.REG_EXPAND_SZ, new)
            finally:
                winreg.CloseKey(key)
            sc_console.write_ok("preserved or updated the CMD AutoRun entry")
        except Exception as exc:
            sc_console.write_warn("the DOSKEY macro was created, but the CMD AutoRun entry could not be "
                       "updated (%s)." % exc)
            return False, "the CMD AutoRun entry could not be updated (%s)" % exc

    sc_console.write_info("open a new shell window to pick up the shortcut")
    return True, ""
def _oem_encoding():
    if sc_paths.IS_WINDOWS:
        try:
            cp = int(ctypes.windll.kernel32.GetOEMCP())
            if cp > 0:
                name = "cp%d" % cp
                codecs.lookup(name)
                return name
        except Exception:
            pass
        return "mbcs"
    return "utf-8"
def show_help():
    sc_console._emit(None, """strata-coder - OpenCode launch and setup utility

Usage:
  strata-coder.py [options]      (python strata-coder.py ... on any shell)
  scode [options] after the shortcut is set up

Options:
  -Help, --help, -h          Show this help.
  -Setup                     Interactive setup menu, then install and stop.
  -CheckOnly                 Show specs and installs; change nothing.
  -NoLaunch                  Set up and start the server without OpenCode.
  -NoOpencode                Same as leaving Start OpenCode unchecked in the
                             setup menu: OpenCode is never checked for or
                             installed, isolation is ignored, and instead of
                             opening OpenCode the run ends with a small
                             window that holds the server - its Close
                             button stops the server and ends the process.
   -StartOpencode             Force Start OpenCode on for this run, even when
                             setup.json has it unchecked.
   -MakeOffline               Build an offline installer bundle: a GUI window
                             (console menu with -NoGui) chooses which pieces to
                             pack - Strata, OpenCode, ripgrep and any models
                             found on this PC, all checked by default; items
                             not on this PC are downloaded instead. The output
                             folder holds one offline-bundle.zip (everything
                             except the models, which sit loose in a models
                             folder that stays even when empty) plus a
                             reconstruct.py that puts everything back at the
                             normal locations on a machine with no network.
   -Dest <path>               Bundle output folder for -MakeOffline (default:
                             Documents\\strata-offline-bundle).
   -Stop                      Stop the Strata server.
  -Status                    Live tokens/sec panel: a GUI window when the
                             machine can display one, otherwise refreshing
                             in place in this console (-NoGui forces it).
  -RotateApiKey              Generate a fresh API key now (when the server
                             uses one) and restart the rotation window; the
                             manual way to rotate "sooner, by order".
  -Tune [thorough|quick]     Tune the chosen model with Strata's auto-tuner
                             (defaults to thorough) even if already configured.
   -Update                    Update strata-coder itself (git pull for a
                              clone, release archive otherwise) plus Strata,
                              OpenCode, and ripgrep to newest releases.
  -Alias                     Add the scode shortcut. Pick the shell with
                             -AliasShell: auto (default), cmd, powershell,
                             bash, or zsh.
  -NoAlias                   Skip the scode-shortcut question in the -Setup
                             menu and leave the shortcut out.
  -NoGui                     Force the console setup menu instead of the GUI
                             window that -Setup opens when the machine can
                             display one.
   -Family qwen|swift|coder|unsloth|qwen4
                                Model family (qwen4 = Qwen4-35B-A3B).
   -Model <name>              Model variant, e.g. IQ3_S, IQ1_M, UD-IQ4_XS
                              or (family qwen4) Compact or GSQ-RCO-IQ3_S.
  -Context <tokens>          Context size; 0 = Strata recommendation.
  -Kv int8|k8v4|q4_0         KV cache quantization.
  -DataDir <path>            Model folder.
  -Port <port>               Server port, default 8080.
    -Isolation <mode>          How OpenCode is isolated: none, local (host web
                               block), docker / podman (container with no
                               internet), wsl (same container inside WSL 2,
                               no container engine). Applies to this
                               run; add -Setup to save it.
                               scode -Setup -Isolation none turns it off.
    -StrataIsolation <mode>    How the Strata server is isolated: none,
                               docker / podman (container with no internet),
                               wsl (separate container inside WSL 2, no
                               container engine). Applies to this run; add
                               -Setup to save it.""")
_COMPANION_MODS = {}
def load_companion(path, module_name, purpose):
    if module_name in _COMPANION_MODS:
        return _COMPANION_MODS[module_name]

    if sc_console._is_symlink_or_reparse(path) or not os.path.isfile(path):
        sc_console.fail("%s must sit next to strata-coder.py %s." % (os.path.basename(path), purpose),
             "Restore %s next to strata-coder.py and run again." % os.path.basename(path))

    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        sc_console.fail("could not load %s %s." % (os.path.basename(path), purpose),
             "Restore %s next to strata-coder.py and run again." % os.path.basename(path))

    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _COMPANION_MODS[module_name] = module

    return module
def load_setup():
    return load_companion(sc_paths.MENU_PATH, "strata_setup_menu", "to show the setup menu")
def load_status():
    return load_companion(sc_paths.STATUS_PATH, "strata_status_panel", "to show the status panel")
def _enable_dpi_awareness():
    if not sc_paths.IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
def is_available():
    try:
        import tkinter as tk
    except ImportError:
        return False

    _enable_dpi_awareness()

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
    except Exception:
        return False
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass

    return True
def spawn_detached_gui(script_path, env_vars=None, extra_args=None):
    raw_env = dict(os.environ)

    if env_vars:
        for k, v in env_vars.items():
            if k is not None and v is not None:
                raw_env[str(k)] = str(v)

    env = {
        str(k): str(v)
        for k, v in raw_env.items()
        if "\x00" not in str(k) and "=" not in str(k) and "\x00" not in str(v)
    }

    safe_args = [str(a).replace("\x00", "") for a in (extra_args or ())]

    options = {"env": env,
               "stdin": subprocess.DEVNULL,
               "stdout": subprocess.DEVNULL,
               "stderr": subprocess.DEVNULL,
               "close_fds": True}

    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        options["start_new_session"] = True

    subprocess.Popen([sys.executable, str(script_path).replace("\x00", "")] + safe_args, **options)
SESSION_HOLD_ENV = "STRATA_SESSION_HOLD"
def session_hold_gui():
    """The detached child of a run whose Start OpenCode switch is off: this process is
    attached to the small window instead of a terminal. Closing the window stops the
    Strata server so RAM/VRAM are freed; the parent command already finished."""
    try:
        payload = json.loads(os.environ.get(SESSION_HOLD_ENV) or "{}")
    except (ValueError, TypeError):
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    port = sc_util.get_int_setting(payload.get("port"), 0)
    if not (sc_data.PORT_MIN <= port <= sc_data.PORT_MAX):
        port = 0

    if port:
        sc_console.write_info("holding the Strata session on port %d" % port)

    try:
        try:
            import tkinter as tk
            from tkinter import ttk

            _enable_dpi_awareness()

            root = tk.Tk()
            root.title("Strata Coder")
            root.resizable(False, False)
            root.protocol("WM_DELETE_WINDOW", root.destroy)
            root.bind("<Escape>", lambda _event: root.destroy())

            body = ttk.Frame(root, padding=16)
            body.pack(fill="both", expand=True)

            header_font = ("Segoe UI", 11, "bold") if sc_paths.IS_WINDOWS else ("Sans", 11, "bold")
            code_font = ("Consolas", 10) if sc_paths.IS_WINDOWS else ("Monospace", 10)

            ttk.Label(body, text="Strata Server Running", font=header_font).pack(
                anchor="w", pady=(0, 6))

            if port:
                endpoint = "http://127.0.0.1:%d/v1" % port
                ttk.Label(body, text="OpenAI / Anthropic compatible API endpoint:").pack(anchor="w")
                ttk.Label(body, text=endpoint, font=code_font, foreground="#107c10").pack(
                    anchor="w", pady=(2, 6))
                ttk.Label(body, text="Click Close when finished to stop the server and free RAM/VRAM.",
                          foreground="#555555").pack(anchor="w", pady=(0, 12))
            else:
                endpoint = None
                ttk.Label(body, text="Strata is running.\nClick Close when finished to stop the server.").pack(
                    anchor="w", pady=(0, 12))

            btn_row = ttk.Frame(body)
            btn_row.pack(fill="x")

            if endpoint:
                copy_after = {"id": None}

                def _restore_copy_btn():
                    try:
                        if copy_btn.winfo_exists():
                            copy_btn.configure(text="Copy Endpoint")
                    except Exception:
                        pass

                def copy_endpoint():
                    try:
                        root.clipboard_clear()
                        root.clipboard_append(endpoint)
                        root.update_idletasks()
                        copy_btn.configure(text="Copied!")
                        if copy_after["id"] is not None:
                            try:
                                root.after_cancel(copy_after["id"])
                            except Exception:
                                pass
                        copy_after["id"] = root.after(1500, _restore_copy_btn)
                    except Exception:
                        pass

                copy_btn = ttk.Button(btn_row, text="Copy Endpoint", width=15, command=copy_endpoint)
                copy_btn.pack(side="left", padx=(0, 6))

            if os.path.isfile(sc_paths.STATUS_PATH):
                def open_status():
                    extra = [str(port)] if port else None
                    spawn_detached_gui(sc_paths.STATUS_PATH, {"STRATA_STATUS_GUI_CHILD": "1"}, extra)

                ttk.Button(btn_row, text="Open Status", width=13, command=open_status).pack(
                    side="left", padx=(0, 6))

            close_btn = ttk.Button(btn_row, text="Close", width=10, command=root.destroy)
            close_btn.pack(side="right")
            close_btn.focus_set()

            root.mainloop()
        except Exception as exc:
            sc_console.write_warn("the hold window failed (%s)" % exc)
    finally:
        sc_console.write_step("Closing the session window")

        if sc_sandbox.stop_strata_servers(port) == 0:
            sc_console.write_skip("no Strata server process was found")
def _interactive_available():
    try:
        return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
    except (ValueError, AttributeError, OSError):
        return False
def _encodable(text):
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        str(text).encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError, TypeError, AttributeError):
        return False
def _wait_for_key_ms(ms):
    """True when another key arrives within ms milliseconds. Used to buffer a run
    of digit keypresses into one menu number, so '17' reaches option 17 instead of
    selecting 7 and then 1."""
    if sc_paths.IS_WINDOWS:
        deadline = time.monotonic() + ms / 1000.0
        while time.monotonic() < deadline:
            if msvcrt.kbhit():
                return True
            time.sleep(0.02)
        return False
    try:
        fd = sys.stdin.fileno()
        return bool(select.select([fd], [], [], ms / 1000.0)[0])
    except (OSError, ValueError, AttributeError):
        return False


def _read_key():
    if sc_paths.IS_WINDOWS:
        try:
            ch = msvcrt.getwch()

            if ch in ("\x00", "\xe0"):
                ch = msvcrt.getwch()
                return {"H": "up", "P": "down", "K": "left", "M": "right",
                        "I": "pgup", "Q": "pgdn"}.get(ch)

            if ch in ("\r", "\n"):
                return "enter"

            if ch == "\x1b":
                return "esc"

            if ch == "\x03":
                return "intr"

            if ch in ("\x1a", "\x04"):
                return "eof"

            return ch
        except KeyboardInterrupt:
            return "intr"
        except (EOFError, OSError):
            return "eof"

    try:
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
    except (OSError, ValueError, AttributeError, termios.error):
        return "eof"

    try:
        tty.setcbreak(fd)
        raw = os.read(fd, 1)
        if not raw:
            return "eof"

        b0 = raw[0]
        extra = 0
        if (b0 & 0xE0) == 0xC0:
            extra = 1
        elif (b0 & 0xF0) == 0xE0:
            extra = 2
        elif (b0 & 0xF8) == 0xF0:
            extra = 3
        while extra > 0 and select.select([fd], [], [], 0.02)[0]:
            more = os.read(fd, 1)
            if not more:
                break
            raw += more
            extra -= 1

        ch = raw.decode("utf-8", "replace")

        if ch == "" or ch == "\x04":
            return "eof"

        if ch == "\x03":
            return "intr"

        if ch in ("\r", "\n"):
            return "enter"

        if ch == "\x1b":
            if not select.select([fd], [], [], 0.2)[0]:
                return "esc"

            head = os.read(fd, 1).decode("utf-8", "replace")
            if head in ("[", "O") and select.select([fd], [], [], 0.2)[0]:
                seq = ""
                for _ in range(8):
                    nxt = os.read(fd, 1).decode("utf-8", "replace")
                    if not nxt:
                        break
                    seq += nxt
                    if "@" <= nxt <= "~":
                        break
                    if not select.select([fd], [], [], 0.05)[0]:
                        break

                if seq in ("5~", "6~"):
                    return "pgup" if seq == "5~" else "pgdn"

                final = seq[-1:] if seq else ""
                if len(seq) == 1 or ";" in seq:
                    return {"A": "up", "B": "down", "C": "right", "D": "left",
                            "H": "pgup", "F": "pgdn"}.get(final)
            return None

        return ch
    except KeyboardInterrupt:
        return "intr"
    except OSError:
        return "eof"
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        except (OSError, termios.error):
            pass
def _interactive_choice(header, ordered, default_index, default_value, legend=None):
    if not ordered:
        return default_value

    menu = load_setup()
    arrows = "\u2191\u2193" if _encodable("\u2191\u2193") else "up/down"
    width = sc_console.box_width()
    inner = width - 2
    cursor = default_index if (default_index is not None and 0 <= default_index < len(ordered)) else 0
    footer = sc_console._clean_server_text(menu.PICK_HINT.replace("up/down", arrows))
    safe_header = sc_console._clean_server_text(header)
    result = default_value
    done = False
    drawn = 0
    pending_key = None

    print()

    while not done:
        rows = []

        for number, option in enumerate(ordered, 1):
            is_cursor = number - 1 == cursor
            star = "   * default" if number - 1 == default_index else ""
            prefix = " %d. " % number

            if is_cursor:
                prefix = ">" + prefix[1:]

            indent = " " * len(prefix)
            safe_label = sc_console._clean_server_text(option.get("label", ""))
            wrapped = sc_console._wrap(safe_label, inner - len(prefix) - len(star))
            color = option.get("color") if sc_console.COLOR_ON else None

            if is_cursor and sc_console.COLOR_ON:
                color = sc_console.BOLD + (color or sc_console.GREEN)

            rows.append((prefix + wrapped[0] + star, color))

            for line in wrapped[1:]:
                rows.append((indent + line, color))

        rows.append(None)

        for line in _legend_lines(legend):
            rows.append((sc_console._clean_server_text(line), sc_console.GRAY if sc_console.COLOR_ON else None))

        rows.append((footer, sc_console.GRAY if sc_console.COLOR_ON else None))

        block = "\033[K\n".join(sc_console.build_box(" " + safe_header, rows, width)) + "\033[K\n"

        if drawn:
            sys.stdout.write("\033[%dA" % drawn)

        sys.stdout.write(block)
        sys.stdout.flush()

        drawn = block.count("\n")

        if pending_key is not None:
            key = pending_key
            pending_key = None
        else:
            try:
                key = _read_key()
            except KeyboardInterrupt:
                key = "esc"

        if key == "up":
            cursor = (cursor - 1) % len(ordered)
        elif key == "down":
            cursor = (cursor + 1) % len(ordered)
        elif key == "pgup":
            cursor = (cursor - 5) % len(ordered)
        elif key == "pgdn":
            cursor = (cursor + 5) % len(ordered)
        elif key and key.isascii() and key.isdigit():
            # buffer the run of digit keypresses into one number: with 27 variants
            # a bare "7" after "1" would otherwise select 7 and then 1
            digits = key
            while len(digits) < 4 and _wait_for_key_ms(400):
                nxt = _read_key()
                if nxt and nxt.isascii() and nxt.isdigit():
                    digits += nxt
                else:
                    pending_key = nxt
                    break
            index = int(digits) - 1
            if 0 <= index < len(ordered):
                cursor = index
        elif key == "enter":
            result = ordered[cursor]["value"]
            picked_name = sc_console._clean_server_text(ordered[cursor].get("name") or str(result))
            footer = sc_console._clean_server_text(menu.PICKED_FMT % picked_name)
            done = True
        elif key in ("esc", "intr", "eof"):
            footer = sc_console._clean_server_text(menu.KEEP_DEFAULT)
            done = True

    return result
def _legend_lines(legend):
    return [] if not legend else (list(legend) if isinstance(legend, (list, tuple)) else [legend])
def prompt_choice(header, options, default_value, legend=None):
    if not options:
        return default_value

    menu = load_setup()
    ordered = select_ordered_default(options, default_value)
    default_index = next(
        (i for i, o in enumerate(ordered) if o["value"] == default_value), None)

    if _interactive_available():
        return _interactive_choice(header, ordered, default_index, default_value, legend)

    width = sc_console.box_width()
    inner = width - 2
    safe_header = sc_console._clean_server_text(header)

    rows = []

    for number, option in enumerate(ordered, 1):
        is_default = number - 1 == default_index
        star = "   * default" if is_default else ""
        prefix = " %d. " % number
        indent = " " * len(prefix)
        safe_label = sc_console._clean_server_text(option.get("label", ""))
        wrapped = sc_console._wrap(safe_label, inner - len(prefix) - len(star))
        color = option.get("color") if sc_console.COLOR_ON else None

        if is_default and sc_console.COLOR_ON:
            color = sc_console.BOLD + (color or sc_console.GREEN)

        rows.append((prefix + wrapped[0] + star, color))

        for line in wrapped[1:]:
            rows.append((indent + line, color))

        rows.append(("", None))

    if rows:
        rows.pop()
    rows.append(None)

    for line in _legend_lines(legend):
        rows.append((sc_console._clean_server_text(line), sc_console.GRAY if sc_console.COLOR_ON else None))

    rows.append((sc_console._clean_server_text(menu.TEXT_HINT), sc_console.GRAY if sc_console.COLOR_ON else None))

    print()
    print("\n".join(sc_console.build_box(" " + safe_header, rows, width)))

    default_hint = str(default_index + 1) if default_index is not None else sc_console._clean_server_text(default_value)

    while True:
        try:
            answer = input(menu.PICK_INPUT % (len(ordered), default_hint))
        except (EOFError, KeyboardInterrupt):
            answer = ""

        answer = answer.strip()

        if answer == "":
            break

        index = sc_util.get_int_setting(answer, 0)

        if 1 <= index <= len(ordered):
            return ordered[index - 1]["value"]

        by_name = next(
            (o for o in ordered if str(o.get("name", "")).lower() == answer.lower()), None)

        if by_name:
            return by_name["value"]

        sc_console.write_warn("Enter a number from 1 through %d, a name such as %s, or leave the field blank."
                   % (len(ordered), ordered[0].get("name", ordered[0]["value"])))

    return default_value
def select_ordered_default(options, default_value):
    if not options:
        return []
    default_option = next((o for o in options if o["value"] == default_value), None) or options[0]
    return [default_option] + [o for o in options if o["value"] != default_option["value"]]
def prompt_text(header, default):
    safe_header = sc_console._clean_server_text(header)
    safe_default = sc_console._clean_server_text(default)
    print()
    print("\n".join(sc_console.build_box(" " + safe_header, sc_console._default_rows(safe_default))))

    try:
        raw = input(load_setup().PATH_INPUT)
    except (EOFError, KeyboardInterrupt):
        return default
    return sc_console._clean_server_text(raw).strip()
def prompt_port(header, default_port):
    safe_header = sc_console._clean_server_text(header)
    while True:
        print()
        print("\n".join(sc_console.build_box(" " + safe_header,
                                             sc_console._default_rows(sc_console._clean_server_text(default_port)))))

        try:
            answer = input(load_setup().PORT_INPUT).strip()
        except (EOFError, KeyboardInterrupt):
            answer = ""

        if answer == "":
            return default_port

        number = sc_util.get_int_setting(answer, 0)

        if sc_data.PORT_MIN <= number <= sc_data.PORT_MAX:
            return number

        sc_console.write_warn("Enter a port number from %d through %d or leave the field blank."
                   % (sc_data.PORT_MIN, sc_data.PORT_MAX))
def prompt_yes_no(message, default):
    if _interactive_available():
        options = [{"value": True, "name": "yes", "label": "yes"},
                   {"value": False, "name": "no", "label": "no"}]

        return _interactive_choice(message, options, 0 if default else 1, default)

    yes_color = (sc_console.BOLD + sc_console.GREEN) if (default and sc_console.COLOR_ON) else None
    no_color = (sc_console.BOLD + sc_console.GREEN) if (not default and sc_console.COLOR_ON) else None
    safe_message = sc_console._clean_server_text(message)

    print()
    print("\n".join(sc_console.build_box(" " + safe_message, [
        ("  Y. yes", yes_color),
        ("  n. no", no_color),
    ])))

    default_answer = "y" if default else "n"

    try:
        answer = input(load_setup().YESNO_INPUT % default_answer)
    except (EOFError, KeyboardInterrupt):
        answer = ""

    if answer.strip() == "":
        return default

    return answer.strip().upper().startswith("Y")
def validate_folder(raw_path):
    """(abs_path, error) for a folder the user picked for models or a bundle.

    The failure this prevents: a folder that looks fine at typing time but cannot
    be written to only surfaces minutes later, mid-download. Checks: non-empty,
    no control characters, not an existing file, and writable - a path that does
    not exist yet needs its nearest existing ancestor to be writable so the
    folder can be created there."""
    text = str(raw_path or "").strip().strip('"')

    if not text:
        return None, "The folder cannot be empty."

    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return None, "The folder path cannot contain control characters."

    abs_path = os.path.abspath(os.path.expanduser(text))

    if os.path.isfile(abs_path):
        return None, "The path points to an existing file, not a folder:\n%s" % abs_path

    probe = abs_path
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)

    if probe and not os.access(probe, os.W_OK):
        return None, "The folder is not writable (nor is its nearest existing parent):\n%s" % probe

    return abs_path, None


def prompt_setup_params(spec, state):
    menu = load_setup()
    saved = sc_util.read_json(sc_paths.SETUP_PATH)

    default_data_dir = state["data_dir"] if state["data_dir_specified"] and state["data_dir"] \
        else sc_util.default_model_folder(saved)

    default_context = sc_util.get_int_setting((saved or {}).get("context"), 0)
    default_kv = str(saved.get("kv")) if saved and saved.get("kv") else "int8"
    default_isolation = sc_util.saved_isolation(saved)
    default_strata_isolation = sc_util.saved_strata_isolation(saved)

    default_port = sc_util.saved_setup_port(saved)

    if state["context_specified"]:
        default_context = state["context"]

    if state["kv_specified"]:
        default_kv = state["kv"]

    if state["port_specified"]:
        default_port = state["port"]

    vram_mib = sc_system.spec_vram_mib(spec)

    if state["family"] or state["model"]:
        requested = sc_system.get_candidates(state["family"], state["model"])
        selected = sc_system.pick_best_variant(requested, spec["ram_gb"], vram_mib) or (requested[0] if requested else None)
    else:
        selected = sc_system.pick_variant_default("", "", saved, spec["ram_gb"], vram_mib)

    if not selected:
        selected = sc_system.pick_best_variant(sc_data.VARIANTS, spec["ram_gb"], vram_mib)

    if not selected:
        sc_console.fail("this PC does not have enough RAM for any configured Strata model variant.")

    sc_console.write_step(menu.STEP_TEXT)

    if not (state["family"] or state["model"]):
        variant_rows = sorted(sc_data.VARIANTS, key=lambda v: -v["quality"])
        fitting = [v for v in variant_rows
                   if spec["ram_gb"] >= v["min_ram_gb"] and v.get("speed_tok_s")
                   and not (vram_mib and v.get("min_vram_mib") and vram_mib < v["min_vram_mib"])]
        fastest_variant = max(fitting, key=lambda v: v["speed_tok_s"]) if fitting else None
        star = "\u2605" if _encodable("\u2605") else "*"
        fastest_icon = "\u26a1" if _encodable("\u26a1") else ">>"
        present_icon = "\U0001f4c4" if _encodable("\U0001f4c4") else "[local]"
        variant_options = []

        for v in variant_rows:
            grade, _note = sc_system.grade_variant(v, spec["ram_gb"], vram_mib)
            present = sc_system.variant_present(v, default_data_dir, saved)
            variant_options.append({
                "value": v,
                "name": v["model"],
                "label": menu.variant_label(v, grade, v is fastest_variant, star, fastest_icon,
                                            present=present, present_icon=present_icon),
                "color": sc_console.GRADE_COLORS[grade] if sc_console.COLOR_ON else None,
            })

        selected = prompt_choice(menu.QUESTIONS["variant"], variant_options, selected,
                                 menu.grade_legend(star, fastest_icon, present_icon=present_icon))

    selected_data_dir = default_data_dir

    if not state["data_dir_specified"]:
        while True:
            answer = prompt_text(menu.QUESTIONS["dataDir"], default_data_dir)
            if answer.strip() == "":
                break
            candidate_dir, folder_error = validate_folder(answer)
            if folder_error:
                sc_console.write_warn(folder_error)
                continue
            selected_data_dir = candidate_dir
            break

    selected_context = default_context

    if not state["context_specified"]:
        selected_context = prompt_choice(
            menu.QUESTIONS["context"],
            menu.context_options(sc_data.variant_trained_context(selected)),
            default_context)

    selected_kv = default_kv

    if not state["kv_specified"]:
        selected_kv = prompt_choice(menu.QUESTIONS["kv"], menu.kv_options(), default_kv)

    selected_port = default_port

    if not state["port_specified"]:
        selected_port = prompt_port(menu.QUESTIONS["port"], default_port)

    default_start_opencode = (saved or {}).get("startOpencode")

    if default_start_opencode is None:
        default_start_opencode = True

    if state["opencode_specified"]:
        selected_start_opencode = not state["no_opencode"]
    else:
        selected_start_opencode = prompt_yes_no(menu.QUESTIONS["startOpencode"],
                                                default_start_opencode)

    selected_isolation = default_isolation

    if state["isolation_specified"]:
        selected_isolation = state["isolation"]
    elif selected_start_opencode:
        selected_isolation = prompt_choice(menu.QUESTIONS["isolation"],
                                           menu.isolation_options(), default_isolation)

    # with Start OpenCode off the isolation choice is ignored at run time, so the
    # previously saved choice is kept instead of being clobbered with "none" -
    # re-enabling OpenCode later must not silently drop the Docker/WSL selection

    if selected_isolation == "wsl" and not sc_paths.IS_WINDOWS:
        sc_console.fail("the WSL isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: -Isolation docker or podman")

    selected_strata_isolation = default_strata_isolation

    if state.get("strata_isolation_specified"):
        selected_strata_isolation = state["strata_isolation"]
    else:
        selected_strata_isolation = prompt_choice(menu.QUESTIONS["strataIsolation"],
                                                  menu.strata_isolation_options(),
                                                  default_strata_isolation)

    if selected_strata_isolation == "wsl" and not sc_paths.IS_WINDOWS:
        sc_console.fail("the WSL Strata isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: -StrataIsolation docker or podman")

    calling_shell = get_calling_shell()

    if state["no_alias"]:
        add_alias = False
    else:
        add_alias = prompt_yes_no(menu.QUESTIONS["alias"] % calling_shell, True)

    config = {
        "family": selected["family"],
        "model": selected["model"],
        "context": selected_context,
        "kv": selected_kv,
        "dataDir": selected_data_dir,
        "port": selected_port,
        "isolation": selected_isolation,
        "strataIsolation": selected_strata_isolation,
        "startOpencode": selected_start_opencode,
    }

    os.makedirs(sc_paths.APP_DIR, exist_ok=True)
    sc_util.write_text_file(sc_paths.SETUP_PATH, json.dumps(config, indent=2))
    sc_console.write_ok("setup saved to " + sc_paths.SETUP_PATH)

    if add_alias:
        alias_ok, alias_reason = install_scode_alias(calling_shell)
        if not alias_ok:
            sc_console.write_warn("the scode shortcut was not added: %s" % alias_reason)

    return config
