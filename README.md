# strata-coder

This tool runs a local AI coding assistant: [OpenCode](https://opencode.ai), backed by a local model served by
[Strata](https://github.com/Niko1221/Strata) - **Qwen3.8-Flash-Next** (plus its Coder and Swift fine-tunes and the
Unsloth Dynamic builds) or the newer **Qwen4-35B-A3B** family; `-Family` picks the model and the table below lists
every supported variant. OpenCode is optional: Strata can run on its own (uncheck **Start
OpenCode** in the setup menu, or use `-NoOpencode` - runs then end holding the server, whose local endpoint
`http://127.0.0.1:<port>/v1` you can call as an OpenAI/Anthropic API). And `-MakeOffline` builds an offline
installer bundle - burn it to a DVD and reconstitute everything on a machine with no network access at all
(see "The offline bundle" below). Two **independent Isolation switches** put OpenCode, the Strata server, or
both into a container with no internet (see "Isolation" below). Everything installs per-user, so no admin
rights and no Docker are needed. Every security measure the tool implements — key handling and rotation,
download and model integrity checks, sandboxing, and the split between what the tool covers and what
belongs to the environment — is documented in [SECURITY.md](SECURITY.md).

## Install (once)

1. Install Python 3.9+ if you don't have it (the standard installer from python.org includes
   tkinter, which the GUI menus use; this project was tested with 3.12). Then clone this repo to a
   permanent location, e.g.:

   ```
   git clone https://github.com/ggilman/strata_coder.git D:\tools\strata_coder
   ```

2. Run the setup once, from PowerShell, Git Bash, or Command Prompt:

   ```
   python D:\tools\strata_coder\strata-coder.py -Setup
   ```

   It checks the PC, then opens the setup menu — a GUI window when the machine can display one,
   otherwise a box-drawing console menu (see "The `-Setup` menu" below). With the GUI the command
   finishes right away and the window opens in the background: press **OK** and the install runs in
   its own console window — Strata and OpenCode get installed, the model gets downloaded, and your
   answers get saved; it stops without starting the server or opening OpenCode. Closing the window
   or pressing Cancel changes nothing. In the console menu the questions are asked in the terminal
   and the install follows directly. Either way, open a new shell window afterwards if you added
   the `scode` shortcut, and run `scode` to start using it.

The repo is three scripts that must stay in the same folder — `strata-coder.py` (the command
itself), `setup.py` (the setup menu, its GUI, and all the menu text), and `status.py` (the status
dashboard and its GUI) — plus the `sc_*.py` companion modules `strata-coder.py` imports
(`sc_data.py`, `sc_console.py`, `sc_paths.py`, `sc_util.py`, `sc_server.py`, `sc_system.py`,
`sc_sandbox.py`, `sc_cli.py`, `sc_install.py`, `sc_offline.py`). Keep every file in one folder;
do not move the companions into a subfolder. Because you cloned the repo, `strata-coder -Update`
later refreshes these scripts too — no re-clone needed.

**Or skip git entirely and install from the release zip in a single line.** From PowerShell this
downloads the `strata_coder.zip` asset of the newest release (a flat archive - the scripts sit at
its root), unpacks it into `%USERPROFILE%\strata_coder`, and runs the setup:

```
curl.exe -sSL https://github.com/ggilman/strata_coder/releases/latest/download/strata_coder.zip -o $env:TEMP\strata_coder.zip; Expand-Archive $env:TEMP\strata_coder.zip $env:USERPROFILE\strata_coder -Force; python $env:USERPROFILE\strata_coder\strata-coder.py -Setup
```

`curl.exe` (not the `curl` alias) so it works in every PowerShell; point the destination at another
folder if you prefer. `-Update` works the same from a zip install: with no `.git` present it swaps
in the newer release archive's scripts instead of running `git pull --ff-only`. Every release
carries the `strata_coder.zip` asset (a flat `git archive` of the tagged tree) that this line uses.

## Daily use

Open a terminal (Git Bash, PowerShell, or Command Prompt), change to the project folder you want
OpenCode to work on, and run:

```
cd D:\path\to\my-project
scode
```

`scode` starts the server if needed and opens OpenCode in the current folder; when you quit
OpenCode the server stops and RAM/VRAM are freed. Every command in the table below works the same
way through `scode`. If **Start OpenCode** is unchecked in the setup menu, `scode` instead ends with
a small window holding the server — the command returns right away, the window names the endpoint
(`http://127.0.0.1:<port>/v1`, callable as an OpenAI/Anthropic API), and Close stops the server.

If you skipped the shortcut, run the full path instead (`python D:\...\strata_coder\strata-coder.py`),
put the `strata_coder` folder on your user PATH and type `strata-coder`, or add the shortcut later
with `strata-coder -Alias`. `-Alias -AliasShell cmd`, `-Alias -AliasShell powershell`, and
`-Alias -AliasShell bash` force a specific shell when detection picks the wrong one (`zsh` also
works, and `auto` is the default).

