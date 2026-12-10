# console output, colors, box drawing, run transcript, and setup-lock
# helpers for strata-coder. Import side effects match the entry point's
# old inline behavior (virtual-terminal probe + COLOR_ON at import).

import ctypes
import errno
import os
import shutil
import sys
import time

import sc_paths

IS_WINDOWS = sc_paths.IS_WINDOWS

if IS_WINDOWS:
    import msvcrt
else:
    import fcntl

_UNSAFE_UNICODE_CONTROL = frozenset({
    "\u061c", "\u200e", "\u200f",
    "\u2028", "\u2029",
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
})

def _valid_win_handle(handle):
    if handle in (None, 0, -1):
        return False
    invalid = ctypes.c_void_p(-1).value
    return handle != invalid and handle != 0xFFFFFFFF

def _enable_virt_terminal():
    if not IS_WINDOWS:
        return True
    try:
        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        if not _valid_win_handle(handle):
            return False
        mode = ctypes.c_uint32()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(handle, ctypes.c_uint32(mode.value | 0x0004))
            return True
    except Exception:
        pass
    return False

COLOR_ON = sys.stdout.isatty() and (not IS_WINDOWS or _enable_virt_terminal())

RESET, CYAN, GREEN, GRAY, YELLOW, RED, DARKGRAY = (
    "\033[0m", "\033[36m", "\033[32m", "\033[37m", "\033[33m", "\033[31m", "\033[90m",
)

GRADE_COLORS = {"green": GREEN, "yellow": YELLOW, "red": RED}

TRANSCRIPT = None

TRANSCRIPT_PATH = None

SETUP_LOCK = None

def sanitize_text(value, max_len=None, keep_ws=False):
    """The one control-character filter for text that did not originate here - server
    log tails, downloaded setup output, external tool errors, model names - so it
    cannot drive the terminal or file it is printed into. Drops C0/C1 controls,
    ANSI/OSC escape leads and bidi/implicit-direction overrides. keep_ws retains
    newlines and tabs; max_len truncates after filtering."""
    if value is None:
        return ""
    kept = []
    for ch in str(value):
        if ch in ("\n", "\t") and keep_ws:
            kept.append(ch)
        elif (ch >= " "
                and not ("\x7f" <= ch <= "\x9f")
                and ch not in _UNSAFE_UNICODE_CONTROL):
            kept.append(ch)
    text = "".join(kept)
    if max_len is not None and max_len > 0 and len(text) > max_len:
        return text[:max_len]
    return text


def _console_safe(text):
    """drop control characters (ANSI/OSC escapes and bidi overrides in particular) from text
    that did not originate here - server log tails, downloaded setup output, external tool
    errors - so it cannot drive the terminal it is printed into"""
    return sanitize_text(text, keep_ws=True)

def _write_stdout_safe(line):
    try:
        sys.stdout.write(line)
        sys.stdout.flush()
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        safe_line = line.encode(enc, errors="replace").decode(enc, errors="replace")
        try:
            sys.stdout.write(safe_line)
            sys.stdout.flush()
        except OSError:
            pass
    except OSError:
        pass

def _emit(color, text=""):
    text = _console_safe(text)
    if color and COLOR_ON:
        _write_stdout_safe(color + text + RESET + "\n")
    else:
        _write_stdout_safe(text + "\n")
    if TRANSCRIPT:
        try:
            TRANSCRIPT.write(text + "\n")
            TRANSCRIPT.flush()
        except (OSError, ValueError):
            pass

def write_step(message):
    _emit(None, "")
    _emit(CYAN, "==> " + str(message))

def write_ok(message):
    _emit(GREEN, "    ok    " + str(message))

def write_info(message):
    _emit(None, "          " + str(message))

def write_skip(message):
    _emit(GRAY, "    skip  " + str(message))

def write_warn(message):
    _emit(YELLOW, "    warn  " + str(message))

def fail(message, hint=None):
    try:
        _emit(None, "")
        _emit(RED, "STOPPED: " + str(message))
        if hint:
            _emit(RED, "         " + str(hint))
        if TRANSCRIPT_PATH:
            _emit(DARKGRAY, "         Log: " + str(TRANSCRIPT_PATH))
    finally:
        close_session_resources()
    sys.exit(1)

def _clean_server_text(value):
    """strip control characters (ANSI escapes and bidi overrides in particular) from text a
    server returned before it reaches the terminal"""
    return sanitize_text(value)

