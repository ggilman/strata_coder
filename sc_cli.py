# the interactive face of strata-coder: prompts, menus, aliases, and the
# detached-GUI glue

import ctypes
import importlib
import json
import os
import re
import shlex
import subprocess
import sys
import sys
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
    import fcntl
    import select
    import termios
    import tty

def get_calling_shell():
    if os.environ.get("MSYSTEM"):
        return "bash"

    if not sc_paths.IS_WINDOWS:
        wanted = ("bash", "zsh", "sh", "dash", "ksh", "fish")
        pid = os.getpid()
        for _ in range(6):
            try:
                with open("/proc/%d/stat" % pid) as handle:
                    fields = handle.read().rsplit(") ", 1)[1].split()
                ppid = int(fields[1])
                with open("/proc/%d/comm" % pid) as handle:
                    name = handle.read().strip().lower().lstrip("-")
                if name in wanted:
                    return "zsh" if name == "zsh" else "bash"
                if ppid <= 1 or ppid == pid:
                    break
                pid = ppid
            except (OSError, IndexError, ValueError):
                break

        shell = os.path.basename(os.environ.get("SHELL") or "")
        if shell in wanted:
            return "zsh" if shell == "zsh" else "bash"
        return "bash"

    try:
        pid = os.getpid()
        for _ in range(6):
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "(Get-CimInstance Win32_Process -Filter \"ProcessId = %d\") | "
                 "ForEach-Object { $_.Name + \"`t\" + $_.ParentProcessId }" % pid],
                capture_output=True, text=True, errors="replace",
            )
            line = (proc.stdout or "").strip()
            if not line:
                break
            parts = line.split("\t")
            name = parts[0].strip().lower()
            if name in ("bash.exe", "sh.exe"):
                return "bash"
            if name == "cmd.exe":
                return "cmd"
            if name in ("powershell.exe", "pwsh.exe") and pid != os.getpid():
                return "powershell"
            if len(parts) < 2 or not parts[1].strip().isdigit():
                break
            pid = int(parts[1])
    except Exception:
        pass

    return "cmd"