| Command | What it does |
|---|---|
| `strata-coder` | Sets up whatever is missing, starts the server, and opens OpenCode in the current folder |
| `strata-coder -CheckOnly` | Shows the specs, the chosen model, disk space, and what is installed. Changes nothing |
| `strata-coder -NoLaunch` | Sets up and starts the server only |
| `strata-coder -NoOpencode` | Same as leaving Start OpenCode unchecked in the setup menu: OpenCode is never checked for or installed, OpenCode isolation is ignored (Strata isolation still applies), and a run ends with a small window holding the server instead of OpenCode (its Close button stops the server); `-StartOpencode` forces it back on for the run |
| `strata-coder -MakeOffline` | Builds an offline installer bundle (GUI window, console with `-NoGui`): check boxes for the Strata install, OpenCode, ripgrep, the container & WSL assets, and every model folder found on this PC — all checked by default, uncheck any to leave out; a checked piece not on this PC is downloaded. The `-Dest` output folder (default `Documents\strata-offline-bundle`) gets one `offline-bundle.zip` (everything except the models), the chosen model folders copied loose beside it, and `reconstruct.py` — burn or copy the whole folder to media and reconstitute it on a machine with no network (see "The offline bundle" below) |
| `strata-coder -Stop` | Stops the Strata server, including a containerized one and its relays |
| `strata-coder -Status` | Live dashboard of the running server: tokens/sec for the current answer plus the average over all answers, context use, GPU/RAM, uptime — in a GUI window when the machine can display one, otherwise refreshing in place in the console (Ctrl+C or closing the window quits) |
| `python status.py [port]` | Opens the status dashboard directly; port defaults to the saved one |
| `strata-coder -RotateApiKey` | Generates a fresh API key for the local server right away (the first-run suggestion already rotates every 90 days); after rotating, paste the new key from `%LOCALAPPDATA%\strata-coder\api_key` into Strata's web interface **About** page |
| `strata-coder -Tune` | Tunes the chosen model with Strata's auto-tuner (`thorough` by default, or `-Tune quick`) even if already configured |
| `strata-coder -Update` | Moves strata-coder itself, Strata, OpenCode, and ripgrep to their newest releases. The self-update is a `git pull --ff-only` in a cloned folder (local edits are never clobbered; the run restarts on the new code) and a release-archive swap for installs without a `.git`. Ordinary runs check quietly once a day and print a one-line hint when a newer Strata or strata-coder exists |
| `strata-coder -Setup` | Setup-parameter menu (see below), then installs and configures everything and stops. Opens the GUI menu automatically when the machine can display one |
| `python setup.py` | Opens the GUI setup window directly — same parameters as `-Setup` |
| `strata-coder -NoGui` | Force the console versions of the setup menu and status dashboard |
| `strata-coder -DataDir E:\models` | Puts the model files somewhere specific |
| `strata-coder -Family coder -Model IQ1_M` | Overrides the automatic model choice |
| `strata-coder -Context 65536` / `-Port 8081` | Sets the context size and server port |
| `strata-coder -Kv q4_0` | Sets the KV cache quant: `int8` (default), `k8v4`, or `q4_0` |
| `strata-coder -Isolation docker` | Keeps OpenCode away from the internet (`none` / `local` / `docker` / `podman` / `wsl`) — the same choice as setup's OpenCode Isolation, applied to the run; add `-Setup` to save it |
| `strata-coder -StrataIsolation docker` | Runs the **Strata server itself** in a container (`none` / `docker` / `podman` / `wsl`) — a second switch, independent of `-Isolation`, so either one or both halves can be jailed; add `-Setup` to save it |
| `strata-coder -Alias` | Adds the permanent `scode` alias to the calling shell |
| `strata-coder -Alias -AliasShell powershell` | Writes the `scode` alias for a chosen shell: `auto` (default), `cmd`, `powershell`, `bash`, or `zsh` |
| `strata-coder -Setup -NoAlias` | Console `-Setup` that skips the `scode` shortcut question |
| `strata-coder -Help` | Shows all options (`--help` also works) |

## The `-Setup` menu

`strata-coder -Setup` asks the setup parameters one by one through a menu: a **GUI window** when the machine can
display one, otherwise a console menu with box-drawing frames, built from the shared menu text in
`setup.py` — nothing extra to download.
Force the console menu any time with `-NoGui`; `python setup.py` opens the GUI directly. In the console menu, move
the `>` cursor with the **arrow keys** (or PgUp/PgDn), type a **digit** to
jump to an option, and press **Enter** to pick it; the default of each question is marked `* default` and comes up
pre-selected, and Esc keeps it. On redirected input or consoles that can't read raw keys, the menus fall back to
plain prompts: press Enter to keep the default, type its number, or for the Variant and Context menus type a name
(e.g. `IQ2_XS`, `64k`). The default is the value saved in `%LOCALAPPDATA%\strata-coder\setup.json` from a previous
run (or the built-in default on the first run). A parameter given on the command line skips its question:
`strata-coder -Setup -Port 8081` never asks for the port. If the console cannot display Unicode box characters,
plain `+ - |` frames are used instead.