def close_session_resources():
    global SETUP_LOCK, TRANSCRIPT, TRANSCRIPT_PATH

    if SETUP_LOCK:
        try:
            unlock_file(SETUP_LOCK)
        except Exception:
            pass
        SETUP_LOCK = None

    if TRANSCRIPT:
        try:
            TRANSCRIPT.close()
        except Exception:
            pass
        TRANSCRIPT = None

def _is_symlink_or_reparse(path):
    if not path:
        return True
    if os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
        if getattr(st, "st_reparse_tag", 0) != 0:
            return True
    except OSError:
        pass
    return False

def _open_lock_handle(path):
    if not path or _is_symlink_or_reparse(path):
        raise OSError("refusing to open invalid or symlink lock file: %s" % path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
        if _is_symlink_or_reparse(parent):
            raise OSError("refusing to open lock file in symlink directory: %s" % parent)
    if _is_symlink_or_reparse(path):
        raise OSError("refusing to open symlink lock file: %s" % path)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if _is_symlink_or_reparse(path):
            raise OSError("refusing to open symlink lock file: %s" % path)
        if hasattr(os, "set_inheritable"):
            os.set_inheritable(fd, False)
        return os.fdopen(fd, "r+", encoding="utf-8")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise

def _record_lock_owner(handle):
    try:
        fd = handle.fileno()
        os.lseek(fd, 0, os.SEEK_SET)
        handle.seek(0)
        handle.write("%d\n" % os.getpid())
        handle.truncate()
        handle.flush()
        os.lseek(fd, 0, os.SEEK_SET)
        handle.seek(0)
    except OSError:
        pass

def lock_file(path):
    handle = _open_lock_handle(path)
    try:
        fd = handle.fileno()
        if IS_WINDOWS:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _record_lock_owner(handle)
    except BaseException:
        try:
            handle.close()
        except Exception:
            pass
        raise
    return handle

def _announce_lock_wait(path):
    """Name the lock holder once when a blocking wait starts: a silent wait with
    no output looks like a hung terminal, and the holder's PID tells the user
    which run (or stuck run) they are waiting for."""
    holder = ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            first = handle.readline().strip()
            if first.isdigit():
                holder = " (PID %s)" % first
    except OSError:
        pass
    _emit(None, "waiting for the other strata-coder process%s to finish" % holder)


def lock_file_blocking(path):
    handle = _open_lock_handle(path)
    try:
        fd = handle.fileno()
        announced = False
        if IS_WINDOWS:
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EDEADLK, errno.EAGAIN, None) and \
                            getattr(exc, "winerror", None) not in (33, 36):
                        raise
                    if not announced:
                        announced = True
                        _announce_lock_wait(path)
                    time.sleep(1)
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                if not announced:
                    announced = True
                    _announce_lock_wait(path)
                fcntl.flock(fd, fcntl.LOCK_EX)
        _record_lock_owner(handle)
    except BaseException:
        try:
            handle.close()
        except Exception:
            pass
        raise
    return handle

def unlock_file(handle):
    if handle is None or getattr(handle, "closed", False):
        return
    try:
        fd = handle.fileno()
        if IS_WINDOWS:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
    except (OSError, ValueError):
        pass
    finally:
        try:
            handle.close()
        except Exception:
            pass

def mouse_off_sequences():
    esc = "\x1b"
    return [
        esc + "[?1000l", esc + "[?1002l", esc + "[?1003l", esc + "[?1004l",
        esc + "[?1005l", esc + "[?1006l", esc + "[?1015l", esc + "[?2004l",
    ]

def reset_terminal_mouse():
    payload = "".join(mouse_off_sequences())
    try:
        sys.stdout.buffer.write(payload.encode("ascii"))
        sys.stdout.buffer.flush()
    except Exception:
        pass

    if IS_WINDOWS:
        try:
            kernel32 = ctypes.windll.kernel32
            stdin_handle = kernel32.GetStdHandle(-10)
            if _valid_win_handle(stdin_handle):
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(stdin_handle, ctypes.byref(mode)):
                    clear = 0x0010 | 0x0200
                    kernel32.SetConsoleMode(stdin_handle, ctypes.c_uint32(mode.value & ~clear))
        except Exception:
            pass

BOLD = "\033[1m"

BOX_UNI = {"tl": "\u250c", "tr": "\u2510", "bl": "\u2514", "br": "\u2518",
           "h": "\u2500", "v": "\u2502", "lr": "\u251c", "rr": "\u2524"}