def _bash_block():
    python_cmd = sys.executable
    if sc_paths.IS_WINDOWS:
        python_cmd = python_cmd.replace("\\", "/")

    printf_off = "".join(seq.replace("\x1b", "\\033") for seq in sc_console.mouse_off_sequences())

    lines = [
        "# BEGIN strata-coder scode",
        "SCODE_PY=%s" % shlex.quote(python_cmd),
        "SCODE_CMD=%s" % shlex.quote(sc_paths.SCRIPT_PATH.replace("\\", "/") if sc_paths.IS_WINDOWS else sc_paths.SCRIPT_PATH),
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
    return "'" + str(value).replace("'", "''") + "'"
def _strip_legacy_block(path, begin, end):
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return
    pattern = r"(?ms)^[ \t]*" + re.escape(begin) + r".*?^[ \t]*" + re.escape(end) + r"[ \t]*\r?\n?"
    new_text = re.sub(pattern, "", text)
    if new_text != text:
        sc_util.write_text_file(path, new_text)
def install_scode_alias(shell):
    sc_console.write_info("adding the scode shortcut to " + shell)

    if shell in ("bash", "zsh"):
        home = os.environ.get("HOME") or os.path.expanduser("~")

        if shell == "bash":
            profile_file = os.path.join(home, ".bash_profile" if sc_paths.IS_WINDOWS else ".bashrc")
        else:
            profile_file = os.path.join(home, ".zshrc")

        begin = "# BEGIN strata-coder scode"
        end = "# END strata-coder scode"

        _strip_legacy_block(profile_file, "# BEGIN strata-coder s2code", "# END strata-coder s2code")
        sc_util.update_profile_block(profile_file, begin, end, _bash_block(), r"^[ \t]*alias (scode|s2code)=.*\r?\n?")
        sc_console.write_ok("updated the scode function in " + profile_file)
    elif shell == "powershell":
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "$PROFILE.CurrentUserCurrentHost"],
                capture_output=True, text=True, errors="replace",
            )
            profile_file = (proc.stdout or "").strip()
        except Exception:
            profile_file = ""

        if not profile_file:
            sc_console.fail("could not locate the PowerShell profile to add scode.")

        begin = "# >>> strata-coder scode >>>"
        end = "# <<< strata-coder scode <<<"
        block = "\n".join([
            begin,
            "function scode { & %s %s @args }" % (_ps_quote(sys.executable), _ps_quote(sc_paths.SCRIPT_PATH)),
            end,
        ])

        _strip_legacy_block(profile_file, "# >>> strata-coder s2code >>>", "# <<< strata-coder s2code <<<")
        sc_util.update_profile_block(profile_file, begin, end, block)
        sc_console.write_ok("updated the scode function in " + profile_file)
    elif shell == "cmd":
        user_profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        macro_dir = os.path.join(user_profile, "bin")
        macro_file = os.path.join(macro_dir, "cmd_macros.doskey")

        if '"' in sys.executable or '"' in sc_paths.SCRIPT_PATH or '"' in macro_file:
            sc_console.write_warn("the scode shortcut for cmd was skipped: a path contains a \" character, "
                       "which DOSKEY macros cannot hold")
            return

        os.makedirs(macro_dir, exist_ok=True)

        lines = []
        if os.path.isfile(macro_file):
            try:
                with open(macro_file, "r", encoding=_oem_encoding(), errors="replace") as handle:
                    lines = [ln for ln in handle.read().splitlines()
                             if not re.match(r"^\s*(scode|s2code)=", ln)]
            except OSError:
                pass

        lines.append('scode="%s" "%s" $*' % (sys.executable, sc_paths.SCRIPT_PATH))

        with open(macro_file, "w", encoding=_oem_encoding(), newline="") as handle:
            handle.write("\r\n".join(lines) + "\r\n")
        sc_console.write_ok("updated the DOSKEY macro: " + macro_file)

        loader = 'doskey /macrofile="%s"' % macro_file
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Command Processor", 0,
                                 winreg.KEY_READ | winreg.KEY_WRITE)
            try:
                try:
                    old, _ = winreg.QueryValueEx(key, "AutoRun")
                except OSError:
                    old = None

                if old is None or not str(old).strip():
                    new = loader
                elif macro_file.lower() in str(old).lower():
                    new = old
                else:
                    new = str(old) + " & " + loader

                winreg.SetValueEx(key, "AutoRun", 0, winreg.REG_EXPAND_SZ, new)
            finally:
                winreg.CloseKey(key)
            sc_console.write_ok("preserved or updated the CMD AutoRun entry")
        except Exception as exc:
            sc_console.write_warn("the DOSKEY macro was created, but the CMD AutoRun entry could not be "
                       "updated (%s)." % exc)
    else:
        sc_console.fail("unknown alias target '%s'" % shell, "Valid targets: cmd, powershell, bash, zsh.")

    sc_console.write_info("open a new shell window to pick up the shortcut")
