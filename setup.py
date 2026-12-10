#!/usr/bin/env python3
"""setup.py - the Strata Coder setup menu text and option builders.

All menu text (questions, option labels, hints) lives in this file; the
shared console prompt machinery is in localcode_lib.cli and the setup window
in localcode_lib.setup_ui, which load this module by path. strata-coder.py
-Setup opens the window when the machine can display one (force the console
menu with -NoGui); running this file directly opens the window right away:

    python setup.py

Pressing OK starts strata-coder.py -Setup with the chosen parameters, which
saves them and installs and configures everything. The scode shortcut button
is an action, not an option: it takes effect the moment it is pressed.
The offline bundle window stays project-side until C2 lands (migration doc
section 14).
"""

import importlib.util
import json
import os
import sys

import sc_data

HERE = os.path.dirname(os.path.abspath(__file__))
CLI_PATH = os.path.join(HERE, "strata-coder.py")

# ----------------------------------------------------------------------------------------------------
# Menu text shared by the console and GUI menus
# ----------------------------------------------------------------------------------------------------

QUESTIONS = {
    "variant": "Variant",
    "dataDir": "Model folder",
    "context": "Context",
    "kv": "KV cache",
    "port": "Server port",
    "isolation": "OpenCode isolation - keep OpenCode away from the internet?",
    "engineIsolation": "Strata isolation - run the Strata server in a container?",
    "startOpencode": "Start OpenCode?",
    "alias": "Add the scode shortcut to %s?",
}

STEP_TEXT = ("Asking for setup parameters (arrow keys or digits move, Enter picks, "
             "* default is pre-selected)")

TEXT_HINT = " Enter keeps the default, or type the number or the name"
PICK_HINT = " up/down move, Enter picks, digits jump, Esc keeps the default"
PICKED_FMT = " picked %s"
KEEP_DEFAULT = " keeping the default"

PICK_INPUT = "  pick 1-%d (Enter keeps %s): "
YESNO_INPUT = "  y or n (Enter keeps %s): "
PATH_INPUT = " type a new path, or press Enter to keep the default: "
PORT_INPUT = " type a port, or press Enter to keep the default: "

CONTEXT_CHOICES = [4096, 8192, 16384, 32768, 65536, 131072, 204800, 262144, 393216, 524288,
                   1048576]
TRAINED_CONTEXT = 262144  # fallback only; the real limit is per model in sc_data
KV_CHOICES = ["int8", "k8v4", "q4_0"]
KV_LABELS = {"int8": "int8 (8-bit, default)", "k8v4": "k8v4 (8-bit K, 4-bit V)",
             "q4_0": "q4_0 (4-bit, smallest)"}