1. **Variant** — pick a model by number or by name (e.g. `IQ2_XS`). The list is sorted with the best
   quality on top, and each row grades itself against this PC's RAM and shows its cost and speed:
   `+ Qwen3.8-Flash-Next IQ3_S (62 GB, ~53 tok/s) ★★★` — the fastest one this PC can run carries a
   `⚡`, and the best pick for this PC is pre-selected:

     | Variant | Needs RAM | Download | Answers | Quality |
     |---|---|---|---|---|
     | Qwen3.8-Flash-Next IQ3_S (3.5-bit) | 62 GB | ~84 GB | ~53 tok/s | best |
     | Qwen3.8-Flash-Next IQ3_XXS (3-bit) | 60 GB | ~76 GB | ~62 tok/s (+17%) | great |
     | Qwen3.8-Flash-Next IQ2_XS (2-bit) | 48 GB | ~68 GB | ~79 tok/s (+49%) | better |
     | Qwen3.8-Flash-Next Q2_0 (2-bit, the fastest) | 48 GB | ~66 GB | ~94 tok/s (+77%) | good |
     | Swift 1.5 IQ3_XXS (3-bit; short-thinking fine-tune) | 60 GB | ~76 GB | ~62 tok/s | great |
     | Swift 1.5 IQ2_XS (2-bit; short-thinking fine-tune) | 48 GB | ~68 GB | ~79 tok/s | better |
     | Qwen3.8-Flash-Next **Coder** IQ1_M (code-focused) | 32 GB | ~58 GB | ~55 tok/s | code only |
     | Qwen3.8-Flash-Next (Unsloth) UD-IQ1_M (~1-bit) | 48 GB | ~68 GB | — | least |
     | Qwen3.8-Flash-Next (Unsloth) UD-Q2_0 (2-bit) | 48 GB | ~71 GB | — | good |
     | Qwen3.8-Flash-Next (Unsloth) UD-IQ2_XS (2-bit) | 48 GB | ~76 GB | — | better |
     | Qwen3.8-Flash-Next (Unsloth) UD-Q2_K_XL (2-bit, 3-bit experts) | 48 GB | ~80 GB | — | better+ |
     | Qwen3.8-Flash-Next (Unsloth) UD-IQ3_XXS (3-bit) | 48 GB | ~84 GB | — | great |
     | Qwen3.8-Flash-Next (Unsloth) UD-Q3_K_XL (3-bit, 4-bit experts) | 48 GB | ~90 GB | — | great+ |
     | Qwen3.8-Flash-Next (Unsloth) UD-IQ4_XS (~4-bit) | 48 GB | ~94 GB | — | above IQ3_S |
     | Qwen3.8-Flash-Next (Unsloth) UD-Q4_K_XL (4-bit, experimental) | 48 GB | ~111 GB | — | best |
     | Qwen4-35B-A3B Compact (Strata .strata, 11.5 GB) | 23 GB | ~23 GB | ~112 tok/s | good |
     | Qwen4-35B-A3B Balanced (Strata .strata, 22.6 GB) | 35 GB | ~35 GB | ~29 tok/s | great |
     | Qwen4-35B-A3B Ultra (Strata .strata, 28.1 GB) | 40 GB | ~40 GB | ~27 tok/s | best |
     | Qwen4-35B-A3B GSQ-RCO IQ2_S (ISTA 2.75-bit) | 35 GB | ~35 GB | — | good |
     | Qwen4-35B-A3B GSQ-RCO IQ3_XXS (ISTA 3.25-bit) | 37 GB | ~37 GB | — | better |
     | Qwen4-35B-A3B GSQ-RCO IQ3_S (ISTA 3.5-bit) | 38 GB | ~38 GB | — | better+ |
     | Qwen4-35B-A3B UD-IQ3_XXS (Unsloth) | 29 GB | ~29 GB | — | better |
     | Qwen4-35B-A3B UD-IQ4_XS (Unsloth ~4-bit) | 32 GB | ~32 GB | — | better+ |
     | Qwen4-35B-A3B UD-Q4_K_XL (Unsloth 4-bit) | 36 GB | ~36 GB | — | great+ |
     | Qwen4-35B-A3B UD-Q5_K_XL (Unsloth 5-bit) | 43 GB | ~43 GB | — | best |
     | Qwen4-35B-A3B UD-Q6_K_XL (Unsloth 6-bit) | 52 GB | ~52 GB | — | best |
     | Qwen4-35B-A3B UD-Q8_K_XL (Unsloth 8-bit) | 61 GB | ~62 GB | — | best |

    Speeds are Strata's published figures for an RTX 5070 (12 GB) with 64 GB of RAM; the percentage in
    brackets is against IQ3_S, and `—` means Strata publishes no RTX 5070 figure for that build (the menu
    still ranks it, it just cannot promise a speed). The `ⓘ` button beside the list opens a popup with
    everything the short row leaves out for the highlighted model: the full variant title, why it got its
    mark, how long a 32K-token prompt takes to read, download and running-RAM sizes, the trained 256k
    context limit, and what a step down in size would buy ("IQ3_XXS is +17% (frees 7 GB RAM)").

    Colors and markers: green `+` runs at full speed on this PC, yellow `!` runs but pays for it
    (tight RAM, experts read from the SSD, or experimental), red `x` has too little RAM. Quality stars
    read ★ good, ★★ better, ★★★ best, and a 📄 in front of a name means that model's files are already on this
    PC. The GUI shows the same grading as a colored list; the console
    prints the marks and stars under it as a legend. The eight Unsloth Dynamic builds are budget
    variants: they keep a fixed slice of their experts in RAM and read the rest from the SSD on PCs with
    less than about 80 GB, so they are graded yellow and only recommended on large-RAM PCs — pick them
    explicitly with `-Family unsloth`. They carry no tok/s figure, so they never get the `⚡` marker.

    The Qwen4-35B-A3B family (Qwen's successor to Qwen3.8-Flash-Next, 35B experts with 3B active;
    `-Family qwen4`) runs on the separate `strata-q4-lite` engine that Strata 0.2.26 and newer ship. Its
    twelve rows have VRAM floors as well as RAM floors: the `.strata` Compact / Balanced / Ultra tiers
    want a 12-16 GB, 24 GB, or 32 GB+ card, the ISTA-DASLab GSQ-RCO builds want 14 / 16 / 18 GB, and the
    Unsloth GGUF sizes want 16 through 60 GB. The 29 / 27 tok/s Strata measured for Balanced / Ultra on
    the 12 GB RTX 5070 are streaming figures, so those rows are marked yellow; the GSQ-RCO and Unsloth
    builds prepare a trunk view on disk (the `arena` figure) and publish no RTX 5070 speed at all, so
    their rows carry no tok/s. On a 12 GB card Compact is the Qwen4 row that runs at full speed.


2. **Model folder** — where the model files live. Default: the folder Strata used before, otherwise
   `%USERPROFILE%\ai-models\models`.