def _oem_encoding():
    try:
        cp = ctypes.windll.kernel32.GetOEMCP()
        return "cp%d" % cp
    except Exception:
        return "ascii"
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
                             Saved for later runs, like the menu's box.
   -StartOpencode             Turn Start OpenCode back on (saved).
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
  -Tune [thorough|quick]     Tune the chosen model with Strata's auto-tuner
                             (defaults to thorough) even if already configured.
  -Update                    Update Strata, OpenCode, and ripgrep to the
                             newest releases pinned in pins.json.
  -Verify                    Hash every model file again before the server
                             starts (otherwise only files whose size or
                             modified time changed are hashed) and stop on
                             any mismatch with the SHA-256 in state.json.
  -ApiKey on|off             Require an API key on the server's /v1 API
                             (saved; off by default). The key is generated
                             into <app dir>\\api-key, readable by this user
                             only, and reaches the server through
                             STRATA_API_KEY. A server that listens beyond
                             this PC always requires it.
  -NoNetwork on|off          The high-side switch (saved): no GitHub,
                             update feed, Hugging Face or container
                             registry calls at all. Everything must already
                             be on the PC or come from an offline bundle;
                             STRATA_ALLOW_UNPINNED=1 is refused.
                             STRATA_CODER_NO_NETWORK=1 turns it on too.
  -ModelSource <url|folder>  Where Strata's setup takes model weights
                             (saved): an https:// mirror of Hugging Face
                             (HF_ENDPOINT; reachable even with -NoNetwork)
                             or a folder of approved GGUF files
                             (--gguf-dir). "none" goes back to Hugging Face.
  -RequestLog on|off         The metadata-only request log (saved; on by
                             default): logs\\requests.jsonl gets each
                             finished request's time, model, client,
                             token counts, duration and status - never a
                             prompt or an answer.
  -KeepConversationSpill on|off
                             Keep the engine's parked conversations
                             (<model folder>\\conversation-spill, derived
                             from prompts) between sessions (saved; off by
                             default: emptied when the server starts/stops).
  -PinHash <path>            Print the values pins.json needs: a file's
                             SHA-256, and for an archive or folder the
                             digest of its files (the Strata source pin).
  -SandboxBind <address>     With OpenCode in a Docker/Podman container and
                             Strata on the host, listen on this address
                             (saved) instead of 0.0.0.0, e.g. the container
                             bridge's gateway, so the port is not on the
                             LAN. "default" goes back to 0.0.0.0. Either
                             way the API key is required.
  -Alias                     Add the scode shortcut. Pick the shell with
                             -AliasShell: auto (default), cmd, powershell,
                             bash, or zsh.
  -NoAlias                   Skip the scode-shortcut question in the -Setup
                             menu and leave the shortcut out.
  -NoGui                     Force the console setup menu instead of the GUI
                             window that -Setup opens when the machine can
                             display one.
  -Family qwen|swift|coder|unsloth
                               Model family.
  -Model <name>              Model variant, e.g. IQ3_S, IQ1_M or UD-IQ4_XS.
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

    if not os.path.exists(path):
        sc_console.fail("%s must sit next to strata-coder.py %s." % (os.path.basename(path), purpose),
             "Restore %s next to strata-coder.py and run again." % os.path.basename(path))

    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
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

    try:
        root = tk.Tk()
    except Exception:
        return False

    try:
        root.destroy()
    except Exception:
        pass

    return True
def spawn_detached_gui(script_path, env_vars=None, extra_args=None):
    env = dict(os.environ)

    if env_vars:
        env.update(env_vars)

    options = {"env": env,
               "stdin": subprocess.DEVNULL,
               "stdout": subprocess.DEVNULL,
               "stderr": subprocess.DEVNULL}

    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        options["start_new_session"] = True

    subprocess.Popen([sys.executable, script_path] + list(extra_args or ()), **options)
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

    if port:
        sc_console.write_info("holding the Strata session on port %d" % port)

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
                    copy_after["id"] = root.after(
                        1500, lambda: copy_btn.configure(text="Copy Endpoint"))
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

    sc_console.write_step("Closing the session window")

    if sc_sandbox.stop_strata_servers(port) == 0:
        sc_console.write_skip("no Strata server process was found")

    sc_util.clear_conversation_spill((sc_util.read_json(sc_paths.STATE_PATH) or {}).get("DataDir"))
def _interactive_available():
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (ValueError, AttributeError):
        return False
def _encodable(text):
    try:
        text.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False
