# embedded data tables and guest/tool script texts for strata-coder
# (moved verbatim out of strata-coder.py so the entry point stays small)

VARIANTS = [
    # "speed_tok_s": answers written per second in a short chat, "prompt_tok_s": tokens/s read on a
    # 32K prompt (26K..65K for the Qwen4 rows) - Strata's published measurements on an RTX 5070
    # 12 GB with 64 GB RAM; other cards land within about +-20%, more VRAM is faster;
    # "quality": Strata's own one-word quality rating.
    # Qwen4-35B-A3B rows (Strata 0.2.26 and newer): "min_vram_mib" is the card that holds the whole
    # model (below it the rest streams from RAM/SSD: it runs, slower); "arena_gb" is the extra copy
    # the install writes on disk (the trunk view + pack, 0 for a .strata build - no pack);
    # "mtp_gb" overrides the global MTP_GB draft-layer allowance; "shard_prefix" anchors the
    # on-disk GGUF search to the model family so same-named quants of other models never match.
    {
        "family": "qwen",
        "model": "IQ3_S",
        "min_ram_gb": 62,
        "download_gb": 83.6,
        "arena_gb": 50.3,
        "quality": 90,
        "speed_tok_s": 53,
        "prompt_tok_s": 1620,
        "quality_word": "best",
        "title": "Qwen3.8-Flash-Next IQ3_S (3.5-bit, best quality)",
        "repo": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen",
        "model": "IQ3_XXS",
        "min_ram_gb": 60,
        "download_gb": 75.8,
        "arena_gb": 42.9,
        "quality": 80,
        "speed_tok_s": 62,
        "prompt_tok_s": 1750,
        "quality_word": "great",
        "title": "Qwen3.8-Flash-Next IQ3_XXS (3-bit)",
        "repo": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen",
        "model": "IQ2_XS",
        "min_ram_gb": 48,
        "download_gb": 68.0,
        "arena_gb": 35.5,
        "quality": 70,
        "speed_tok_s": 79,
        "prompt_tok_s": 2090,
        "quality_word": "better",
        "title": "Qwen3.8-Flash-Next IQ2_XS (2-bit; recommended for 48-64 GB RAM)",
        "repo": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen",
        "model": "Q2_0",
        "min_ram_gb": 48,
        "download_gb": 66.4,
        "arena_gb": 34.0,
        "quality": 65,
        "speed_tok_s": 94,
        "prompt_tok_s": 2650,
        "quality_word": "good",
        "title": "Qwen3.8-Flash-Next Q2_0 (2-bit, the fastest)",
        "repo": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "swift",
        "model": "IQ3_XXS",
        "min_ram_gb": 60,
        "download_gb": 75.8,
        "arena_gb": 42.9,
        "quality": 79,
        "speed_tok_s": 62,
        "prompt_tok_s": 1750,
        "quality_word": "great",
        "title": "Swift 1.5 IQ3_XXS (3-bit; Qwen3.8-Flash-Next fine-tune, much shorter thinking)",
        "repo": "ukisai/Swift-1.5-Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "swift",
        "model": "IQ2_XS",
        "min_ram_gb": 48,
        "download_gb": 68.0,
        "arena_gb": 35.5,
        "quality": 69,
        "speed_tok_s": 79,
        "prompt_tok_s": 2090,
        "quality_word": "better",
        "title": "Swift 1.5 IQ2_XS (2-bit i-quant; Qwen3.8-Flash-Next fine-tune, much shorter thinking)",
        "repo": "ukisai/Swift-1.5-Qwen3.8-Flash-Next-GSQ-RCO-GGUF",
    },
    {
        "family": "coder",
        "model": "IQ1_M",
        "min_ram_gb": 32,
        "download_gb": 58.4,
        "arena_gb": 23.4,
        "quality": 60,
        "speed_tok_s": 55,
        "prompt_tok_s": 2180,
        "quality_word": "code only",
        "title": "Qwen3.8-Flash-Next Coder IQ1_M (code-focused; fits 32 GB RAM)",
        "repo": "ISTA-DASLab/Qwen3.8-Flash-Next-GSQ-RCO-Coder-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-IQ1_M",
        "min_ram_gb": 48,
        "download_gb": 68.0,
        "arena_gb": 34.8,
        "quality": 62,
        "budget": True,
        "quality_word": "~1-bit",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-IQ1_M (~1-bit Unsloth Dynamic v3.1)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-Q2_0",
        "min_ram_gb": 48,
        "download_gb": 70.5,
        "arena_gb": 37.4,
        "quality": 66,
        "budget": True,
        "quality_word": "good",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-Q2_0 (2-bit Unsloth Dynamic v3.1)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-IQ2_XS",
        "min_ram_gb": 48,
        "download_gb": 75.8,
        "arena_gb": 42.3,
        "quality": 71,
        "budget": True,
        "quality_word": "better",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-IQ2_XS (2-bit i-quant Unsloth Dynamic v3.1)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-Q2_K_XL",
        "min_ram_gb": 48,
        "download_gb": 79.6,
        "arena_gb": 46.0,
        "quality": 75,
        "budget": True,
        "quality_word": "better+",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-Q2_K_XL (2-bit Unsloth Dynamic v3.1 with 3-bit experts)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-IQ3_XXS",
        "min_ram_gb": 48,
        "download_gb": 83.6,
        "arena_gb": 50.3,
        "quality": 81,
        "budget": True,
        "quality_word": "great",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-IQ3_XXS (3-bit i-quant Unsloth Dynamic v3.1)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-Q3_K_XL",
        "min_ram_gb": 48,
        "download_gb": 89.5,
        "arena_gb": 56.2,
        "quality": 86,
        "budget": True,
        "quality_word": "great+",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-Q3_K_XL (3-bit Unsloth Dynamic v3.1 with 4-bit experts)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-IQ4_XS",
        "min_ram_gb": 48,
        "download_gb": 93.7,
        "arena_gb": 59.5,
        "quality": 95,
        "budget": True,
        "quality_word": "above IQ3_S",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-IQ4_XS (~4-bit, quality between IQ3_S and UD-Q4_K_XL)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    {
        "family": "unsloth",
        "model": "UD-Q4_K_XL",
        "min_ram_gb": 48,
        "download_gb": 111.3,
        "arena_gb": 77.0,
        "quality": 98,
        "budget": True,
        "quality_word": "best",
        "title": "Qwen3.8-Flash-Next (Unsloth) UD-Q4_K_XL (4-bit, the best quality)",
        "repo": "unsloth/Qwen3.8-Flash-Next-GGUF",
    },
    # Qwen4-35B-A3B (the model Qwen published after Qwen3.8-Flash-Next: 35B experts, 3B active).
    # Strata 0.2.26 added its own .strata tiers (Compact / Balanced / Ultra, run by the
    # strata-q4-lite engine), then Unsloth's and ISTA-DASLab's GGUF builds. The speed figures of
    # the three tiers are Strata's RTX 5070 12 GB measurements (0.1.75.1 notes, decode with the
    # draft layer, 16K prompt read); the GGUF builds stream their trunk from RAM on a 12 GB card
    # and Strata publishes no RTX 5070 figure for them, so they carry no tok/s number.
    {
        "family": "qwen4-35b-a3b",
        "model": "Compact",
        "min_ram_gb": 23,
        "download_gb": 23.4,
        "arena_gb": 0,
        "mtp_gb": 0,
        "min_vram_mib": 12288,
        "quality": 80,
        "speed_tok_s": 112,
        "prompt_tok_s": 1981,
        "quality_word": "good",
        "title": "Qwen4-35B-A3B Compact (Strata .strata build, 11.5 GB, for a 12-16 GB card)",
        "repo": "strata-engine/Qwen4-35B-A3B-Strata",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "Balanced",
        "min_ram_gb": 35,
        "download_gb": 34.5,
        "arena_gb": 0,
        "mtp_gb": 0,
        "min_vram_mib": 24576,
        "quality": 87,
        "speed_tok_s": 29,
        "prompt_tok_s": 416,
        "quality_word": "great",
        "title": "Qwen4-35B-A3B Balanced (Strata .strata build, 22.6 GB, for a 24 GB card)",
        "repo": "strata-engine/Qwen4-35B-A3B-Strata",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "Ultra",
        "min_ram_gb": 40,
        "download_gb": 40.0,
        "arena_gb": 0,
        "mtp_gb": 0,
        "min_vram_mib": 32768,
        "quality": 92,
        "speed_tok_s": 27,
        "prompt_tok_s": 330,
        "quality_word": "best",
        "title": "Qwen4-35B-A3B Ultra (Strata .strata build, 28.1 GB, for a card of 32 GB or more)",
        "repo": "strata-engine/Qwen4-35B-A3B-Strata",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "GSQ-RCO-IQ2_S",
        "min_ram_gb": 35,
        "download_gb": 35.1,
        "arena_gb": 15.5,
        "mtp_gb": 0,
        "min_vram_mib": 14336,
        "budget": True,
        "quality": 76,
        "quality_word": "good",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B GSQ-RCO IQ2_S (ISTA-DASLab 2.75-bit, draft layer in the file)",
        "repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "GSQ-RCO-IQ3_XXS",
        "min_ram_gb": 37,
        "download_gb": 37.3,
        "arena_gb": 17.5,
        "mtp_gb": 0,
        "min_vram_mib": 16384,
        "budget": True,
        "quality": 82,
        "quality_word": "better",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B GSQ-RCO IQ3_XXS (ISTA-DASLab 3.25-bit, draft layer in the file)",
        "repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "GSQ-RCO-IQ3_S",
        "min_ram_gb": 38,
        "download_gb": 38.4,
        "arena_gb": 19.5,
        "mtp_gb": 0,
        "min_vram_mib": 18432,
        "budget": True,
        "quality": 85,
        "quality_word": "better+",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B GSQ-RCO IQ3_S (ISTA-DASLab 3.5-bit, for a 24 GB card or more)",
        "repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-IQ3_XXS",
        "min_ram_gb": 29,
        "download_gb": 28.7,
        "arena_gb": 19.5,
        "mtp_gb": 0,
        "min_vram_mib": 16384,
        "budget": True,
        "quality": 81,
        "quality_word": "better",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-IQ3_XXS (Unsloth GGUF, the smallest Unsloth size)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-IQ4_XS",
        "min_ram_gb": 32,
        "download_gb": 32.0,
        "arena_gb": 23.0,
        "mtp_gb": 0,
        "min_vram_mib": 20480,
        "budget": True,
        "quality": 86,
        "quality_word": "better+",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-IQ4_XS (Unsloth GGUF ~4-bit, fits a 24 GB card)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-Q4_K_XL",
        "min_ram_gb": 36,
        "download_gb": 36.2,
        "arena_gb": 27.0,
        "mtp_gb": 0,
        "min_vram_mib": 22528,
        "budget": True,
        "quality": 90,
        "quality_word": "great+",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-Q4_K_XL (Unsloth GGUF 4-bit, Strata's GGUF default)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-Q5_K_XL",
        "min_ram_gb": 43,
        "download_gb": 43.2,
        "arena_gb": 30.0,
        "mtp_gb": 0,
        "min_vram_mib": 31744,
        "budget": True,
        "quality": 93,
        "quality_word": "best",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-Q5_K_XL (Unsloth GGUF 5-bit, higher quality)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-Q6_K_XL",
        "min_ram_gb": 52,
        "download_gb": 52.2,
        "arena_gb": 32.5,
        "mtp_gb": 0,
        "min_vram_mib": 49152,
        "budget": True,
        "quality": 94,
        "quality_word": "best",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-Q6_K_XL (Unsloth GGUF 6-bit, near-lossless)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
    {
        "family": "qwen4-35b-a3b",
        "model": "UD-Q8_K_XL",
        "min_ram_gb": 61,
        "download_gb": 62.3,
        "arena_gb": 44.5,
        "mtp_gb": 0,
        "min_vram_mib": 61440,
        "budget": True,
        "quality": 95,
        "quality_word": "best",
        "shard_prefix": "Qwen4-35B-A3B-",
        "title": "Qwen4-35B-A3B UD-Q8_K_XL (Unsloth GGUF 8-bit, Unsloth's highest quality)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
    },
]

# native trained context per model family, in tokens. Qwen3.8-Flash-Next and
# its derivatives (the Swift 1.5, Coder and Unsloth builds keep the base
# architecture) train on a 262,144-token window and stretch past it with YaRN;
# Qwen4-35B-A3B is native 1,048,576. Sources: the Qwen3.8-Flash-Next and
# Qwen4-35B-A3B model cards (Hugging Face), checked 2026-12.
TRAINED_CONTEXT_BY_FAMILY = {
    "qwen": 262144,
    "swift": 262144,
    "coder": 262144,
    "unsloth": 262144,
    "qwen4-35b-a3b": 1048576,
}
DEFAULT_TRAINED_CONTEXT = 262144


def variant_trained_context(variant):
    """The variant's model's native trained context in tokens; the engine
    stretches past it with YaRN (weaker answers)."""
    family = (variant or {}).get("family")
    return TRAINED_CONTEXT_BY_FAMILY.get(family, DEFAULT_TRAINED_CONTEXT)

OFFLINE_RECONSTRUCT_TEXT = r'''#!/usr/bin/env python3
"""reconstruct.py - reconstitute the offline Strata Coder bundle.

The bundle folder holds one offline-bundle.zip (everything except the models),
a models folder with loose model folders (put GGUF folders there if the bundle
was built without models), and this script. Copy the whole bundle folder to
the offline machine, then run:

    python reconstruct.py

Everything is placed at the normal per-user locations of THIS machine (the
user folders may differ from the machine that built the bundle); model folders
are moved when on the same drive (no extra space consumed) and copied
otherwise; the copied settings are fixed up to point at the new paths.

A hidden --base PATH option (for tests only) places everything under PATH
instead of the real locations.
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import zipfile

WINDOWS = os.name == "nt"


def note(text):
    print(text)


def merge_tree(src, dst):
    os.makedirs(dst, exist_ok=True)

    for entry in os.listdir(src):
        s = os.path.join(src, entry)
        d = os.path.join(dst, entry)

        if os.path.islink(s) or os.path.islink(d):
            continue

        if os.path.isdir(s):
            merge_tree(s, d)
        else:
            shutil.copy2(s, d)


def roots(base):
    if WINDOWS:
        app_root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        roaming = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
        home = os.path.expanduser("~")
    else:
        app_root = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        roaming = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        home = os.path.expanduser("~")

    if base:
        app_root = base
        roaming = base
        home = base
        comp_dir = os.path.join(app_root, "Strata" if WINDOWS else "strata", "components")
    else:
        comp_dir = (os.environ.get("STRATA_COMPONENTS_DIR")
                    or os.path.join(app_root, "Strata" if WINDOWS else "strata", "components"))

    return {
        "app": os.path.join(app_root, "strata-coder"),
        "components": comp_dir,
        "scripts": os.path.join(home, "Documents", "strata_coder"),
        "models": os.path.join(home, "ai-models", "models"),
        "strata_settings": os.path.join(roaming, "Strata" if WINDOWS else "strata",
                                        "settings.json"),
    }


def same_drive(a, b):
    return (not WINDOWS
            or os.path.splitdrive(os.path.abspath(a))[0].lower()
            == os.path.splitdrive(os.path.abspath(b))[0].lower())


def place_folder(src, target, kind):
    if os.path.exists(target):
        note("%s: something is already at %s - keeping the existing copy" % (kind, target))
        return False

    if same_drive(src, target):
        try:
            shutil.move(src, target)
            note("%s moved into place (same drive): %s" % (kind, target))
            return True
        except OSError:
            pass

    shutil.copytree(src, target)
    note("%s copied into place: %s" % (kind, target))

    return True


def _within_dir(base_dir, target_path):
    base_real = os.path.normcase(os.path.realpath(base_dir))
    target_real = os.path.normcase(os.path.realpath(target_path))
    try:
        return target_real != base_real and os.path.commonpath([base_real, target_real]) == base_real
    except ValueError:
        return False


def path_is_under(path, parent):
    path = os.path.normcase(os.path.abspath(path))
    parent = os.path.normcase(os.path.abspath(parent))

    if not parent.endswith(os.sep):
        parent += os.sep

    return path.startswith(parent)


def reconstitute(zf, where, manifest):
    skip = None
    root_name = (manifest.get("strata_root") or {}).get("name")

    if (isinstance(root_name, str) and root_name
            and os.path.basename(root_name) == root_name
            and root_name not in (".", "..")
            and os.path.isdir(os.path.join(where["app"], root_name))):
        skip = "strata/" + root_name
        note("Strata %s is already installed at %s - keeping it, skipping the zip's copy"
             % (manifest.get("strata_version") or "?", os.path.join(where["app"], root_name)))

    for info in zf.infolist():
        name = info.filename.replace("\\", "/")

        if name == "manifest.json":
            continue

        if (":" in name or name.startswith("/") or ".." in name.split("/")
                or ((info.external_attr >> 16) & 0o170000) == 0o120000):
            raise SystemExit("unsafe path in bundle zip: %s" % name)

        base_allowed = where["app"]

        if name.startswith("settings/"):
            tail = name[len("settings/"):]
            if tail == "strata-settings.json":
                target = where["strata_settings"]
                base_allowed = os.path.dirname(where["strata_settings"])
            else:
                target = os.path.join(where["app"], tail)
        elif name.startswith("scripts/"):
            target = os.path.join(where["scripts"], name[len("scripts/"):])
            base_allowed = where["scripts"]
        elif name.startswith("strata/"):
            if skip and (name == skip or name.startswith(skip + "/")
                         or name.startswith(skip + os.sep)):
                continue
            target = os.path.join(where["app"], name[len("strata/"):])
        elif name.startswith("components/"):
            target = os.path.join(where["components"], name[len("components/"):])
            base_allowed = where["components"]
        elif name.startswith("opencode/") or name.startswith("ripgrep/"):
            target = os.path.join(where["app"], name[len(name.split("/", 1)[0]) + 1:])
        elif name.startswith("sandbox/"):
            target = os.path.join(where["app"], "sandbox", name[len("sandbox/"):])
        elif name.startswith("containers/"):
            target = os.path.join(where["app"], "sandbox", "images", name[len("containers/"):])
        else:
            continue

        target = os.path.normpath(target)

        if not _within_dir(base_allowed, target) or os.path.islink(target):
            raise SystemExit("unsafe path in bundle zip: %s" % name)

        if name.endswith("/"):
            os.makedirs(target, exist_ok=True)
            continue

        parent = os.path.dirname(target)

        if parent:
            os.makedirs(parent, exist_ok=True)
            if os.path.islink(parent) or not _within_dir(base_allowed, target):
                raise SystemExit("unsafe symlinked directory in bundle target: %s" % target)

        if os.path.isfile(target) and not (name.startswith("sandbox/") or name.startswith("containers/")):
            continue

        with zf.open(info) as source, open(target, "wb") as out:
            shutil.copyfileobj(source, out)

        if not WINDOWS and (name.endswith(".exe") or name.endswith("/opencode")
                            or name.endswith("/rg") or name.endswith("/strata")
                            or name.endswith("/strata-q4-lite") or name.endswith("/strata-inkling")
                            or name.endswith("/strata-hy4") or name.endswith("/strata-ling32")):
            os.chmod(target, 0o755)


def fix_copied_settings(where, manifest, new_root):
    old = manifest.get("paths") or {}
    pairs = []

    if old.get("app_dir") and old["app_dir"] != where["app"]:
        pairs.append((old["app_dir"], where["app"]))

    if old.get("components_dir") and old["components_dir"] != where["components"]:
        pairs.append((old["components_dir"], where["components"]))

    if new_root and old.get("strata_root") and old["strata_root"] != new_root:
        pairs.append((old["strata_root"], new_root))

    for report in manifest.get("models") or []:
        if not isinstance(report, dict):
            continue
        r_path = report.get("path")
        r_name = report.get("name")
        if (isinstance(r_path, str) and r_path
                and isinstance(r_name, str) and r_name
                and os.path.basename(r_name) == r_name
                and r_name not in (".", "..")):
            pairs.append((r_path, os.path.join(where["models"], r_name)))

    pairs.sort(key=lambda pair: -len(pair[0]))

    def _replace_path_prefix(text, source, target):
        for src_sep, tgt_sep in ((source, target),
                                 (source.replace("\\", "/"), target.replace("\\", "/")),
                                 (source.replace("/", "\\"), target.replace("/", "\\"))):
            if not src_sep:
                continue
            src_clean = src_sep.rstrip("\\/")
            tgt_clean = tgt_sep.rstrip("\\/")
            if text == src_clean or text == src_sep:
                return tgt_clean
            for sep in ("\\", "/"):
                prefix = src_clean + sep
                if text.startswith(prefix):
                    return tgt_clean + sep + text[len(prefix):]
        return text

    def transform(value):
        if isinstance(value, str):
            new = value

            for source, target in pairs:
                replaced = _replace_path_prefix(new, source, target)
                if replaced != new:
                    new = replaced
                    break

            return new, new != value

        if isinstance(value, dict):
            out = {}
            changed = False

            for key in value:
                item, item_changed = transform(value[key])
                out[key] = item
                changed = changed or item_changed

            return out, changed

        if isinstance(value, list):
            out = []
            changed = False

            for item_value in value:
                item, item_changed = transform(item_value)
                out.append(item)
                changed = changed or item_changed

            return out, changed

        return value, False

    def load(path):
        if not os.path.isfile(path):
            return None

        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                return json.load(handle)
        except (ValueError, OSError):
            return None

    setup_path = os.path.join(where["app"], "setup.json")

    if os.path.isfile(setup_path):
        parsed = load(setup_path)

        if isinstance(parsed, dict):
            parsed, changed = transform(parsed)

            if parsed.get("dataDir") != where["models"]:
                parsed["dataDir"] = where["models"]
                changed = True

            if changed:
                with open(setup_path, "w", encoding="utf-8") as handle:
                    json.dump(parsed, handle, indent=2)

                note("setup.json points at the new locations")

    if os.path.isfile(where["strata_settings"]):
        parsed = load(where["strata_settings"])

        if isinstance(parsed, dict):
            parsed, changed = transform(parsed)

            if parsed.get("data_dir") != where["models"]:
                parsed["data_dir"] = where["models"]
                changed = True

            installs = parsed.get("installs")

            if new_root and isinstance(installs, list):
                merged = []

                for entry in installs + [new_root]:
                    if entry and entry not in merged:
                        merged.append(entry)

                if merged != installs:
                    parsed["installs"] = merged
                    changed = True

            if changed:
                settings_dir = os.path.dirname(where["strata_settings"])
                if settings_dir:
                    os.makedirs(settings_dir, exist_ok=True)
                with open(where["strata_settings"], "w", encoding="utf-8") as handle:
                    json.dump(parsed, handle, indent=2)

                note("Strata settings point at the new locations")

    if not new_root:
        return

    for config_path in glob.glob(os.path.join(new_root, "strata-*.json")):
        parsed = load(config_path)

        if not isinstance(parsed, dict):
            continue

        parsed, changed = transform(parsed)
        missing = False

        tok_dir = parsed.get("tokenizer")
        if isinstance(tok_dir, str) and tok_dir:
            if not (os.path.isfile(os.path.join(tok_dir, "vocab.json"))
                    or os.path.isfile(os.path.join(tok_dir, "tokenizer.json"))):
                missing = True

        cfg_args = parsed.get("args") if isinstance(parsed.get("args"), list) else []
        for idx, arg in enumerate(cfg_args):
            if not isinstance(arg, str):
                continue
            flag = None
            val = None
            if arg in ("--pack", "--mtp") and idx + 1 < len(cfg_args):
                flag = arg
                val = cfg_args[idx + 1]
            elif arg.startswith("--pack="):
                flag = "--pack"
                val = arg[len("--pack="):]
            elif arg.startswith("--mtp="):
                flag = "--mtp"
                val = arg[len("--mtp="):]
            if not isinstance(val, str) or not val:
                continue
            if flag == "--pack":
                if not (os.path.isfile(os.path.join(val, "native_experts.txt"))
                        or os.path.isfile(os.path.join(val, "index.txt"))
                        or os.path.isfile(os.path.join(val, "tokenizer", "vocab.json"))
                        or os.path.isfile(os.path.join(val, "tokenizer", "tokenizer.json"))):
                    missing = True
            elif flag == "--mtp":
                if not os.path.isdir(val):
                    missing = True

        stack = [parsed]

        while stack:
            current = stack.pop()

            if isinstance(current, dict):
                stack.extend(current.values())
            elif isinstance(current, list):
                stack.extend(current)
            elif isinstance(current, str) and current.lower().endswith((".gguf", ".strata")):
                if not os.path.isfile(current):
                    missing = True

        if missing:
            os.remove(config_path)
            note("the copied model config points at GGUF/Strata files that are not present - removed "
                 "so the first scode run reconfigures offline from the model folder")
        elif changed:
            with open(config_path, "w", encoding="utf-8") as handle:
                json.dump(parsed, handle, indent=2)

            note("model config fixed to the new paths: %s" % config_path)


def place_models(here, where):
    src_root = os.path.join(here, "models")
    placed = 0

    if not os.path.isdir(src_root) or os.path.islink(src_root):
        return placed

    os.makedirs(where["models"], exist_ok=True)

    for entry in sorted(os.listdir(src_root)):
        src = os.path.join(src_root, entry)
        if os.path.islink(src):
            continue

        if os.path.isdir(src):
            if not any(name.lower().endswith((".gguf", ".strata"))
                       for _current, _dirs, files in os.walk(src) for name in files):
                continue

            if place_folder(src, os.path.join(where["models"], entry), "model %s" % entry):
                placed += 1
        elif entry.lower().endswith((".gguf", ".strata")):
            target = os.path.join(where["models"], entry)

            if os.path.isfile(target):
                continue

            if same_drive(src, target):
                try:
                    shutil.move(src, target)
                except OSError:
                    shutil.copy2(src, target)
            else:
                shutil.copy2(src, target)

            placed += 1

    return placed


def probe_venv(where, manifest, new_root):
    rel = manifest.get("venv_python")

    if not isinstance(rel, str) or not rel or not new_root:
        return

    exe = os.path.normpath(os.path.join(new_root, rel))
    venv_dir = os.path.dirname(os.path.dirname(exe))

    if not _within_dir(new_root, exe) or not _within_dir(new_root, venv_dir):
        note("warning: ignoring unsafe venv_python path in manifest: %s" % rel)
        return

    if not os.path.isfile(exe):
        note("warning: the copied Strata has no venv python at %s - the server cannot start" % exe)
        return

    if probe_ok(exe):
        return

    note("the copied Strata venv does not run on this machine - rebuilding it from this Python")
    site_dir = os.path.join(venv_dir, "Lib" if WINDOWS else "lib", "site-packages")
    backup = os.path.join(venv_dir, ".site-backup")

    try:
        if os.path.isdir(site_dir):
            merge_tree(site_dir, backup)

        proc = subprocess.run([sys.executable, "-m", "venv", venv_dir, "--clear"], timeout=180)

        if os.path.isdir(backup):
            if proc.returncode == 0:
                merge_tree(backup, site_dir)
                shutil.rmtree(backup, ignore_errors=True)
            else:
                note("venv --clear exited with code %d; keeping backup at %s" % (proc.returncode, backup))
    except Exception as exc:
        note("the venv rebuild failed (%s)" % exc)
        return

    if probe_ok(exe):
        note("the rebuilt venv runs fine")
    else:
        note("warning: even the rebuilt venv fails - the offline machine may need a "
             "networked -Setup on a machine that has network")


def probe_ok(exe):
    try:
        proc = subprocess.run([exe, "-c", "import sys"], timeout=30)
        return proc.returncode == 0
    except Exception:
        return False


def write_state(where, manifest, new_root):
    state = {}

    if manifest.get("strata_version"):
        state["StrataVersion"] = manifest["strata_version"]

    if manifest.get("opencode_version"):
        state["OpenCodeVersion"] = manifest["opencode_version"]

    if manifest.get("ripgrep_version"):
        state["RipgrepVersion"] = manifest["ripgrep_version"]

    if manifest.get("model_tag"):
        state["Model"] = manifest["model_tag"]

    if new_root:
        state["StrataRoot"] = new_root

    state["DataDir"] = where["models"]

    state_file = os.path.join(where["app"], "state.json")
    if os.path.islink(state_file):
        raise RuntimeError("refusing to overwrite symlinked state.json: %s" % state_file)
    with open(state_file, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)

    note("state written: %s" % state_file)


def load_container_images(where, manifest, base):
    images = manifest.get("container_images") or []
    images_dir = os.path.join(where["app"], "sandbox", "images")

    if not images or not os.path.isdir(images_dir) or base:
        return

    loaded_any = False

    for tool_name in ("docker", "podman"):
        exe = shutil.which(tool_name)
        if not exe:
            continue

        try:
            probe = subprocess.run([exe, "info"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=15)
            if probe.returncode != 0:
                continue
        except Exception:
            continue

        for entry in images:
            tar_file = entry.get("file") if isinstance(entry, dict) else None
            tag = entry.get("tag") if isinstance(entry, dict) else None
            if not isinstance(tar_file, str) or not tar_file or os.path.basename(tar_file) != tar_file:
                continue
            tar_path = os.path.join(images_dir, tar_file)
            if not path_is_under(tar_path, images_dir) or not os.path.isfile(tar_path):
                continue

            try:
                proc = subprocess.run([exe, "load", "-i", tar_path],
                                      capture_output=True, text=True, timeout=300)
                if proc.returncode == 0:
                    note("loaded container image %s into %s" % (tag or tar_file, tool_name))
                    loaded_any = True
                else:
                    note("warning: %s load failed for %s" % (tool_name, tar_file))
            except Exception as exc:
                note("warning: %s load failed for %s (%s)" % (tool_name, tar_file, exc))

    if not loaded_any:
        note("container image archives saved in %s (they will be loaded automatically when "
             "Docker or Podman runs)" % images_dir)


def report(where, manifest, placed, new_root):
    note("")
    note("Reconstituted. From your project folder run:")
    note("    python %s%sstrata-coder.py" % (where["scripts"], os.sep))
    note("Optional scode shortcut (once):")
    note("    python %s%sstrata-coder.py -Alias" % (where["scripts"], os.sep))

    if not manifest.get("opencode"):
        note("this bundle has no OpenCode: runs hold the server in the small window "
             "(Close stops it); stop manually with -Stop when no window can show")

    if placed == 0:
        note("no models were placed: the setup is NOT functional until GGUF files sit in "
             "the bundle's models folder (rerun this script after adding them) or in "
             "%s by hand" % where["models"])

    if manifest.get("engine_present") is False:
        note("the bundle has no Strata engine file - a networked -Setup is needed before "
             "this machine can serve anything")

    note("Note: the Strata engine was compiled for the source PC's GPU; a very different "
         "GPU may need a networked -Setup instead of this bundle.")


def main():
    base = None
    args = sys.argv[1:]

    if len(args) >= 2 and args[0] == "--base":
        base = args[1]

    here = os.path.dirname(os.path.abspath(__file__))
    zip_path = os.path.join(here, "offline-bundle.zip")

    if not os.path.isfile(zip_path):
        raise SystemExit("no offline-bundle.zip next to this script: %s" % zip_path)

    where = roots(base)
    os.makedirs(where["app"], exist_ok=True)
    os.makedirs(where["scripts"], exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("manifest.json is not a JSON object")
            reconstitute(zf, where, manifest)
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise SystemExit("invalid or damaged offline-bundle.zip (%s)" % exc)

    root_name = (manifest.get("strata_root") or {}).get("name")
    if (isinstance(root_name, str) and root_name
            and os.path.basename(root_name) == root_name
            and root_name not in (".", "..")):
        candidate_root = os.path.join(where["app"], root_name)
        if path_is_under(candidate_root, where["app"]) and os.path.isdir(candidate_root):
            term_root = os.path.join(candidate_root, "terminal")
            new_root = term_root if os.path.isfile(os.path.join(term_root, "setup.py")) else candidate_root
        else:
            new_root = None
    else:
        new_root = None

    placed = place_models(here, where)
    fix_copied_settings(where, manifest, new_root)
    write_state(where, manifest, new_root)
    probe_venv(where, manifest, new_root)
    load_container_images(where, manifest, base)
    report(where, manifest, placed, new_root)


if __name__ == "__main__":
    main()
'''

OFFLINE_DENY_COMMANDS = (
    "curl", "curl.exe", "wget", "wget.exe",
    "ftp", "ftp.exe", "tftp", "tftp.exe", "telnet", "telnet.exe",
    "nc", "ncat", "socat",
    "ssh", "ssh.exe", "scp", "scp.exe", "sftp", "sftp.exe", "rsync",
    "Invoke-WebRequest", "invoke-webrequest", "Invoke-RestMethod", "invoke-restmethod",
    "iwr", "irm",
    "git push", "git pull", "git fetch", "git clone", "git ls-remote", "git submodule update",
    "npm install", "npm i", "npm add", "npm ci", "npm update", "npx",
    "yarn install", "yarn add", "yarn upgrade", "pnpm install", "pnpm add", "pnpm update",
    "pip install", "pip3 install", "pip download", "pip3 download",
    "python -m pip install", "python3 -m pip install", "py -m pip install",
    "uv add", "uv sync", "uv pip install",
    "poetry install", "poetry add", "poetry update", "conda install", "conda create",
    "cargo install", "go install", "gem install",
    "choco install", "winget install", "apt install", "apt-get install", "dotnet tool install",
)

# tools baked into the sandbox image; ripgrep is absent because the linux musl
# rg binary is copied in below, the .NET SDKs are absent because debian bookworm
# carries no dotnet packages, and network utilities are deliberately absent so
# nothing inside the container can probe or reach a network
SANDBOX_APT_PACKAGES = [
    # version control and search
    "git",
    "tree",
    # python
    "python3",
    "python3-pip",
    "python3-venv",
    "python3-dev",
    # build tools (needed for packages with native extensions)
    "gcc",
    "g++",
    "make",
    "cmake",
    "ninja-build",
    "pkgconf",
    # C/C++ extended toolchain
    "clang",
    "clang-format",
    "clang-tidy",
    "cppcheck",
    "gdb",
    "libssl-dev",
    "libffi-dev",
    # data and files
    "jq",
    "sqlite3",
    "unzip",
    "zip",
    "xxd",
    # media and documents
    "ffmpeg",
    "imagemagick",
    "poppler-utils",
    # process and debug
    "procps",
    "lsof",
    "strace",
    "shellcheck",
]

SANDBOX_DOCKERFILE = (
    "FROM debian:bookworm-slim\n"
    "RUN useradd -m sandbox && apt-get update \\\n"
    "    && apt-get install -y --no-install-recommends ca-certificates wget \\\n"
    + "".join("        %s \\\n" % pkg for pkg in SANDBOX_APT_PACKAGES) +
    "    && rm -rf /var/lib/apt/lists/*\n"
    "COPY opencode /usr/local/bin/opencode\n"
    "COPY rg /usr/local/bin/rg\n"
    "ENV HOME=/home/sandbox\n"
    "USER sandbox\n"
    "WORKDIR /workspace\n"
    "ENTRYPOINT [\"opencode\"]\n"
)

WSL_RELAY_PY = '''
import os
import socket
import socketserver
import sys
import threading

SOCK_DIR = sys.argv[1] if len(sys.argv) > 1 else "/run/strata-coder-wsl"
MODEL_PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080
if not (1 <= MODEL_PORT <= 65535):
    raise SystemExit("invalid model port: %d" % MODEL_PORT)
SOCK_PATH = os.path.join(SOCK_DIR, "relay.sock")


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        # mirrored networking shares the Windows loopback, so the Strata endpoint is 127.0.0.1
        try:
            self.request.settimeout(300)
            up = socket.create_connection(("127.0.0.1", MODEL_PORT), timeout=10)
            up.settimeout(300)
        except Exception:
            return

        def pump(src, dst):
            try:
                while True:
                    data = src.recv(65536)
                    if not data:
                        break
                    dst.sendall(data)
            except Exception:
                pass
            try:
                dst.shutdown(socket.SHUT_WR)
            except Exception:
                pass

        try:
            thread = threading.Thread(target=pump, args=(up, self.request))
            thread.daemon = True
            thread.start()
            pump(self.request, up)
            thread.join(timeout=3)
        finally:
            for sock in (up, self.request):
                try:
                    sock.close()
                except Exception:
                    pass


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


if os.path.islink(SOCK_DIR):
    raise SystemExit("refusing symlinked socket dir: %s" % SOCK_DIR)
os.makedirs(SOCK_DIR, mode=0o700, exist_ok=True)
if os.path.islink(SOCK_DIR):
    raise SystemExit("refusing symlinked socket dir: %s" % SOCK_DIR)
os.chmod(SOCK_DIR, 0o700)
try:
    os.unlink(SOCK_PATH)
except OSError:
    pass

old_umask = os.umask(0o077)
try:
    server = Server(SOCK_PATH, Handler)
finally:
    os.umask(old_umask)
os.chmod(SOCK_PATH, 0o600)
server.serve_forever()
'''

# wsl.exe re-parses the command line it forwards to a distro (and can expand $ and split on
# spaces), so the project path and the JSON env block never appear as arguments: the wrapper is a
# pushed script that base64-decodes the extra nspawn options, one per line, from WSL_EXTRAS_PATH and
# assembles them. Only the container command (launcher path, numeric port, sanitized mount) stays
# on the wsl.exe command line.
WSL_NSPAWN_WRAPPER = (
    "#!/bin/bash\n"
    "export SYSTEMD_NSPAWN_UNIFIED_HIERARCHY=1\n"
    "base=(--directory=%(rootfs)s --machine=strata-coder --register=no --private-network "
    "--bind=%(relay)s:%(relay)s)\n"
    "extras=()\n"
    "if [ -s '%(extras)s' ]; then\n"
    "  while IFS= read -r line; do\n"
    "    if [ -n \"$line\" ]; then extras+=(\"$(printf '%%s' \"$line\" | base64 -d)\"); fi\n"
    "  done < '%(extras)s'\n"
    "fi\n"
    "exec systemd-nspawn \"${base[@]}\" \"${extras[@]}\" -- \"$@\"\n"
)

# wsl.exe re-parses the command line it hands to a distro and expands $ variables on the way in,
# so everything a container command needs lives in these pushed files, never in an inline
# "sh -c" argument. The port arrives as argument 1.

# argument 2 is the mounted project folder: systemd-nspawn has no --working-directory option and
# its --chdir= needs systemd 257, so the working directory is set inside this script instead.
WSL_LAUNCHER_SH = '''#!/bin/sh
cd "$2" || exit 1
socat TCP-LISTEN:"$1",bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/run/strata-coder-wsl/relay.sock &
SPID=$!
sleep 1
runuser -u sandbox -- env HOME=/home/sandbox opencode --standalone
RC=$?
kill $SPID 2>/dev/null
exit $RC
'''

WSL_PROBE_SH = '''#!/bin/sh
socat TCP-LISTEN:"$1",bind=127.0.0.1,fork,reuseaddr UNIX-CONNECT:/run/strata-coder-wsl/relay.sock &
SPID=$!
sleep 1
python3 -c "import sys, urllib.request; key = sys.argv[2] if len(sys.argv) > 2 else ''; hdr = {'Authorization': 'Bearer ' + key} if key else {}; urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:%d/v1/models' % int(sys.argv[1]), headers=hdr), timeout=10).read(64)" "$1" "$2"
RC=$?
kill $SPID 2>/dev/null
exit $RC
'''

STRATA_SANDBOX_DOCKERFILE = (
    "FROM debian:bookworm-slim\n"
    "RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \\\n"
    "    ca-certificates python3 python3-numpy python3-jinja2 python3-regex python3-yaml \\\n"
    "    python3-tqdm python3-requests python3-pil python3-psutil python3-markupsafe \\\n"
    "    python3-certifi python3-urllib3 python3-idna python3-charset-normalizer \\\n"
    "    libgomp1 libatomic1 libnuma1 zlib1g procps socat \\\n"
    "    && rm -rf /var/lib/apt/lists/*\n"
    "RUN useradd -m -s /bin/bash sandbox\n"
    "ENV NVIDIA_VISIBLE_DEVICES=all \\\n"
    "    NVIDIA_DRIVER_CAPABILITIES=compute,utility \\\n"
    "    PYTHONUNBUFFERED=1 \\\n"
    "    PYTHONIOENCODING=utf-8\n"
    "WORKDIR /strata\n"
)

WSL_STRATA_REVERSE_RELAY_PY = '''#!/usr/bin/env python3
"""Host-side WSL reverse relay: accepts TCP on 127.0.0.1:<port> in the WSL host
and forwards each connection to the Unix socket inside /run/strata-coder-wsl/strata.sock
exposed by the isolated systemd-nspawn Strata container."""
import os
import socket
import sys
import threading

SOCK_DIR = sys.argv[1] if len(sys.argv) > 1 else "/run/strata-coder-wsl"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080
if not (1 <= PORT <= 65535):
    raise SystemExit("invalid port: %d" % PORT)
SOCK_PATH = os.path.join(SOCK_DIR, "strata.sock")


def pump(src, dst):
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                break
            dst.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def bridge(client):
    upstream = None
    try:
        client.settimeout(300)
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        upstream.settimeout(30)
        upstream.connect(SOCK_PATH)
        upstream.settimeout(300)
        t1 = threading.Thread(target=pump, args=(client, upstream), daemon=True)
        t2 = threading.Thread(target=pump, args=(upstream, client), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
    except OSError:
        pass
    finally:
        for sock in (client, upstream):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


if os.path.islink(SOCK_DIR):
    raise SystemExit("refusing symlinked socket dir: %s" % SOCK_DIR)
os.makedirs(SOCK_DIR, mode=0o700, exist_ok=True)
if os.path.islink(SOCK_DIR):
    raise SystemExit("refusing symlinked socket dir: %s" % SOCK_DIR)
os.chmod(SOCK_DIR, 0o700)
server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", PORT))
server.listen(64)
while True:
    conn, _ = server.accept()
    threading.Thread(target=bridge, args=(conn,), daemon=True).start()
'''

WSL_STRATA_LAUNCHER_SH = (
    "#!/bin/sh\n"
    "set -e\n"
    "PORT=\"$1\"\n"
    "CFG=\"$2\"\n"
    "rm -f /run/strata-coder-wsl/strata.sock\n"
    "socat UNIX-LISTEN:/run/strata-coder-wsl/strata.sock,fork,reuseaddr,unlink-early,mode=600 "
    "TCP-CONNECT:127.0.0.1:\"$PORT\" &\n"
    "cd /strata\n"
    "exec python3 /strata/serve/server.py --engine strata --config \"$CFG\" --port \"$PORT\" --host 127.0.0.1\n"
)

SANDBOX_NETWORK = "strata-coder-sandbox"

SANDBOX_IMAGE = "strata-coder-opencode"

SANDBOX_IMAGE_REVISION = "r2"

SANDBOX_CONTAINER = "strata-coder-opencode"

SANDBOX_HOME_VOLUME = "strata-coder-opencode-home"

SANDBOX_RELAY = "strata-coder-relay"

SANDBOX_RELAY_IMAGE = "alpine/socat:latest"

SANDBOX_RELAY_PORT = 8080

STRATA_SANDBOX_IMAGE = "strata-coder-strata"

STRATA_SANDBOX_IMAGE_REVISION = "r1"

STRATA_SANDBOX_CONTAINER = "strata-coder-strata"

STRATA_SANDBOX_HOST_RELAY = "strata-coder-strata-relay"

WSL_ROOTFS = "/var/lib/machines/strata-coder"

WSL_HOME = "/var/lib/machines/strata-coder-home"

WSL_RELAY_DIR = "/run/strata-coder-wsl"

WSL_RELAY_UNIT = "strata-coder-wsl-relay"

WSL_STRATA_UNIT = "strata-coder-wsl-strata"

WSL_STRATA_RELAY_UNIT = "strata-coder-wsl-strata-relay"

WSL_STRATA_MACHINE = "strata-coder-strata"

WSL_SANDBOX_USER = "sandbox"

WSL_SCRIPT_DIR = "/usr/local/lib/strata-wsl"

WSL_LAUNCHER_PATH = WSL_SCRIPT_DIR + "/launch.sh"

WSL_STRATA_LAUNCHER_PATH = WSL_SCRIPT_DIR + "/launch-strata.sh"

WSL_PROBE_PATH = WSL_SCRIPT_DIR + "/probe.sh"

# the nspawn wrappers and their base64 mount-option files live in the root-owned
# script dir, never in world-writable /tmp: they are written and read back by root,
# so a plain user of a shared WSL distro must not be able to tamper with them
WSL_NSPAWN_SCRIPT = WSL_SCRIPT_DIR + "/nspawn.sh"

WSL_EXTRAS_PATH = WSL_SCRIPT_DIR + "/extras.txt"

WSL_STRATA_NSPAWN_SCRIPT = WSL_SCRIPT_DIR + "/strata-nspawn.sh"

WSL_STRATA_EXTRAS_PATH = WSL_SCRIPT_DIR + "/strata-extras.txt"

WSL_DEBIAN_SUITE = "bookworm"

WSL_DEBIAN_MIRROR = "http://deb.debian.org/debian"

WSL_DISTRO_ENV = "STRATA_WSL_DISTRO"

PINNED_STRATA = "v0.2.29"

STRATA_REPO = "Niko1221/Strata"

# strata-coder's own repository and version stamp. CODER_VERSION is the single source of
# truth for self-update: bump it here, tag the repo with the same value, and publish a
# GitHub release; the quiet daily check and -Update compare against that tag. Each release
# also carries the strata_coder.zip asset (a flat "git archive --format=zip" of the tagged
# tree) that the README's single-line install downloads via releases/latest/download.
CODER_REPO = "ggilman/strata_coder"

CODER_VERSION = "v1.0.2"

MIN_VRAM_MIB = 11500

MIN_DRIVER = 580

MIN_COMPUTE_CAP = 7.5

MTP_GB = 8

MARGIN = 1.15

LOAD_MINUTES = 15

SLACK_GB = 1

SETUP_MINUTES = 6

KV_BYTES_PER_WEIGHT = {"int8": 1.0625, "k8v4": 0.8125, "q4_0": 0.5625}

COMFORTABLE_HEADROOM_GB = 8

TIGHT_HEADROOM_GB = 2

# below this RAM the budget variants (Unsloth) keep only part of their experts in RAM and read
# the rest from the SSD, which is much slower than the smaller quantizations held entirely in RAM
SSD_BUDGET_RAM_GB = 80

# Isolation: none = nothing extra; local = host-side policies around OpenCode; docker / podman =
# OpenCode inside a container with no internet; wsl = the same container wall run by systemd-nspawn
# inside a systemd-enabled WSL 2 distro on Windows, with no container engine installed at all.
ISOLATION_CHOICES = ["none", "local", "docker", "podman", "wsl"]

STRATA_ISOLATION_CHOICES = ["none", "docker", "podman", "wsl"]

CONTAINER_ISOLATIONS = ("docker", "podman")

LOG_KEEP = 20

DEFAULT_PORT = 8080

PORT_MIN = 1

PORT_MAX = 65535

DEFAULT_CONTEXT_LIMIT = 131072

MAX_OUTPUT_LIMIT = 32768

MIN_OUTPUT_LIMIT = 256