3. **Context** — `0` for the Strata recommendation, or a size from 4k up to 1M (4096, 8192, 16384, 32768, 65536,
   131072, 204800, 262144, 393216, 524288, 1048576 tokens). Sizes past the model's trained context are rope-extended
   by Strata (YaRN) automatically and need noticeably more RAM for the KV cache.
4. **KV cache** — `int8` (8-bit, default), `k8v4` (8-bit K, 4-bit V), or `q4_0` (4-bit, smallest). Lower quantizations
   save RAM and let you pick a larger context.
5. **Server port** — default 8080.
6. **OpenCode isolation** — keeps OpenCode away from the internet; pick one option (radio buttons in the GUI,
    a numbered list in the console):

    - **None** (default) — OpenCode runs on this PC with normal internet access.
    - **Local Only** — OpenCode keeps running on this PC, but nothing it does can leave it: its `webfetch` and
      `websearch` tools are set to `deny`, its `bash` tool gets a deny list for network commands (`curl`, `wget`,
      `ssh`, `git push/clone`, `npm install`, `pip install`, `uv`, `conda`, `winget`, PowerShell
      `Invoke-WebRequest`, and similar), and it is launched
      with a dead proxy (`http://127.0.0.1:9` with `NO_PROXY` for localhost) that every child process inherits, so
      anything the bash tool spawns that ignores the deny list still cannot reach the internet; the local Strata
      endpoint is unaffected. All of it is undone when OpenCode exits. This covers OpenCode's use of the machine, not
      the setup itself, and it never removes `strata.exe` on its own — a fully offline PC could not re-download or
      rebuild it afterwards. To stop trusting the downloaded binary and force a fresh one, press **Delete Strata** in
      the setup window and run `-Setup` while the PC has network access (see the GUI section). Isolation never blocks
      that rebuild: Strata's own setup runs with the dead proxy stripped from its environment, and the block starts
      when OpenCode starts after it. Combined with the already-disabled autoupdate, sharing, and cloud providers,
      nothing OpenCode does reaches the internet. Note this is still a policy plus an inherited environment, not a
      sandbox — the container choices are the real jail.
    - **Docker** — runs OpenCode inside a Docker container on an internal network: Docker itself blocks all outbound
      traffic from the container, so the only network path is the local model endpoint, reached through a small
      `socat` relay container (the internal network resolves no external names at all). Your current folder is
      mounted read-write at a path named after the folder you run in (`D:\projects\my-app` becomes `/my-app`, so
      OpenCode shows your project name rather than a generic `/workspace`; odd characters are cleaned up and a
      folder named after a system directory like `home` mounts at `/projects/home`), and OpenCode's sessions persist
      in a named volume. The container image ships a full offline developer toolchain — git, the GNU and LLVM C/C++
      toolchains with clang-format, clang-tidy, cppcheck and gdb, Python 3 with pip, venv and dev headers,
      gcc/cmake/ninja/make with the SSL and FFI dev libraries, jq, sqlite3, zip/unzip and xxd, ffmpeg, ImageMagick,
      poppler-utils, shellcheck, tree, and the procps/lsof/strace diagnostics — but deliberately no network
      utilities and no .NET SDKs (Debian has none). Needs Docker Desktop installed (an administrator installs it;
      check its licensing for your company). While this is on and Strata isolation (Q7) stays **None**, the server
      and the GPU stay on the host, and the server starts listening on all interfaces of this PC so the relay can
      reach it; what keeps other devices out is Windows Firewall, which blocks inbound to it by default (tell IT the
      server listens on your port while the sandbox is on). Turning the sandbox on restarts a running server once so
      it picks these up — `-Setup` does that automatically. Move the server into its own container as well (Q7) and
      the host bind drops back to `127.0.0.1`, with OpenCode reaching the server by name on the internal network.
      `-Status` finds the server in both cases.
    - **Podman** — the same container wall driven by the Podman engine instead of Docker: same internal network,
      same sandbox image, same relay, same deny lists. Choose it where Podman is already installed or Docker
      Desktop's licensing is a problem. On Windows it needs a podman machine — start it with `podman machine start`
      before running `scode`.
    - **WSL Containers** — the same container wall run by `systemd-nspawn` (a standard systemd
      component) inside a WSL 2 Linux distro, with no Docker, no Podman, and no container engine
      at all. The container is started with no network interfaces whatsoever — only its own
      loopback exists, so there are no routes, no DNS, and nothing to firewall; the single path to
      the model is a small relay running inside WSL, which reaches the Windows server through
      WSL's mirrored networking (the shared Windows loopback), so the server keeps its
      `127.0.0.1`-only bind. It uses the same Debian dev toolchain image recipe, the same deny
      lists, and the same project-folder mount (`D:\projects\my-app` is mounted from WSL's
      `/mnt/d/projects/my-app` to `/my-app`), and OpenCode's sessions persist in a directory
      inside the distro. Needs Windows plus WSL 2 with systemd in the distro (the stock Ubuntu
      distro qualifies; non-default distros may need `systemd=true` in their `/etc/wsl.conf`) and
      mirrored networking (`[wsl2]` + `networkingMode=mirrored` in `%UserProfile%\.wslconfig`,
      then `wsl --shutdown` — the script detects and tells you). On first use it installs a few
      standard packages inside the distro (`systemd-container`, `debootstrap`) and builds the
      sandbox rootfs there; with Strata isolation (Q7) left on **None** the Strata server and GPU stay on Windows.
      `-Status` works unchanged either way.