def _read_key():
    if sc_paths.IS_WINDOWS:
        try:
            ch = msvcrt.getwch()

            if ch in ("\x00", "\xe0"):
                ch = msvcrt.getwch()
                return {"H": "up", "P": "down", "K": "left", "M": "right",
                        "I": "pgup", "Q": "pgdn"}.get(ch)

            if ch == "\r":
                return "enter"

            if ch == "\x1b":
                return "esc"

            if ch == "\x03":
                return "intr"

            if ch == "\x1a":
                return "eof"

            return ch
        except KeyboardInterrupt:
            return "intr"

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)

    try:
        tty.setcbreak(fd)
        raw = os.read(fd, 1)
        ch = raw.decode("utf-8", "replace") if raw else ""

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
            tail = ""
            if head in ("[", "O") and select.select([fd], [], [], 0.2)[0]:
                tail = os.read(fd, 1).decode("utf-8", "replace")
                if tail in ("5", "6") and select.select([fd], [], [], 0.05)[0]:
                    tilde = os.read(fd, 1).decode("utf-8", "replace")
                    if tilde == "~":
                        return "pgup" if tail == "5" else "pgdn"

            return {"A": "up", "B": "down", "C": "right", "D": "left",
                    "H": "pgup", "F": "pgdn"}.get(tail)

        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
def _interactive_choice(header, ordered, default_index, default_value, legend=None):
    menu = load_setup()
    arrows = "\u2191\u2193" if _encodable("\u2191\u2193") else "up/down"
    width = sc_console.box_width()
    inner = width - 2
    cursor = default_index if default_index is not None else 0
    footer = menu.PICK_HINT.replace("up/down", arrows)
    result = default_value
    done = False
    drawn = 0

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
            wrapped = sc_console._wrap(option["label"], inner - len(prefix) - len(star))
            color = option.get("color") if sc_console.COLOR_ON else None

            if is_cursor and sc_console.COLOR_ON:
                color = sc_console.BOLD + (color or sc_console.GREEN)

            rows.append((prefix + wrapped[0] + star, color))

            for line in wrapped[1:]:
                rows.append((indent + line, color))

        rows.append(None)

        for line in _legend_lines(legend):
            rows.append((line, sc_console.GRAY if sc_console.COLOR_ON else None))

        rows.append((footer, sc_console.GRAY if sc_console.COLOR_ON else None))

        block = "\033[K\n".join(sc_console.build_box(" " + header, rows, width)) + "\033[K\n"

        if drawn:
            sys.stdout.write("\033[%dA" % drawn)

        sys.stdout.write(block)
        sys.stdout.flush()

        drawn = block.count("\n")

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
        elif key and key.isdigit() and 1 <= int(key) <= len(ordered):
            cursor = int(key) - 1
        elif key == "enter":
            result = ordered[cursor]["value"]
            footer = menu.PICKED_FMT % (ordered[cursor].get("name") or str(result))
            done = True
        elif key in ("esc", "intr", "eof"):
            footer = menu.KEEP_DEFAULT
            done = True

    return result
def _legend_lines(legend):
    return [] if not legend else (list(legend) if isinstance(legend, (list, tuple)) else [legend])
def prompt_choice(header, options, default_value, legend=None):
    menu = load_setup()
    ordered = select_ordered_default(options, default_value)
    default_index = next(
        (i for i, o in enumerate(ordered) if o["value"] == default_value), None)

    if _interactive_available():
        return _interactive_choice(header, ordered, default_index, default_value, legend)

    width = sc_console.box_width()
    inner = width - 2

    rows = []

    for number, option in enumerate(ordered, 1):
        is_default = number - 1 == default_index
        star = "   * default" if is_default else ""
        prefix = " %d. " % number
        indent = " " * len(prefix)
        wrapped = sc_console._wrap(option["label"], inner - len(prefix) - len(star))
        color = option.get("color") if sc_console.COLOR_ON else None

        if is_default and sc_console.COLOR_ON:
            color = sc_console.BOLD + (color or sc_console.GREEN)

        rows.append((prefix + wrapped[0] + star, color))

        for line in wrapped[1:]:
            rows.append((indent + line, color))

        rows.append(("", None))

    rows.pop()
    rows.append(None)

    for line in _legend_lines(legend):
        rows.append((line, sc_console.GRAY if sc_console.COLOR_ON else None))

    rows.append((menu.TEXT_HINT, sc_console.GRAY if sc_console.COLOR_ON else None))

    print()
    print("\n".join(sc_console.build_box(" " + header, rows, width)))

    default_hint = str(default_index + 1) if default_index is not None else str(default_value)

    while True:
        try:
            answer = input(menu.PICK_INPUT % (len(ordered), default_hint))
        except EOFError:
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
    default_option = next((o for o in options if o["value"] == default_value), None) or options[0]
    return [default_option] + [o for o in options if o["value"] != default_option["value"]]