BOX_ASC = {"tl": "+", "tr": "+", "bl": "+", "br": "+",
           "h": "-", "v": "|", "lr": "|", "rr": "|"}

def box_glyphs():
    try:
        "".join(BOX_UNI.values()).encode(sys.stdout.encoding or "ascii")
        return BOX_UNI
    except (UnicodeEncodeError, LookupError):
        return BOX_ASC

def box_width():
    try:
        columns = shutil.get_terminal_size().columns
    except Exception:
        columns = 80

    return max(50, min(78, columns - 2))

def _pad(text, width):
    text = _clean_server_text(text)
    width = max(0, int(width or 0))
    if len(text) > width:
        return text[:width]

    return text + " " * (width - len(text))

def _wrap_title(title, width):
    # Wrap a box title like _wrap does, but keep the leading indent of the
    # original text on every line so callers that pass " header" keep their margin.
    title = _clean_server_text(str(title))
    stripped = title.lstrip(" ")
    indent = len(title) - len(stripped)
    lines = _wrap(stripped, max(1, int(width or 1) - indent))
    return [" " * indent + line for line in lines]

def _wrap(text, width):
    text = _clean_server_text(text)
    width = max(1, int(width or 1))
    lines = []
    current = ""

    for word in text.split():
        while len(word) > width:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:width])
            word = word[width:]

        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = current + " " + word if current else word

    if current:
        lines.append(current)

    return lines or [""]

def _hrule(glyphs, inner, kind, border_color):
    inner = max(1, int(inner or 1))
    if kind == "top":
        rule = glyphs["tl"] + glyphs["h"] * inner + glyphs["tr"]
    elif kind == "mid":
        rule = glyphs["lr"] + glyphs["h"] * inner + glyphs["rr"]
    else:
        rule = glyphs["bl"] + glyphs["h"] * inner + glyphs["br"]

    if border_color and COLOR_ON:
        rule = border_color + rule + RESET

    return rule

def _vrow(glyphs, text, inner, color, border_color):
    inner = max(1, int(inner or 1))
    body = _pad(text, inner)

    if color and COLOR_ON:
        body = color + body + RESET

    bar = glyphs["v"]

    if border_color and COLOR_ON:
        bar = border_color + glyphs["v"] + RESET

    return bar + body + bar

def build_box(title, rows, width=None, border_color=None):
    glyphs = box_glyphs()
    inner = max(1, int(width or box_width()) - 2)
    lines = [_hrule(glyphs, inner, "top", border_color)]

    if title is not None:
        for line in _wrap_title(title, inner):
            lines.append(_vrow(glyphs, line, inner, (BOLD + CYAN) if COLOR_ON else None, border_color))

        lines.append(_hrule(glyphs, inner, "mid", border_color))

    for row in (rows or []):
        if row is None:
            lines.append(_hrule(glyphs, inner, "mid", border_color))
        else:
            row_text = row[0] if len(row) > 0 else ""
            row_color = row[1] if len(row) > 1 else None
            lines.append(_vrow(glyphs, row_text, inner, row_color, border_color))

    lines.append(_hrule(glyphs, inner, "bottom", border_color))

    return lines

def _default_rows(default, width=None):
    inner = max(4, int(width or box_width()) - 2)
    rows = [("default:", GRAY if COLOR_ON else None)]

    for line in _wrap(str(default) if default is not None else "", inner - 3):
        rows.append(("  " + line, (BOLD + GREEN) if COLOR_ON else None))

    return rows


def open_transcript(path):
    global TRANSCRIPT, TRANSCRIPT_PATH
    if not path or _is_symlink_or_reparse(path):
        raise OSError("refusing to open invalid or symlink transcript file: %s" % path)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
        if _is_symlink_or_reparse(parent):
            raise OSError("refusing to open transcript file in symlink directory: %s" % parent)
    if _is_symlink_or_reparse(path):
        raise OSError("refusing to open symlink transcript file: %s" % path)
    if TRANSCRIPT:
        try:
            TRANSCRIPT.close()
        except Exception:
            pass
        TRANSCRIPT = None
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if _is_symlink_or_reparse(path):
            raise OSError("refusing to open symlink transcript file: %s" % path)
        if hasattr(os, "set_inheritable"):
            os.set_inheritable(fd, False)
        handle = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    TRANSCRIPT = handle
    TRANSCRIPT_PATH = path
