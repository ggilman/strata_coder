# console output, colors, box drawing, run transcript, and setup-lock
# helpers for strata-coder. Import side effects match the entry point's
# old inline behavior (virtual-terminal probe + COLOR_ON at import).

import ctypes
import shutil
import sys
import time

import sc_paths

IS_WINDOWS = sc_paths.IS_WINDOWS

if IS_WINDOWS:
    import msvcrt
else:
    import fcntl

def _enable_virt_terminal():
    if not IS_WINDOWS:
        return True
    try:
        handle = ctypes.windll.kernel32.GetStdHandle(-11)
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

def _console_safe(text):
    """drop control characters (ANSI/OSC escapes in particular) from text that did not
    originate here - server log tails, downloaded setup output, external tool errors -
    so it cannot drive the terminal it is printed into"""
    kept = []
    for ch in str(text):
        if ch in ("\n", "\t") or (ch >= " " and not ("\x7f" <= ch <= "\x9f")):
            kept.append(ch)
    return "".join(kept)

def _emit(color, text=""):
    text = _console_safe(text)
    if color and COLOR_ON:
        sys.stdout.write(color + text + RESET + "\n")
    else:
        sys.stdout.write(text + "\n")
    sys.stdout.flush()
    if TRANSCRIPT:
        TRANSCRIPT.write(text + "\n")
        TRANSCRIPT.flush()

def write_step(message):
    _emit(None, "")
    _emit(CYAN, "==> " + message)

def write_ok(message):
    _emit(GREEN, "    ok    " + message)

def write_info(message):
    _emit(None, "          " + message)

def write_skip(message):
    _emit(GRAY, "    skip  " + message)

def write_warn(message):
    _emit(YELLOW, "    warn  " + message)

def fail(message, hint=None):
    _emit(None, "")
    _emit(RED, "STOPPED: " + message)
    if hint:
        _emit(RED, "         " + hint)
    if TRANSCRIPT_PATH:
        _emit(DARKGRAY, "         Log: " + TRANSCRIPT_PATH)
    close_session_resources()
    sys.exit(1)

def _clean_server_text(value):
    """strip control characters (ANSI escapes in particular) from text a server returned
    before it reaches the terminal"""
    if value is None:
        return ""
    return "".join(ch for ch in str(value) if ch >= " " and not ("\x7f" <= ch <= "\x9f"))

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

def lock_file(path):
    handle = open(path, "a+")
    try:
        if IS_WINDOWS:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        handle.close()
        raise
    return handle

def lock_file_blocking(path):
    handle = open(path, "a+")
    try:
        if IS_WINDOWS:
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    except BaseException:
        handle.close()
        raise
    return handle

def unlock_file(handle):
    try:
        if IS_WINDOWS:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        handle.close()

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
    if len(text) > width:
        return text[:width]

    return text + " " * (width - len(text))

def _wrap(text, width):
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
    body = _pad(text, inner)

    if color and COLOR_ON:
        body = color + body + RESET

    bar = glyphs["v"]

    if border_color and COLOR_ON:
        bar = border_color + glyphs["v"] + RESET

    return bar + body + bar

def build_box(title, rows, width=None, border_color=None):
    glyphs = box_glyphs()
    inner = (width or box_width()) - 2
    lines = [_hrule(glyphs, inner, "top", border_color)]

    if title is not None:
        lines.append(_vrow(glyphs, title, inner, (BOLD + CYAN) if COLOR_ON else None, border_color))
        lines.append(_hrule(glyphs, inner, "mid", border_color))

    for row in rows:
        if row is None:
            lines.append(_hrule(glyphs, inner, "mid", border_color))
        else:
            lines.append(_vrow(glyphs, row[0], inner, row[1], border_color))

    lines.append(_hrule(glyphs, inner, "bottom", border_color))

    return lines

def _default_rows(default, width=None):
    inner = (width or box_width()) - 2
    rows = [("default:", GRAY if COLOR_ON else None)]

    for line in _wrap(str(default), inner - 3):
        rows.append(("  " + line, (BOLD + GREEN) if COLOR_ON else None))

    return rows


def open_transcript(path):
    global TRANSCRIPT, TRANSCRIPT_PATH
    handle = open(path, "w", encoding="utf-8", newline="\n")
    TRANSCRIPT = handle
    TRANSCRIPT_PATH = path