def prompt_text(header, default):
    print()
    print("\n".join(sc_console.build_box(" " + header, sc_console._default_rows(default))))

    try:
        return input(load_setup().PATH_INPUT).strip()
    except EOFError:
        return default
def prompt_port(header, default_port):
    while True:
        print()
        print("\n".join(sc_console.build_box(" " + header, sc_console._default_rows(str(default_port)))))

        try:
            answer = input(load_setup().PORT_INPUT).strip()
        except EOFError:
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

    print()
    print("\n".join(sc_console.build_box(" " + message, [
        ("  Y. yes", yes_color),
        ("  n. no", no_color),
    ])))

    default_answer = "y" if default else "n"

    try:
        answer = input(load_setup().YESNO_INPUT % default_answer)
    except EOFError:
        answer = ""

    if answer.strip() == "":
        return default

    return answer.strip().upper() == "Y"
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

    if state["family"] or state["model"]:
        requested = sc_system.get_candidates(state["family"], state["model"])
        selected = sc_system.pick_best_variant(requested, spec["ram_gb"]) or (requested[0] if requested else None)
    else:
        selected = sc_system.pick_variant_default("", "", saved, spec["ram_gb"])

    if not selected:
        selected = sc_system.pick_best_variant(sc_data.VARIANTS, spec["ram_gb"])

    if not selected:
        sc_console.fail("this PC does not have enough RAM for any configured Strata model variant.")

    sc_console.write_step(menu.STEP_TEXT)

    if not (state["family"] or state["model"]):
        variant_rows = sorted(sc_data.VARIANTS, key=lambda v: -v["quality"])
        fitting = [v for v in variant_rows
                   if spec["ram_gb"] >= v["min_ram_gb"] and v.get("speed_tok_s")]
        fastest_variant = max(fitting, key=lambda v: v["speed_tok_s"]) if fitting else None
        star = "\u2605" if _encodable("\u2605") else "*"
        fastest_icon = "\u26a1" if _encodable("\u26a1") else ">>"
        present_icon = "\U0001f4c4" if _encodable("\U0001f4c4") else "[local]"
        variant_options = []

        for v in variant_rows:
            grade, _note = sc_system.grade_variant(v, spec["ram_gb"])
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
        answer = prompt_text(menu.QUESTIONS["dataDir"], default_data_dir)

        if answer.strip() != "":
            selected_data_dir = os.path.abspath(os.path.expanduser(answer.strip()))

    selected_context = default_context

    if not state["context_specified"]:
        selected_context = prompt_choice(menu.QUESTIONS["context"], menu.context_options(),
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

    if not selected_start_opencode:
        selected_isolation = "none"
    elif state["isolation_specified"]:
        selected_isolation = state["isolation"]
    else:
        selected_isolation = prompt_choice(menu.QUESTIONS["isolation"],
                                           menu.isolation_options(), default_isolation)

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

    # settings the setup questions do not ask about survive a new setup
    for key in sc_paths.PRESERVED_SETUP_KEYS:
        if isinstance(saved, dict) and key in saved and key not in config:
            config[key] = saved[key]

    os.makedirs(sc_paths.APP_DIR, exist_ok=True)
    sc_util.write_text_file(sc_paths.SETUP_PATH, json.dumps(config, indent=2))
    sc_console.write_ok("setup saved to " + sc_paths.SETUP_PATH)

    if add_alias:
        install_scode_alias(calling_shell)

    return config