7. **Strata isolation** — puts the **model server itself** in a container instead of running it on this PC:
     **None** (default), **Docker**, **Podman**, or **WSL Containers** — `Local Only` is a policy for OpenCode, so
     it is not offered here. This switch is independent of Q6: jail OpenCode only, the server only, or both, each
     in its own container. The server container joins the same no-internet network, the Strata root, the engine
     folder, and every folder its model config points at (the model folder first of all) are mounted **read-only**,
     and the engine gets GPU passthrough, so answers come back just as fast. On Windows that container runs the
     Linux x86_64 CUDA Strata engine, fetched once from Strata's signed engine feed. Your own terminal and a
     non-containerized OpenCode reach the server through a loopback relay published on `127.0.0.1:<port>`; with
     OpenCode sandboxed in the *same* engine, it talks to the server by name over the internal network and nothing
     is published on the host at all. `-Status` finds a containerized server and `-Stop` stops it; if the engine
     feed cannot be reached, `scode -Setup -StrataIsolation none` is the way back.
8. **Start OpenCode?** — yes/no (default yes). With yes, everything works as usual. With **no**, OpenCode is never
      checked for or installed (the **OpenCode** isolation choice does nothing while it is off — Strata isolation
      still applies), and running `scode` afterwards
      starts the server and then ends with a small window that says "Strata is running", names the
      local endpoint (`http://127.0.0.1:<port>/v1`) you can call the server as an OpenAI/Anthropic API at,
      and tells you to click Close to exit. The command returns and your terminal is free the moment the window
      opens, and clicking Close stops
      the Strata server and ends the attached process, freeing RAM/VRAM. If no window can be shown the server stays
      running and must be stopped manually with `scode -Stop`. Re-tick it in the setup menu to go back to normal.
9. **Add the `scode` shortcut?** — yes/no. Adds the `scode` alias to the detected shell (Command Prompt, PowerShell, or
      Git Bash), the same as `strata-coder -Alias`. Open a new shell window afterwards to pick it up. The GUI handles the
      shortcut differently: it is an instant action there, not a question — see the GUI section.

When the install finishes, `-Setup` prints a **memory stability** summary: the estimated peak RAM the
server will use with your chosen variant, context, and KV cache (the KV cache size is measured from the
downloaded model file), compared against this PC's RAM. It is rated **comfortable** (8+ GB spare),
**tight** (2-8 GB spare: close other large apps while the server runs), or **risky** (under 2 GB spare:
the server can run out of RAM and crash). For tight or risky ratings it also suggests a context size
that keeps a safe margin.

The answers are saved to `setup.json` and every later run reuses them. `-Setup` re-asks and re-saves, then stops
without starting the server or opening OpenCode; run `scode` afterwards to use it. The model is reconfigured in place
(no re-download) only when an engine-relevant answer changes — model folder, context, or KV cache; port, the two
isolation switches, and the `scode` shortcut never reconfigure the engine (Strata isolation only adds a container
and, on Windows, a Linux engine binary). The same parameters can also be set without the menu via
`-Family`, `-Model`, `-Context`, `-Kv`, `-DataDir`, `-Port`, `-Isolation`, and `-StrataIsolation`.

### The GUI menu