def trained_context_text(tokens):
    try:
        tokens = int(tokens)
    except (ValueError, TypeError):
        tokens = 0

    if tokens >= 1048576 and tokens % 1048576 == 0:
        return "%dM" % (tokens // 1048576)
    return "%dK" % (tokens // 1024)


def context_label(tokens, trained=None):
    try:
        tokens = int(tokens)
    except (ValueError, TypeError):
        tokens = 0

    if tokens <= 0:
        return "0 (Strata recommendation)"

    if trained is None:
        trained = TRAINED_CONTEXT

    label = "%dk (%d tokens)" % (tokens // 1024, tokens)

    if tokens > trained:
        label += " (past trained, YaRN)"

    return label


def context_options(trained=None):
    options = [{"value": 0, "name": "0", "label": context_label(0)}]

    for tokens in CONTEXT_CHOICES:
        options.append({"value": tokens, "name": "%dk" % (tokens // 1024),
                        "label": context_label(tokens, trained)})

    return options


def kv_options(adapter=None, variant=None):
    return [{"value": k, "name": k, "label": KV_LABELS[k]} for k in KV_CHOICES]


GRADE_LETTERS = {"green": "+", "yellow": "!", "red": "x"}
GUI_GRADE_COLORS = {"green": "#0a7d28", "yellow": "#a06b00", "red": "#c00000"}

FASTEST_ICON = "\u26a1"
PRESENT_ICON = "\U0001f4c4"
QUALITY_STARS = {"best": "\u2605\u2605\u2605", "above IQ3_S": "\u2605\u2605\u2605",
                 "great+": "\u2605\u2605", "great": "\u2605\u2605",
                 "better+": "\u2605\u2605", "better": "\u2605\u2605",
                 "good": "\u2605", "~1-bit": "\u2605", "code only": "\u2605"}


def quality_stars(variant, star="\u2605"):
    return QUALITY_STARS.get(variant.get("quality_word"), "").replace("\u2605", star)


def variant_label(variant, grade="", fastest=False, star="\u2605",
                  fastest_icon=FASTEST_ICON, present=False, present_icon=PRESENT_ICON):
    """The one-line label of a variant: '+ Qwen3.8-Flash-Next IQ3_S (60 GB, ~53 tok/s) \u2605\u2605\u2605'.
    grade and fastest come from the CLI (grade_variant() plus the fastest variant this PC can
    run); everything the short label drops - the full title, the grade reason, the best marker -
    lives in the info popup (GUI) or the advice line (console)."""
    facts = "%d GB" % variant["min_ram_gb"]

    if variant.get("speed_tok_s"):
        facts += ", ~%d tok/s%s" % (variant["speed_tok_s"],
                                    " " + fastest_icon if fastest else "")

    name = "%s %s" % (present_icon, short_name(variant)) if present else short_name(variant)
    text = "%s (%s) %s" % (name, facts, quality_stars(variant, star))

    if grade in GRADE_LETTERS:
        text = "%s %s" % (GRADE_LETTERS[grade], text)

    return text


def grade_legend(star="\u2605", fastest_icon=FASTEST_ICON, present_icon=PRESENT_ICON):
    return ["+ full speed   ! runs with a cost   x not enough RAM here",
            "quality: %s good   %s%s better   %s%s%s best    %s = the fastest this PC can run"
            "    %s = already on this PC"
            % (star, star, star, star, star, star, fastest_icon, present_icon),
            "tok/s = answers per second (60+ is faster than reading)"]


def alias_info_text():
    return "\n".join([
        "The scode shortcut",
        "",
        "Adds a command named scode so Strata Coder starts from any shell window by just typing "
        "scode - no paths to remember. It runs this same script, so scode -Status, scode -Stop "
        "and scode -Setup work from anywhere.",
        "",
        "Where the shortcut lands depends on the shell chosen next to this button:",
        "  PowerShell:  a scode function in your current-user profile file.",
        "  cmd:         a DOSKEY macro file in %USERPROFILE%\\bin, loaded by a Command Processor "
        "AutoRun entry (any AutoRun value you already have is kept, not replaced).",
        "  bash / zsh:  a marked scode function block in ~/.bashrc, ~/.bash_profile or ~/.zshrc.",
        "",
        "auto picks the shell that opened this setup window. Pressing the button again just "
        "rewrites the block, so it also repairs the shortcut if this script is ever moved. "
        "Close and reopen a shell window before scode works.",
    ])


def context_info_text(trained=None):
    if trained is None:
        trained = TRAINED_CONTEXT

    return "\n".join([
        "Context size",
        "",
        "How much the model can keep in mind at once: the conversation so far, opened files, "
        "tool results. A token is roughly four characters of English, so 32K tokens is a few "
        "hundred pages.",
        "",
        "0 lets Strata pick its recommendation for this model and PC.",
        "",
        "A bigger context costs two things:",
        "  - RAM: the KV cache reserves memory for the whole context and grows in a straight "
        "line with it - at 128K and above that is tens of GB on top of the model. The RAM "
        "grading on this screen counts it; if it comes up tight, lower the context or step "
        "the KV cache down.",
        "  - time: a long prompt must first be read (a 32K prompt takes about 10-20 seconds "
        "depending on the variant); the speed of answers afterwards does not change.",
        "",
        "The selected model was trained on %s tokens. Past that Strata stretches it with "
        "YaRN: it works, but very long contexts answer weaker. Most coding work fits "
        "comfortably in 64K-128K." % trained_context_text(trained),
    ])


def kv_info_text(adapter=None, variant=None):
    return "\n".join([
        "KV cache quantization",
        "",
        "The KV cache is the memory holding every token the model has already read. This "
        "setting chooses how precisely it is kept: less precision means a smaller cache - the "
        "same context in less RAM - at the price of a little answer quality.",
        "",
        "  int8:  full precision. The default; pick it while RAM has room.",
        "  k8v4:  keeps the cache about a quarter smaller; the quality change is rarely "
        "noticeable.",
        "  q4_0:  about half the cache, the biggest saving; long or very detailed answers can "
        "degrade slightly.",
        "",
        "Rule of thumb: stay on int8; step down a notch when a large context no longer fits, "
        "before you shrink the context itself.",
    ])


def isolation_info(which):
    """the popup text for one isolation choice, shown by the GUI's per-option info buttons."""
    texts = {
        "none": "\n".join([
            "Isolation: None",
            "",
            "The selected component (OpenCode or Strata) runs directly on this PC with the "
            "normal access of your user account. Nothing extra is sandboxed.",
            "",
            "Fine for everyday work; pick Local Only (for OpenCode) or a container (Docker, "
            "Podman, or WSL Containers) when the code, model, or data on this machine must "
            "be isolated.",
        ]),
        "local": "\n".join([
            "Isolation: Local Only (OpenCode only)",
            "",
            "Applies only to OpenCode (disabled when Start OpenCode is off). OpenCode keeps "
            "running on this PC, but nothing leaves it. While OpenCode runs:",
            "  - OpenCode and every process it starts get a dead proxy (http://127.0.0.1:9), "
            "so any web request dies instantly;",
            "  - OpenCode's webfetch and websearch tools are switched off;",
            "  - its bash gets a deny list for network tools: curl, wget, ssh, git push/pull/"
            "clone, npm, pip, uv, conda, winget installs and friends. All other commands keep "
            "working.",
            "",
            "Local traffic stays exempt (NO_PROXY covers 127.0.0.1 and localhost), so OpenCode "
            "still reaches the Strata server. Everything is undone the moment OpenCode exits; "
            "no permanent machine changes are made.",
            "",
            "This is a policy wall, not a jail: a very determined exploit could still step "
            "around it. The Docker, Podman, and WSL choices are the real container jail.",
        ]),
        "docker": "\n".join([
            "Isolation: Docker",
            "",
            "Runs the selected component (OpenCode, Strata, or both in two separate containers) "
            "inside a Docker container instead of directly on this PC.",
            "  - containers sit on an internal Docker network with no route to the internet;",
            "  - for OpenCode: only the project folder you open is mounted inside the container "
            "- the rest of this PC is invisible to it, and the dead proxy and network-tool deny "
            "list apply;",
            "  - for Strata: the model server runs inside its own container with only the model "
            "folder mounted read-only (and GPU passthrough when available);",
            "  - OpenCode can always reach Strata: directly over the internal container network "
            "when both are in the same container engine, or through a local loopback relay.",
            "",
            "Needs Docker Desktop or Docker Engine; sandbox images are built on first use.",
        ]),
        "podman": "\n".join([
            "Isolation: Podman",
            "",
            "The same container wall as Docker, driven by the Podman engine instead: same "
            "internal network, same images, same relay, same deny lists. You can isolate "
            "OpenCode, Strata, or both (in two separate containers). Pick it when Podman "
            "is already installed or Docker Desktop's licensing is a problem.",
            "",
            "Needs Podman: on Windows that means a podman machine (run 'podman machine "
            "start' before using it); on Linux the normal podman install works out of the "
            "box. Sandbox images build on first use.",
        ]),
        "wsl": "\n".join([
            "Isolation: WSL Containers",
            "",
            "The same container wall as Docker and Podman, but run by systemd-nspawn (part of "
            "systemd) inside a WSL 2 Linux distro - no Docker, no Podman, no container engine "
            "at all. You can isolate OpenCode, Strata, or both in two separate containers.",
            "",
            "  - each container gets no network interfaces whatsoever (only its own loopback): "
            "no routes, no DNS, nothing to firewall;",
            "  - communication between OpenCode, the host, and Strata happens strictly over "
            "Unix socket / loopback relays bridged into the containers;",
            "  - for OpenCode: only your project folder is mounted inside, with the same Debian "
            "dev toolchain and network deny lists;",
            "  - for Strata: the Linux Strata server runs inside its own isolated container "
            "with the model folder mounted read-only.",
            "",
            "Needs Windows plus WSL 2 with systemd in the distro (the stock Ubuntu distro "
            "qualifies). The script installs standard distro packages (systemd-container, "
            "debootstrap) and builds the sandbox rootfs on first use.",
        ]),
    }

    return texts.get(which, "")


# the isolation modes for everything in this file: the console menus
# (isolation_options()/engine_isolation_options()), the GUI radio columns, and
# the saved-value validation below all derive from these rows. (strata-coder.py
# keeps its own platform-independent value lists for the argparse choices in
# sc_data.ISOLATION_CHOICES/STRATA_ISOLATION_CHOICES; keep the values in sync.)
# wsl is Windows-only (that is where WSL exists); "local" applies to OpenCode
# alone - Strata cannot run in it.
ISOLATION_ROWS = (
    {"value": "none", "name": "None", "gui": "None", "allow_engine": True,
     "label": "None - nothing extra",
     "strata_label": "None - run Strata directly on this PC"},
    {"value": "local", "name": "Local", "gui": "Local Only", "allow_engine": False,
     "label": "Local Only - block web access for OpenCode on this PC"},
    {"value": "docker", "name": "Docker", "gui": "Docker", "allow_engine": True,
     "label": "Docker - OpenCode in a container with no internet",
     "strata_label": "Docker - Strata in a container with no internet"},
    {"value": "podman", "name": "Podman", "gui": "Podman", "allow_engine": True,
     "label": "Podman - the same container wall, Podman engine",
     "strata_label": "Podman - the same container wall, Podman engine"},
    {"value": "wsl", "name": "WSL", "gui": "WSL Containers", "allow_engine": True,
     "windows_only": True,
     "label": "WSL Containers - the same container inside WSL 2, no container engine",
     "strata_label": "WSL Containers - Strata in a WSL 2 container, no container engine"},
)


def isolation_rows_here():
    return [r for r in ISOLATION_ROWS if not r.get("windows_only") or os.name == "nt"]


def isolation_options():
    """the console setup's OpenCode isolation options; WSL Containers is only offered on Windows,
    where WSL exists."""
    return [{"value": r["value"], "name": r["name"], "label": r["label"]}
            for r in isolation_rows_here()]


def engine_isolation_options():
    """the console setup's Strata isolation options (Local Only applies only to OpenCode)."""
    return [{"value": r["value"], "name": r["name"], "label": r["strata_label"]}
            for r in isolation_rows_here() if r["allow_engine"]]


def start_opencode_info_text():
    return "\n".join([
        "Start OpenCode",
        "",
        "On (the default): everything works as usual - OpenCode is checked for, installed,",
        "and opened when you run scode, using the OpenCode isolation mode selected above.",
        "",
        "Off: setup never checks for or installs OpenCode, and OpenCode's isolation options",
        "are disabled because OpenCode does not run. Strata's own isolation setting still",
        "applies to the Strata server. When you run scode, the server starts (on the host or",
        "in its container), and instead of opening OpenCode the run ends with a small window",
        "that says Strata is running: the terminal is free the moment the window opens, and",
        "clicking Close stops the server and ends the process, freeing RAM and VRAM. If no",
        "window can be shown, the server stays running and must be stopped manually with",
        "scode -Stop.",
    ])


OFFLINE_QUESTIONS = {
    "dest": "Bundle folder (the zip, the loose models folder and reconstruct.py go here)",
    "strata": "Pack the Strata install (its engine and settings)?",
    "opencode": "Pack OpenCode?",
    "ripgrep": "Pack ripgrep?",
    "containers": "Pack container & WSL assets (Linux Strata engine, Linux binaries, Docker/Podman images)?",
    "model": "Copy model %s (%.1f GB) to the bundle?",
}

# the offline_ui window contract (localcode_lib.offline_ui): the title, the
# ordered (key, box label, popup title) item rows; the intro text is the
# library default and offline_info_text(key) below carries the popups
OFFLINE_TITLE = "Strata Coder offline bundle"

OFFLINE_ITEMS = (
    ("strata", "Strata install (checked = pack it)", "Strata install"),
    ("opencode", "OpenCode (checked = pack it)", "OpenCode"),
    ("ripgrep", "ripgrep (checked = pack it)", "ripgrep"),
    ("containers", "Container & WSL assets (Linux engine, binaries & Docker/Podman images)",
     "Container & WSL assets"),
)


def offline_info_text(which):
    return {
        "strata": "On: the whole Strata install on this PC (its engine, Python venv and model "
                  "settings) is packed, so the offline machine needs no network to serve models. "
                  "If Strata is not installed here, it is installed first (this build machine "
                  "needs network; the offline target does not).\nOff: the offline machine gets no "
                  "Strata at all - it cannot run the server.",
        "opencode": "On: OpenCode's executable is packed so the offline machine can code with it. "
                    "Off: the normal Start OpenCode off behavior - the offline machine runs "
                    "Strata only; runs end holding the server in the small window.\nIf OpenCode "
                    "is not on this PC it is downloaded (the baseline build, so any x86_64 CPU "
                    "works).",
        "ripgrep": "On: rg.exe is packed so OpenCode search on the offline machine is fast. "
                   "Off: OpenCode still works, search is slower.",
        "containers": "On: stages the Linux x86_64 Strata CUDA engine, the Linux OpenCode and ripgrep "
                      "executables, and (when Docker or Podman is running on this PC) builds and exports "
                      "the OpenCode sandbox, Strata sandbox and socat relay container images into the "
                      "bundle zip. On the offline machine reconstruct.py restores the staged files and "
                      "loads the images into Docker/Podman so container isolation works without network.\n"
                      "Off: only host binaries are packed; container isolation on the offline machine "
                      "would require pre-loaded images or network access.",
        "model": "Models are too big for the zip, so each chosen model folder is copied loose "
                 "into the bundle's models folder next to the zip. Unchecked models are simply "
                 "not copied - many people uncheck them and copy the GGUF files off by hand. "
                 "The models folder is kept in the bundle even when empty: drop folders of "
                 "GGUF files there and reconstruct.py places them like chosen models. "
                 "Without models anywhere, the offline setup is not functional.",
        "dest": "The output folder that becomes the whole offline installer: offline-bundle.zip "
                "(everything except the models), the models folder (loose copies, kept even when "
                "empty), reconstruct.py and README-offline.txt. Burn or copy that folder to any "
                "media; on the offline machine only reconstruct.py runs - it places everything "
                "at that machine's own normal per-user locations, moves model folders on the "
                "same drive and copies across drives, and fixes the copied settings to the new "
                "paths.",
    }.get(which, "")


def speed_nudge(variant, peers, ram_gb):
    """plain words: what a smaller size of the same family would buy in speed."""
    speed = variant.get("speed_tok_s")

    if not speed:
        return ""

    steps = sorted(
        (s for s in peers
         if s is not variant and s["family"] == variant["family"] and ram_gb >= s["min_ram_gb"]
         and s.get("speed_tok_s", 0) > speed),
        key=lambda s: s["speed_tok_s"])[:2]

    if not steps:
        return ""

    parts = []

    for s in steps:
        freed = int(round(variant["arena_gb"] - s["arena_gb"]))
        parts.append("%s is %+d%%%s"
                     % (s["model"], round(100.0 * (s["speed_tok_s"] / speed - 1)),
                        " (frees %d GB RAM)" % freed if freed >= 3 else ""))

    return ("  Faster in this family: %s - each step is one down in quality."
            % ", ".join(parts))


def short_name(variant):
    """the variant's name without its trailing parenthetical: 'Qwen3.8-Flash-Next (Unsloth) UD-IQ4_XS'."""
    return variant["title"].rsplit(" (", 1)[0]


def variant_info_text(adapter, variant, grade, note, ram_gb, is_best, fastest, peers, present=False):
    """the full details behind one variant, shown in the GUI's info popup."""
    lines = [variant["title"], ""]

    if grade == "green":
        lines.append("Runs at full speed on this PC.")
    elif grade == "yellow":
        lines.append("Runs here, but %s." % note)
    else:
        lines.append("Will NOT run: this PC does not have the RAM it needs.")

    if is_best:
        lines[-1] += "  It is the best this PC can run."

    if variant.get("speed_tok_s"):
        lines.append("")
        lines.append("Answers ~%d tokens per second (60+ is faster than reading); a 32K-token "
                     "prompt reads in about %d seconds."
                     % (variant["speed_tok_s"],
                        max(1, int(round(32768.0 / (variant.get("prompt_tok_s") or 1600))))))

        if fastest:
            lines.append("This is the fastest variant this PC can run.")
    elif variant.get("budget"):
        lines.append("")

        if ram_gb < sc_data.SSD_BUDGET_RAM_GB:
            lines.append("Measured about 8 tokens per second on a 64 GB PC (IQ3_S: ~53): it keeps "
                         "only part of its experts in RAM and reads the rest from the SSD; about "
                         "%d GB of RAM is needed to hold all of them." % sc_data.SSD_BUDGET_RAM_GB)
        else:
            lines.append("No published speed yet (close to IQ3_S when all its experts fit in "
                         "RAM); Strata marks this quant experimental.")

    lines.append("")
    lines.append("Quality: %s. More stars answer better but run slower; fewer stars run faster."
                 % variant.get("quality_word", ""))
    lines.append("Model files: %s; uses about %d GB of RAM while running."
                 % ("already on this PC (about %s GB)" % variant["download_gb"]
                    if present else "about %s GB to download" % variant["download_gb"],
                    variant["arena_gb"]))
    lines.append("Needs about %d GB RAM; this PC has %s GB."
                 % (variant["min_ram_gb"], ram_gb))
    trained = adapter.trained_context(variant)
    lines.append("Trained context: %d tokens (%s); beyond that Strata stretches it with "
                 "YaRN and answers get weaker." % (trained, trained_context_text(trained)))

    nudge = speed_nudge(variant, peers, ram_gb).strip()

    if nudge:
        lines.append("")
        lines.append(nudge)

    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------------
# The GUI child-process marker: the setup window is localcode_lib.setup_ui and
# the offline bundle window is localcode_lib.offline_ui; this file carries the
# menu text, the option builders, the env reader and the entry loading.
# ----------------------------------------------------------------------------------------------------

CHILD_ENV = "STRATA_SETUP_GUI_CHILD"


def _parse_json_env(raw):
    if not raw:
        return {}

    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _load_entry():
    import importlib.util

    if not os.path.isfile(CLI_PATH):
        raise SystemExit("strata-coder.py must sit next to this script: %s" % HERE)

    spec = importlib.util.spec_from_file_location("strata_coder_cli", CLI_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit("could not load strata-coder.py from: %s" % CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise SystemExit("strata-coder.py could not load (%s)" % exc)
    return module


def main():
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")

    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    entry = _load_entry()

    from localcode_lib import offline as offline_mod
    from localcode_lib import offline_ui

    # the offline bundle window (localcode_lib.offline_ui): the entry was loaded
    # first so its setup path and model discovery are reachable, and the CLI
    # path is handed to the handoff explicitly
    offline_raw = os.environ.pop(offline_mod.GUI_CHILD_ENV, None)
    if offline_raw is not None:
        payload = _parse_json_env(offline_raw)
        saved = entry.read_json(entry.SETUP_PATH)
        found_models = entry.find_local_models(saved if isinstance(saved, dict) else {})

        result = offline_ui.run_offline_gui(sys.modules[__name__], found_models,
                                            payload.get("prefill"))

        if result is not None:
            offline_ui.apply_offline_selection(result, cli_path=CLI_PATH)

        return

    from localcode_lib import setup_ui

    result = setup_ui.run_setup_gui(entry, sys.modules[__name__],
                                    _parse_json_env(os.environ.get(CHILD_ENV)))

    if result is not None:
        setup_ui.apply_setup(entry, result)


if __name__ == "__main__":
    main()
