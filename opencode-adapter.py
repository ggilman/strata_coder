"""Try the OpenCode harness adapter: Qwen3.8-27B with Hugging Face's RL-trained OpenCode LoRA, served by llama.cpp.

    python opencode-adapter.py fetch [--quant Q4_K_M|Q8_0|UD-IQ3_XXS|UD-Q2_K_XL] [--cpu]
    python opencode-adapter.py serve [--port 8090] [--context 65536] [--thinking]
    python opencode-adapter.py status

Strata's engine runs the Qwen3.8-Flash-Next family (mixture-of-experts) and has no LoRA support, so this runs beside
it, not inside it: plain llama.cpp on its own port. Wingman's Strata provider then reaches it with
STRATA_ENDPOINT=http://127.0.0.1:<port>/v1 (or Settings > Other providers > Strata).

The adapter (harness-hub/Qwen3.8-27B-opencode-adapted-GGUF) was trained with thinking off, against BF16 weights:
Q8_0 is closest to that, Q4_K_M fits a 12 GB card better. Neither has been evaluated by its authors through llama.cpp.
Experimental: a temporary branch to measure it against Flash-Next before anything here depends on it.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

APP_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"), "strata-coder")
HOME = os.path.join(APP_DIR, "opencode-adapter")
STATE = os.path.join(HOME, "state.json")

LLAMA_BUILD = "b12728"
LLAMA_RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}"
# Each repository at a fixed revision, not main: main moves (ggml-org replaced Q4_K_M on 2026-12-01), and the
# hashes below are the files at these revisions, as Hugging Face lists them (lfs sha256), checked 2026-12-03.
BASE_REPO = "https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF/resolve/c1869413dece09109e55b7dcc2c77ef382b0d0bd"
ADAPTER_URL = ("https://huggingface.co/harness-hub/Qwen3.8-27B-opencode-adapted-GGUF/resolve/"
               "0813faafaa731ddd4540f24cbe96f708fda33bc8/Qwen3.8-27B-opencode-lora-F16.gguf")
ADAPTER = "Qwen3.8-27B-opencode-lora-F16.gguf"
# Size in GB and where it comes from. The UD- builds are Unsloth's and fit wholly on a 12 GB card (serve with
# --context 32768): far faster than a model split with the CPU, rougher than the 4-bit the adapter was tested near.
UNSLOTH_REPO = "https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/4af51b3542f775b0a8e4b310bfb3f17e01c306c9"
QUANTS = {"Q4_K_M": (18.1, BASE_REPO), "Q8_0": (26.6, BASE_REPO),
          "UD-IQ3_XXS": (10.2, UNSLOTH_REPO), "UD-Q2_K_XL": (9.3, UNSLOTH_REPO)}
ALIAS = "qwen3.8-opencode"

# The SHA-256 every download must have, from the publishers (checked 2026-12-03): the model files as Hugging Face
# lists them at the revisions above, the llama.cpp zips as GitHub lists them for release b12728. The local copies
# fetched on 2026-11-25 hashed the same. A file that does not match is refused. None = not pinned: fetch refuses
# the file unless its hash is given with --sha256 NAME=HEX, and prints the hash it found.
PINS = {
    "Qwen3.8-27B-opencode-lora-F16.gguf": "46bfab85a002fdc4366895c88e50d6f692b176fecabe1a3cced37b44a89815b3",
    "Qwen3.8-27B-Q4_K_M.gguf": "d15d4b6de55f662ac40e867702d31afe738d032fa06b829b2b1a21a49d4a48ee",
    "Qwen3.8-27B-UD-IQ3_XXS.gguf": "c0b7c3038681ed2e3040456c1dd45f9858b6c2290bed172c70388a94874f3eee",
    "Qwen3.8-27B-Q8_0.gguf": "6bc9e7220d8400574fd62df25f04a961cb5cbb0d766cf0118c21c36c0059c35a",
    "Qwen3.8-27B-UD-Q2_K_XL.gguf": "18f1187f38e7994b05c08cb45c674b90b7f17523687c83a4614fe493f7ea739d",
    f"llama-{LLAMA_BUILD}-bin-win-cuda-13.5-x64.zip": "dc4a26a3b6c8b5c8a5437963e3dd7edd0a6ac4d1e585306291f5bb4d8ee235cd",
    f"llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip": "a8ace09d44bb10e2617268c55c3f2db0e0adeedd9c1ba722969920665a3ae698",
    "cudart-llama-bin-win-cuda-13.5-x64.zip": "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba",
}


def say(text):
    print(text, flush=True)


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(HOME, exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expected_hash(name, given):
    value = (given or {}).get(name) or PINS.get(name)
    return value.lower() if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value) else None


def check(path, given, state):
    """Stop unless the file has its pinned SHA-256; a file that fails is removed. The result is remembered by size
    and modified time, so serve can tell a file changed without hashing it again."""
    name = os.path.basename(path)
    want = expected_hash(name, given)
    say(f"  checking {name}")
    got = sha256_of(path)
    if not want:
        os.remove(path)
        sys.exit(f"{name} is not pinned (opencode-adapter.py PINS); it was removed. Its SHA-256 is {got}.\n"
                 f"Check that against the publisher, then pass --sha256 {name}={got} or add it to PINS.")
    if got != want:
        os.remove(path)
        sys.exit(f"{name} does not match its pinned SHA-256 (pinned {want}, downloaded {got}); it was removed.")
    stat = os.stat(path)
    state.setdefault("verified", {})[path] = {"size": stat.st_size, "mtime": stat.st_mtime, "sha256": got}


def still_verified(path, state):
    """serve: the file is the one fetch checked (same size and time), or it is hashed again against its pin."""
    record = (state.get("verified") or {}).get(path)
    if not record or not os.path.isfile(path):
        return False
    stat = os.stat(path)
    if record.get("size") == stat.st_size and abs(record.get("mtime", 0) - stat.st_mtime) < 0.001:
        return True
    return sha256_of(path) == record.get("sha256")


def network_disabled():
    if os.environ.get("STRATA_CODER_NO_NETWORK", "").strip() == "1":
        return True
    try:
        with open(os.path.join(APP_DIR, "setup.json"), encoding="utf-8-sig") as f:
            return bool(json.load(f).get("noNetwork"))
    except (OSError, ValueError, AttributeError):
        return False


def download(url, dest):
    """Resumable: curl picks up a partial file. On Windows, --ssl-no-revoke because a TLS-inspecting proxy's
    certificate often has no reachable revocation list; the certificate itself is still verified."""
    if os.path.isfile(dest) and not os.path.isfile(dest + ".part"):
        say(f"  have {os.path.basename(dest)}")
        return
    if network_disabled():
        sys.exit(f"{os.path.basename(dest)} is not here and strata-coder's no-network switch is on.")
    say(f"  downloading {os.path.basename(dest)}")
    part = dest + ".part"
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if curl:
        args = [curl, "-L", "--fail", "-C", "-", "-o", part, url]
        if os.name == "nt":
            args.insert(1, "--ssl-no-revoke")
        if subprocess.run(args).returncode != 0:
            sys.exit(f"Download failed: {url}")
    else:
        urllib.request.urlretrieve(url, part)
    os.replace(part, dest)


def fetch(args):
    os.makedirs(HOME, exist_ok=True)
    given = dict(item.split("=", 1) for item in (args.sha256 or []) if "=" in item)
    state = load_state()
    flavour = "cpu-x64" if args.cpu else "cuda-13.5-x64"
    llama_dir = os.path.join(HOME, "llama-" + LLAMA_BUILD + "-" + flavour)
    llama_ok = state.get("llama_verified") == llama_dir and os.path.isfile(
        os.path.join(llama_dir, "llama-server.exe" if os.name == "nt" else "llama-server"))
    if not llama_ok:
        if os.name != "nt":
            sys.exit("Only Windows builds are fetched here; on Linux, install llama.cpp and pass its folder with --llama.")
        shutil.rmtree(llama_dir, ignore_errors=True)   # a copy from before the zips were checked is not trusted
        zips = [f"llama-{LLAMA_BUILD}-bin-win-{flavour}.zip"] + ([] if args.cpu else ["cudart-llama-bin-win-cuda-13.5-x64.zip"])
        for name in zips:
            path = os.path.join(HOME, name)
            download(f"{LLAMA_RELEASE}/{name}", path)
            check(path, given, {})
            with zipfile.ZipFile(path) as z:
                z.extractall(llama_dir)
            os.remove(path)
        state["llama_verified"] = llama_dir
    base = f"Qwen3.8-27B-{args.quant}.gguf"
    size, repo = QUANTS[args.quant]
    say(f"Base model {base} ({size} GB) and the adapter (0.3 GB):")
    for url, name in ((f"{repo}/{base}", base), (ADAPTER_URL, ADAPTER)):
        path = os.path.join(HOME, name)
        download(url, path)
        check(path, given, state)
    state.update({"llama": llama_dir, "base": os.path.join(HOME, base), "adapter": os.path.join(HOME, ADAPTER)})
    save_state(state)
    say("Ready. Start it with: python opencode-adapter.py serve")


def serve(args):
    state = load_state()
    llama = args.llama or state.get("llama")
    if not llama or not state.get("base"):
        downloading = os.path.isdir(HOME) and any(name.endswith(".part") for name in os.listdir(HOME))
        sys.exit("Still downloading: run serve once fetch finishes." if downloading
                 else "Nothing fetched yet: python opencode-adapter.py fetch")
    if not args.llama and state.get("llama_verified") != llama:
        sys.exit("The llama.cpp build was fetched before downloads were checked: run fetch again (it re-downloads "
                 "and checks it), or pass your own build with --llama.")
    for key in ("base", "adapter"):
        if not still_verified(state[key], state):
            sys.exit(f"{state[key]} is not the file fetch checked (changed, or fetched before downloads were "
                     "checked): run fetch again.")
    server = os.path.join(llama, "llama-server.exe" if os.name == "nt" else "llama-server")
    command = [
        server,
        "-m", state["base"],
        "--lora", state["adapter"],
        "--alias", ALIAS,
        "-c", str(args.context),
        "--host", "127.0.0.1",
        "--port", str(args.port),
        "--jinja",
        # Off as in training and evaluation: on, it is no more accurate at about six times the tokens.
        "--reasoning", "on" if args.thinking else "off",
        # The context's memory at 8-bit, about half the VRAM, so more of the model fits on the card.
        *(["-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"] if args.kv8 else []),
    ]
    say("Starting: " + " ".join(command))
    say(f"Point Wingman at it: set STRATA_ENDPOINT=http://127.0.0.1:{args.port}/v1  (model id {ALIAS})")
    sys.exit(subprocess.run(command).returncode)


def status(_args):
    state = load_state()
    if not state:
        say("Not fetched.")
        return
    for key in ("llama", "base", "adapter"):
        path = state.get(key, "")
        say(f"{key:8} {'ok ' if os.path.exists(path) else 'MISSING'} {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download llama.cpp, the base model and the adapter")
    f.add_argument("--quant", choices=list(QUANTS), default="Q4_K_M")
    f.add_argument("--cpu", action="store_true", help="the CPU build of llama.cpp (no NVIDIA card)")
    f.add_argument("--sha256", action="append", metavar="NAME=HEX",
                   help="the publisher's SHA-256 for a file PINS leaves unpinned (repeat for each file)")
    f.set_defaults(run=fetch)
    s = sub.add_parser("serve", help="serve the adapted model, OpenAI-compatible")
    s.add_argument("--port", type=int, default=8090, help="beside Strata's 8080, so both can run")
    s.add_argument("--context", type=int, default=65536)
    s.add_argument("--thinking", action="store_true", help="thinking on (the adapter was trained with it off)")
    s.add_argument("--kv8", action="store_true", help="keep the context at 8-bit to fit more of the model on the GPU")
    s.add_argument("--llama", help="a llama.cpp folder to use instead of the fetched one")
    s.set_defaults(run=serve)
    st = sub.add_parser("status", help="what has been fetched")
    st.set_defaults(run=status)
    args = ap.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