The same menu also exists as one Tkinter window, opened directly with `python setup.py` or automatically by
`strata-coder -Setup` when the machine can display one (it needs tkinter, which ships with the standard Python
installers). The window opens **detached**: the command you typed finishes right away and the window lives on its
own, so your terminal is free; close the window to back out. The form has a variant dropdown (variants that don't
fit this PC's RAM are marked), model folder with a **Browse…** button, port, two side-by-side **Isolation** radio
columns — **OpenCode** (**None / Local Only / Docker / Podman / WSL Containers**) and **Strata Server**
(**None / Docker / Podman / WSL Containers**, with `— (OpenCode only)` beside Local Only) — a **Start OpenCode**
check box (unchecked: OpenCode is never checked for or installed, the whole OpenCode column greys out to
**OpenCode (off)**, and runs end with a small window that holds the server and names its local endpoint — its Close
button stops the server, freeing RAM/VRAM), and **Context** and **KV cache** dropdowns — every one of them has an
**ⓘ** popup that spells out its trade-offs.
Fields come up pre-filled from `setup.json`, and command-line parameters (e.g. `strata-coder -Setup -Port 8081`)
pre-fill over the saved values.

In the window the `scode` shortcut is an **action**, not a question: pick the shell (`auto`, `cmd`, `powershell` —
`auto`, `bash`, `zsh` on Linux) and press **Set Alias** to add it right away; a short inline note confirms
"open a new shell window to use it". The **ⓘ** button next to it opens a popup explaining exactly which profile,
macro or registry entry each shell gets and why. Press it as often as you like — it replaces the previous entry.

**Delete Strata** is an instant action too: it removes the downloaded `strata.exe` (including any copy under
the model folder) and an inline note confirms it, so the next `-Setup` re-creates the engine from a fresh download
instead of trusting the binary on disk. Press it only when that next `-Setup` can reach the network — the re-download
is Strata's only way back.

**OK** then starts `strata-coder -Setup` with every chosen parameter plus `-NoAlias -NoGui` in its own console
window (a new one on Windows, a terminal window on Linux), which saves the settings, runs the install and configure
steps, and shows the memory-stability summary before stopping. Closing the window or pressing **Cancel** exits and
changes nothing (a shortcut already set stays — it was an instant action).

The questions, option labels, and hints for both menus live in `setup.py`, so the console menu and the window always
ask exactly the same things.

### The status dashboard

`strata-coder -Status` (or `python status.py [port]`) shows the live server dashboard: tokens/sec for the current
answer, the all-time average, context use, GPU/RAM, requests in flight, and uptime. When the machine can display
one it opens as a GUI window — the border and the status line change color with server state (green while
generating, yellow while busy, gray while idle) — and it keeps retrying on screen if the server goes away. The GUI
opens detached: the window appears and the command finishes right away, so your terminal is free while the window
runs on its own. Without a display it refreshes a box-drawing panel in place in the console, like before (Ctrl+C
quits). `-NoGui` forces the console panel, and the port defaults to the saved one — or pass it:
`python status.py 8081`. The code for both presentations lives in `status.py`.

## The offline bundle

`scode -MakeOffline` builds everything a network-free machine needs, so you can burn it to a DVD or put
it on a USB drive and reconstitute it later — the target machine never needs network access. The menu
(GUI window; console with `-NoGui`) has a check box for every piece: the Strata install, OpenCode,
ripgrep, **Container & WSL assets** (the Linux x86_64 Strata engine, the Linux OpenCode and ripgrep
binaries, and the pre-built Docker/Podman images exported as `.tar` files — everything a sandboxed
setup needs), and each model folder found on this PC (named with its size). All start checked; uncheck what
you want left out — models are the big ones, so many people uncheck them and copy the GGUF folders off
themselves (only models found on this PC are offered; a checked piece that is **not** on this PC is
downloaded instead, so this build machine needs network but the offline target does not).

The output folder (`-Dest`, default `Documents\strata-offline-bundle`) ends up holding one
`offline-bundle.zip` — everything except the models: the complete Strata install (its engine, venv and
model config), OpenCode, ripgrep, `setup.json` (both isolation settings included), Strata's `settings.json`,
the container assets under `containers\` (`opencode-sandbox.tar`, `strata-sandbox.tar`, `sandbox-relay.tar` —
reconstruct.py loads them into Docker or Podman when one is running, and otherwise leaves them under
`strata-coder\sandbox\images` for the first sandboxed run to pick up), and the scripts
(including every `sc_*.py` companion) — plus
the chosen model folders copied **loose** beside the zip (too big to zip), a `models` folder that is
kept even when empty (drop GGUF folders you copied off by hand into it), `reconstruct.py`, and
`README-offline.txt`. When no models were chosen the run says so: without models anywhere the offline
setup will not be functional.

On the offline machine: copy the whole bundle folder somewhere writable and run
`python reconstruct.py`. It extracts the zip into that machine's own normal per-user locations (its
user folders may differ from yours), places each folder in `models\` into `%USERPROFILE%\ai-models\models`
— **moving** on the same drive so no extra space is consumed, **copying** across drives (a DVD is always
a copy) — rewrites the copied settings (`state.json`, `setup.json`, Strata's `settings.json`, the
model config file inside the Strata root) to the new paths, and if the copied model config points at
GGUF files that are not present, drops that config so the first `scode` run reconfigures offline from
the GGUFs sitting in the model folder. It prints where the scripts landed (`Documents\strata_coder`)
and how to run them, and probes the copied Strata venv (rebuilding it from that machine's own Python
if it does not run). A bundle built without OpenCode behaves exactly like Start OpenCode unchecked.
One hardware caveat: the Strata engine in the zip was compiled on the source PC — if the offline
machine's GPU is very different, a `-Setup` run on a networked machine is the way back.

## What it does

1. **Checks the PC.** It looks at the NVIDIA GPU (needs RTX 20 or newer, 12 GB+ VRAM, and driver 580+), RAM, and CPU,
   then picks the best variant from the table above. When no variant fits, the run stops and names the smallest
   variant with the RAM it wants (about 25 GB for the smallest row, Qwen4-35B-A3B Compact); a `-Family` or `-Model`
   choice that does not fit stops the same way instead of quietly switching to another variant.

2. **Finds what already exists.** It looks for a Strata install (including one you set up yourself, which Strata records in
   `%APPDATA%\Strata\settings.json`), an already-prepared model, matching GGUFs in the Hugging Face cache, OpenCode, and a
   server already running. It skips whatever is there.
3. **Checks disk space** before downloading. Model files go to the folder Strata used before, otherwise to
    `%USERPROFILE%\ai-models\models`. The setup parameters (model, folder, context, KV cache, port, isolation) are saved in
   `%LOCALAPPDATA%\strata-coder\setup.json`; `strata-coder -Setup` asks for them again and re-saves the file, and
   every other run reads them to fill in whatever the command line did not decide.
4. **Installs** Strata, the model, OpenCode, and [ripgrep](https://github.com/BurntSushi/ripgrep) into `%LOCALAPPDATA%\strata-coder\`. If interrupted, run it again and the download resumes. Once the model files are in place, the run records a sha256 fingerprint of each GGUF shard in `%LOCALAPPDATA%\strata-coder\model_integrity.json` and re-checks them on later runs — an unchanged size and mtime is trusted without re-hashing, a changed file is re-hashed, and a fingerprint mismatch stops the run before the server loads the model (delete the file and run again to re-download). ripgrep is the `rg` command OpenCode uses for content search; its folder is added to `PATH` when OpenCode starts, and a failed ripgrep download is only a warning (search still works, just slower).
5. **Starts the server** hidden on `http://127.0.0.1:8080/v1`, with its output in `%LOCALAPPDATA%\strata-coder\logs\server.log`. The server is OpenAI- and Anthropic-compatible. Because it speaks plain HTTP, protecting its `/v1` endpoints with an API key is the safer choice: the first run suggests generating a random key and records the answer in `%LOCALAPPDATA%\strata-coder\api_key_setting.json`, so you are only ever asked once. With the suggestion accepted the key is stored in `%LOCALAPPDATA%\strata-coder\api_key` (in the user app data folder, never inside the repository, so it can never be committed) and the run tells you where; it is passed to the Strata server in every isolation mode, sent by OpenCode (its generated config carries it), and attached to the status panel and every readiness probe. If you decline, no key is used and no further prompts appear. With the key enabled, Strata's web interface needs it too: open the interface at `http://127.0.0.1:8080` and add the key (copy it from `%LOCALAPPDATA%\strata-coder\api_key`) on its **About** page; after a rotation, paste the new key there the same way. Rotation follows the same record-once pattern: with a key in place, the first run suggests rotating it every 90 days (accepted by default) so a quietly leaked key stops working, and `-RotateApiKey` rotates on demand. The key file and the OpenCode config that carries it are owner-only on both platforms (POSIX `0600`, a Windows ACL that strips inheritance). One honest limitation: the key reaches the server through its environment (containers get it through `-e`), which other local accounts on a shared machine can read — see [SECURITY.md](SECURITY.md) §1; it is no longer on a command line — the sandbox isolation modes are the answer for that threat. The key is never written to the run logs, and the incident bundle written on an unexpected crash redacts it. Each run also keeps a transcript in `logs\run-*.log`. A fresh install uses the Strata release pinned and tested in the code (`PINNED_STRATA` in `sc_data.py`, currently v0.2.29); `strata-coder -Update` moves Strata, OpenCode, and ripgrep to their newest GitHub releases and keeps the old Strata if the new one fails to set up. When Strata is already installed, an ordinary run checks GitHub at most once a day (one shared cache in `%LOCALAPPDATA%\strata-coder\updates.json`, 5-second cap, silent on failure) and prints a one-line hint naming `strata-coder -Update` when a newer Strata — or a newer strata-coder, compared against the `CODER_VERSION` stamp in `sc_data.py` — exists; nothing changes without `-Update`. `-Update` self-updates the scripts first: `git pull --ff-only` when the folder is a git clone (the very command Install step 1 created), release archive otherwise, then restarts the run on the new code so everything else updates with it. With **Strata isolation** on, the server starts inside its own container instead of as a local process, its output still lands in `logs\server.log`, and the endpoint stays `http://127.0.0.1:<port>/v1` because a small relay publishes the container's port back onto the Windows loopback.
6. **Opens OpenCode** in the current folder. Its config is in `%LOCALAPPDATA%\strata-coder\opencode.json`, so nothing is
   written into your project. With Start OpenCode unchecked (`-NoOpencode`), OpenCode is never installed and the
   run instead ends holding the server in a small window that names its local endpoint.

When you quit OpenCode, the script stops the Strata server so RAM and VRAM are freed. With `-NoLaunch` the server keeps
running after the script exits; stop it with `strata-coder -Stop`. With Start OpenCode unchecked the same cleanup happens
when you click Close in the hold window — the window is where the process lives, not the terminal (which is already free);
if no window could be opened, the server stays running and must be stopped manually with `strata-coder -Stop`.

## Isolation

Two **independent** switches decide what gets kept off the internet: **OpenCode isolation** (setup Q6,
`-Isolation`) and **Strata isolation** (setup Q7, `-StrataIsolation`). Use neither, either, or both — each half
runs in its own container. The full wording of every choice is in the `-Setup` menu questions above, and `-Status`
works the same in every mode.

### OpenCode isolation — `-Isolation` / setup Q6

- **None** (`-Isolation none`, the default) — OpenCode runs on this PC with normal internet access; only the normal
  OpenCode safety prompts apply.
- **Local Only** (`-Isolation local`) — a *policy plus an inherited environment*, not a sandbox. OpenCode's `webfetch`
  and `websearch` tools are set to `deny`, its `bash` tool gets a deny list for network commands (`curl`, `wget`,
  `ssh`, `git push/clone`, `npm install`, `pip install`, `uv`, `conda`, `winget`, `Invoke-WebRequest`, and similar),
  and OpenCode is launched with a
  dead proxy (`http://127.0.0.1:9`, `NO_PROXY` for localhost) that every child process inherits, so anything that
  ignores the deny list still cannot get out; the local Strata endpoint is unaffected. Combined with the
  already-disabled autoupdate, sharing, and cloud providers, nothing OpenCode does reaches the internet. Switching
  back to `none` restores the normal config and clears the proxy. This covers OpenCode's use of the machine, not the
  setup: Strata's own setup runs with the sinkhole proxy stripped so downloads and rebuilds are never blocked, and
  the block only starts when OpenCode launches afterward. A hard block on the host still needs an outbound firewall
  rule for `opencode.exe`, which requires admin.
- **Docker** (`-Isolation docker`) and **Podman** (`-Isolation podman`) — a *real* sandbox driven by either engine
  through the same code path: OpenCode runs in a container on an internal network where outbound traffic is blocked
  and no external names resolve; the only network path is the local model endpoint through a `socat` relay container.
  Your current folder is mounted read-write at a path named after it, sessions persist in a named volume, and the
  image ships an offline developer toolchain but no general-purpose network tools (`wget` remains only because the
  script's own reachability probe runs inside the container; the deny list and dead proxy still cover it). Inside the container the Local
  Only policies apply as well. Docker needs Docker Desktop/Engine (admin installs it; check licensing); Podman needs
  a podman machine started on Windows. While one of these is on **and the server stays on the host** (Strata
  isolation `none`), the server listens on all interfaces of this PC so the relay can reach it, and Windows Firewall
  is what keeps other devices out; `-Setup` restarts a running server once so it picks this up. Turn Strata isolation
  on as well and that widening goes away — the host bind stays `127.0.0.1` and OpenCode talks to the server inside
  the container network. The script reports a clear error instead of running unprotected if the
  chosen engine is missing.
- **WSL Containers** (`-Isolation wsl`, Windows only) — the same wall with no container engine at all: the same
  Debian rootfs is run by `systemd-nspawn` inside a systemd-enabled WSL 2 distro, and the container is given
  *no network interfaces* (`--private-network`), so there is nothing to block — the only path to the model is a
  unix socket relayed inside WSL to the server's localhost port, which works because WSL mirrored networking
  shares the Windows loopback (the server therefore keeps its `127.0.0.1`-only bind — nothing is opened on
  other interfaces). Needs WSL 2 with systemd in the distro and mirrored networking (both checked, with exact
  instructions on failure); the script installs `systemd-container` and `debootstrap` inside the distro and
  builds the rootfs and session directory there on first use. The same project-folder mount, toolchain, and deny
  lists as Docker; network shares (`\\server\...` folders) cannot be mounted, same as the other sandboxes.

### Strata isolation — `-StrataIsolation` / setup Q7

`Local Only` is a policy for OpenCode, so it is not offered here; the choices are **None**, **Docker**, **Podman**,
and **WSL Containers**.

- **None** (`-StrataIsolation none`, the default) — the server runs on this PC as an ordinary process, exactly as
  before, using the GPU directly.
- **Docker** (`-StrataIsolation docker`) and **Podman** (`-StrataIsolation podman`) — the model **server** runs in
  its own container on the same no-internet internal network. The Strata root, the engine folder, and every folder
  its model config points at (the model folder above all) are mounted **read-only** — the container can read the
  model but cannot write anywhere on this PC except its own small runtime folder — and the engine gets GPU
  passthrough (`--gpus all`), so answers come
  back at the same speed. Because the container is Linux, the script fetches the Linux x86_64 CUDA Strata engine
  once from Strata's signed engine feed. A small `socat` relay publishes the container's port on
  `127.0.0.1:<port>`, so your terminal, `python status.py`, and a host-side OpenCode all keep using the same
  endpoint; with OpenCode sandboxed in the *same* engine, its config points straight at the server's name on the
  internal network and no host port is involved at all. `-Stop` removes the server container and its relay. If the
  engine feed cannot be reached, the run says so plainly and `scode -Setup -StrataIsolation none` is the way back.
- **WSL Containers** (`-StrataIsolation wsl`, Windows only) — the same server jail with no container engine: a
  second `systemd-nspawn` container in the WSL 2 distro, again with *no network interfaces* (`--private-network`),
  the GPU devices (`/dev/dxg`, the `/dev/nvidia*` nodes) and `/usr/lib/wsl` bound in so the Linux engine sees the
  card, and a reverse relay inside WSL bridging `127.0.0.1:<port>` on Windows to the container over a unix socket.
  The same read-only model mounts and the same rootfs as the OpenCode sandbox, so both halves can run jailed in
  WSL at once.

Whichever container you pick, the endpoint does not change: the script always ends up serving
`http://127.0.0.1:<port>/v1`, `-Status` finds a server that is not a local process, and `-Stop` cleans up the
container and its relay. What does change is the trust boundary: the server sees only the model folder and the
Strata install, and it has no way out to the internet.

One button belongs to this section but is not a setting: **Delete Strata** in the setup window removes the
downloaded `strata.exe` (and any copy under the model folder) so the next `-Setup` rebuilds the engine from a fresh
download instead of trusting the binary on disk — the way to stop trusting an unsigned download. Isolation never
deletes the engine on its own, because a fully offline PC could not get it back; press it only when that next
`-Setup` can reach the network.

Pick **Local Only** for a lightweight policy-level guard while OpenCode runs on the host, or Docker/Podman/WSL
Containers for container-enforced isolation (WSL Containers is the one that installs no container engine at all).
Then decide separately whether the **server** needs the same treatment — isolating only OpenCode still leaves a
downloaded engine binary reading your whole PC, while isolating only the server keeps OpenCode free to browse.
Both apply to the run they are given on, and to later runs when combined with `-Setup`:
`-Isolation none|local|docker|podman|wsl` and `-StrataIsolation none|docker|podman|wsl`.

## Notes

- OpenCode runs as your user, not in a sandbox, unless **OpenCode isolation** is **Docker**, **Podman**, or
  **WSL Containers**; the Strata server likewise runs as an ordinary process unless **Strata isolation** is set the
  same way. Uncontained, OpenCode starts in your project folder and asks before risky actions.
- A containerized Strata server still uses your GPU: through Docker's GPU support (the NVIDIA Container Toolkit on
  Linux or Podman), or, in the WSL variant, by binding the WSL GPU device nodes straight into the container. It does
  add one download the host setup never needs — the Linux x86_64 CUDA Strata engine, taken from Strata's signed
  engine feed on first use.
- On a managed PC, the only thing that needs IT is a current NVIDIA driver (580 or newer) — plus Docker Desktop
  (or Podman) if you want those container options, which an administrator must install (and whose licensing for
  your company IT should confirm). The **WSL Containers** option needs no third-party install at all, only WSL 2
  (enable once with `wsl --install`, which an administrator does) and its mirrored networking mode, both checked
  and explained by the script. With a container isolation on, the script reports a clear error instead of running
  unprotected when its engine is missing.
- If Strata has no ready-made engine for the GPU, it would want to install Visual Studio and the CUDA Toolkit, which needs admin. The script
  stops instead.
- Strata's engine (`strata.exe`) is not code-signed, so Windows Smart App Control blocks it. The script stops at the PC check if
  Smart App Control is on and tells you how to turn it off. If something still blocks the engine, the script checks the Windows
  Code Integrity log and names the blocked file.
