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
import json
import os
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
BASE_REPO = "https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF/resolve/main"
ADAPTER_URL = ("https://huggingface.co/harness-hub/Qwen3.8-27B-opencode-adapted-GGUF/resolve/main/"
               "Qwen3.8-27B-opencode-lora-F16.gguf")
ADAPTER = "Qwen3.8-27B-opencode-lora-F16.gguf"
# Size in GB and where it comes from. The UD- builds are Unsloth's and fit wholly on a 12 GB card (serve with
# --context 32768): far faster than a model split with the CPU, rougher than the 4-bit the adapter was tested near.
UNSLOTH_REPO = "https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/main"
QUANTS = {"Q4_K_M": (18.1, BASE_REPO), "Q8_0": (26.6, BASE_REPO),
          "UD-IQ3_XXS": (10.2, UNSLOTH_REPO), "UD-Q2_K_XL": (9.3, UNSLOTH_REPO)}
ALIAS = "qwen3.8-opencode"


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


def download(url, dest):
    """Resumable: curl picks up a partial file. On Windows, --ssl-no-revoke because a TLS-inspecting proxy's
    certificate often has no reachable revocation list; the certificate itself is still verified."""
    if os.path.isfile(dest) and not os.path.isfile(dest + ".part"):
        say(f"  have {os.path.basename(dest)}")
        return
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
    flavour = "cpu-x64" if args.cpu else "cuda-13.5-x64"
    llama_dir = os.path.join(HOME, "llama-" + LLAMA_BUILD + "-" + flavour)
    if not os.path.isfile(os.path.join(llama_dir, "llama-server.exe" if os.name == "nt" else "llama-server")):
        if os.name != "nt":
            sys.exit("Only Windows builds are fetched here; on Linux, install llama.cpp and pass its folder with --llama.")
        zips = [f"llama-{LLAMA_BUILD}-bin-win-{flavour}.zip"] + ([] if args.cpu else ["cudart-llama-bin-win-cuda-13.5-x64.zip"])
        for name in zips:
            path = os.path.join(HOME, name)
            download(f"{LLAMA_RELEASE}/{name}", path)
            with zipfile.ZipFile(path) as z:
                z.extractall(llama_dir)
            os.remove(path)
    base = f"Qwen3.8-27B-{args.quant}.gguf"
    size, repo = QUANTS[args.quant]
    say(f"Base model {base} ({size} GB) and the adapter (0.3 GB):")
    download(f"{repo}/{base}", os.path.join(HOME, base))
    download(ADAPTER_URL, os.path.join(HOME, ADAPTER))
    save_state({"llama": llama_dir, "base": os.path.join(HOME, base), "adapter": os.path.join(HOME, ADAPTER)})
    say("Ready. Start it with: python opencode-adapter.py serve")


def serve(args):
    state = load_state()
    llama = args.llama or state.get("llama")
    if not llama or not state.get("base"):
        downloading = os.path.isdir(HOME) and any(name.endswith(".part") for name in os.listdir(HOME))
        sys.exit("Still downloading: run serve once fetch finishes." if downloading
                 else "Nothing fetched yet: python opencode-adapter.py fetch")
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
