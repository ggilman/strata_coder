# strata_coder — Code Structure

View with VS Code built-in Markdown preview (`Ctrl+Shift+V`). No extensions required.

## Files

`strata-coder.py` is the entry point; the `sc_*.py` companions are plain modules
it imports (and re-exports for the companion loaders). Every script **must stay
side-by-side** in one folder — `strata-coder.py` inserts its own folder on
`sys.path`, the offline bundle zips all of them, and `reconstruct.py` restores them.

| File | Role |
|------|------|
| `strata-coder.py` | entry: `main()`, `parse_args()`, `run_setup_menu()`, dispatch glue |
| `setup.py` | setup menu / GUI (loads the entry via importlib, calls `sc.<name>`) |
| `status.py` | status panel / GUI (same importlib trick) |
| `sc_cli.py` | prompts, menus, `scode` alias install, companion loaders, detached-GUI glue |
| `sc_compliance.py` | model hashes in `state.json` (record, check at start), metadata-only request log, prompt-retention warning |
| `sc_offline.py` | offline bundle: stage release assets, pack the self-reconstructing bundle |
| `sc_install.py` | ripgrep/Strata install, drift check, setup & model-tuning invocations |
| `sc_sandbox.py` | OpenCode/Strata isolation: docker/podman, WSL nspawn, relays, teardown, proxy sinkhole |
| `sc_system.py` | machine probing (CPU/RAM/disk/GPU), variant policy, GGUF metadata, install discovery |
| `sc_server.py` | strata server: health/models/chat, port & process discovery, wait-ready, API key |
| `sc_util.py` | JSON/files, downloads + sha256 verification, pins.json checks, no-network switch, archive extraction, GitHub releases |
| `sc_console.py` | output (write_*, boxes, transcript log), lock files, terminal mouse reset |
| `sc_paths.py` | filesystem layout constants (`APP_DIR`, `STATE_PATH`, ...) |
| `sc_data.py` | pure data: `VARIANTS`, installers' embedded scripts (Dockerfile, WSL relay, reconstruct text) |
| `integrity.py` | stdlib-only helpers: model hashes, API key file, pins lookups, request-log entries (loaded by path) |
| `pins.json` | lock table: SHA-256 of every download, Strata source tree digest, base-image digests |

## Module Relationships

```mermaid
flowchart LR
    CLI["strata-coder.py<br/>(entry, main CLI)"]
    SETUP["setup.py<br/>(setup menu / GUI)"]
    STATUS["status.py<br/>(status panel / GUI)"]
    INTEG["integrity.py<br/>(model hashes, API key,<br/>pins, request log; stdlib only)"]
    PINS[("pins.json<br/>(download lock table)")]

    CLI -- "load_setup()<br/>importlib.util" --> SETUP
    CLI -- "load_status()<br/>importlib.util" --> STATUS
    SETUP -- "load_cli()<br/>sc.* compat surface" --> CLI
    STATUS -- "load_cli()<br/>sc.* compat surface" --> CLI
    CLI --- SC["sc_*.py companions"]
    SC -- "load_integrity()<br/>importlib.util" --> INTEG
    SC -- "load_pins()" --> PINS

    subgraph EXT["External processes"]
        SERVER["strata server<br/>(local HTTP)"]
        OC["opencode sandbox<br/>(WSL / container)"]
    end
    SC -- "health / models / chat<br/>HTTP + sockets" --> SERVER
    SC -- "run_opencode_wsl<br/>run_opencode_sandbox" --> OC
```

## sc_*.py layering (imports point downward only)

```mermaid
flowchart TD
    E["strata-coder.py<br/>main(), parse_args(), run_setup_menu()"]

    OFF["sc_offline.py"]
    INS["sc_install.py"]
    C["sc_cli.py"]
    CM["sc_compliance.py"]
    S["sc_sandbox.py"]
    SY["sc_system.py"]
    SR["sc_server.py"]
    U["sc_util.py"]
    CO["sc_console.py"]
    P["sc_paths.py"]
    D["sc_data.py"]

    E --> OFF
    E --> INS
    E --> C
    E --> CM
    CM --> C
    CM --> SR
    CM --> U
    OFF --> INS
    OFF --> C
    OFF --> S
    INS --> C
    INS --> S
    C --> S
    C --> SY
    S --> SY
    S --> SR
    SY --> U
    SY --> CO
    SR --> U
    INS --> SY
    OFF --> SY
    U --> CO
    SR --> CO
    C --> CO
    CO --> P
    CO --> D
    U --> P
    U --> D
    SY --> D
    S --> D
```

- `sc_paths`/`sc_data`/`sc_console` are leaves (no `sc_*` imports beyond those).
- `sc_cli` also loads `setup.py`/`status.py` by path (`load_companion()`), so the
  GUI entry trio (`load_setup`, `load_status`, `_COMPANION_MODS`) lives there.
- `setup.py`/`status.py` never import `sc_*` directly: they load `strata-coder.py`
  via `importlib.util` and consume its re-exported `sc.<name>` surface. That
  surface is the compatibility contract — keep re-exporting moved names.

## setup.py / status.py internals

```mermaid
flowchart TD
    subgraph SETUP["setup.py"]
        SMAIN["main() / run_setup_gui()<br/>menu, choices, apply_setup()"]
        SINFO["variant_label(), grade_legend(),<br/>isolation_options(), context_options()"]
        SMAIN --> SINFO
    end

    subgraph STATUS["status.py"]
        TMAIN["main() / run_status()<br/>show_status_panel / show_status_window"]
        TBAR["format_bar(), format_usage_bar(),<br/>bar_grade()"]
        TPOLL["poll_once(), resolve_server()<br/>(HTTP + unix-socket relay)"]
        TMAIN --> TBAR
        TMAIN --> TPOLL
    end

    CLI["strata-coder.py"] -- "load_setup()" --> SETUP
    CLI -- "load_status()" --> STATUS
    SETUP -- "load_cli(): state, spec,<br/>download & server helpers" --> CLI
    STATUS -- "load_cli(): server<br/>discovery & health" --> CLI
```
