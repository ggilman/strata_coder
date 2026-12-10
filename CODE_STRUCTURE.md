# strata_coder — Code Structure

View with VS Code built-in Markdown preview (`Ctrl+Shift+V`). No extensions required.

## Files

`strata-coder.py` is the entry point; the `sc_*.py` modules are plain project-side
modules it imports (the Strata-specific tail), and `localcode_lib/` is a git
submodule holding the shared engine-agnostic library. Every script **must stay
side-by-side** in one folder — `strata-coder.py` inserts its own folder and its
`localcode_lib/` on `sys.path`, the offline bundle zips all of them (the library
package included), and `reconstruct.py` restores them.

| File | Role |
|------|------|
| `strata-coder.py` | entry: `main()`, `parse_args()`, the run phases, dispatch glue |
| `setup.py` | setup menu text + option builders; the offline branch delegates to `localcode_lib.offline_ui` |
| `status.py` | status panel seam (the panel itself is `localcode_lib.status_ui`) |
| `sc_engine.py` | `StrataAdapter`: the engine seam the shared modules reach through |
| `sc_data.py` | pure data: `VARIANTS`, KV/context tables, Strata-only embedded texts (sandbox Dockerfile, WSL scripts, reconstruct text) |
| `sc_paths.py` | shim: re-exports `localcode_lib.paths` (brand-derived) + `STRATA_SETTINGS_PATH` |
| `sc_system.py` | Strata tail: install roots, the component feed, model shard searches, the Strata config diagnostics, the KV byte table |
| `sc_sandbox.py` | Strata tail: stop/discovery, the engine sandbox image, Linux engine staging, the isolated-config rewrite, the engine-in-isolation servers |
| `sc_install.py` | engine-install helpers: `install_strata_code`, the setup/tuning invocations, the drift check |
| `sc_offline.py` | the engine half of the offline bundle (staging composition, manifest, README lines) |
| `localcode_lib/` | the shared library (git submodule): brand, paths, console, util, cli, server, engine, system, opencode, integrity, sandbox, offline, setup_ui, offline_ui, status_ui |

## Module Relationships

```mermaid
flowchart LR
    CLI["strata-coder.py<br/>(entry, main CLI)"]
    SETUP["setup.py<br/>(menu text, option builders)"]
    STATUS["status.py<br/>(status seam)"]
    ADAPTER["sc_engine.py<br/>(StrataAdapter)"]
    LIB["localcode_lib/*<br/>(shared library)"]

    CLI -- "brand → paths → adapter<br/>(the bootstrap)" --> ADAPTER
    CLI -- "load_setup() / load_status()<br/>importlib.util" --> SETUP
    CLI -- "load_status()" --> STATUS
    SETUP -- "_load_entry():<br/>entry module" --> CLI
    STATUS -- "_load_entry():<br/>entry module" --> CLI
    CLI --- LIB
    ADAPTER --- LIB
```

The windows live in the library: `setup_ui` (the setup window), `offline_ui` (the
offline bundle window) and `status_ui` (the status panel) load this project's
modules and consume the entry — `setup.py`/`status.py` are seams, not
implementations. The adapter is what the shared modules reach for the
engine-specific half (server process matching, the KV/context tables, the
isolation flags, the settings fallback).

## sc_*.py layering (imports point downward only)

```mermaid
flowchart TD
    E["strata-coder.py<br/>main(), parse_args(), the phases"]

    OFF["sc_offline.py"]
    INS["sc_install.py"]
    S["sc_sandbox.py"]
    EN["sc_engine.py"]
    SY["sc_system.py"]
    P["sc_paths.py"]
    D["sc_data.py"]
    LIB["localcode_lib/*"]

    E --> OFF
    E --> INS
    E --> S
    E --> EN
    E --> SY
    E --> P
    E --> D
    OFF --> INS
    OFF --> S
    OFF --> SY
    OFF --> P
    OFF --> D
    INS --> S
    INS --> SY
    INS --> P
    INS --> D
    EN --> S
    EN --> SY
    EN --> P
    EN --> D
    S --> SY
    S --> P
    S --> D
    SY --> P
    SY --> D
    P --> LIB
    OFF --> LIB
    INS --> LIB
    S --> LIB
    EN --> LIB
    SY --> LIB
    E --> LIB
```

- `sc_data` is the leaf (pure data; its embedded script texts import nothing of
  the project). `sc_paths` is a thin re-export of `localcode_lib.paths`.
- The generic half of every former `sc_*` module lives in the library now
  (`console`, `util`, `cli`, `server`, `system`, `opencode`, `integrity`,
  `sandbox`, `offline`): the project modules call it under the library names
  and keep only the Strata-specific tail.
- `setup.py`/`status.py` import `sc_data` (constants and texts) and load
  `strata-coder.py` via `importlib.util` to reach the entry module (its
  bootstrap configures the brand, the paths and the adapter first).

## setup.py / status.py internals

```mermaid
flowchart TD
    subgraph SETUP["setup.py"]
        SMAIN["main(): _load_entry(), then<br/>the offline branch or setup_ui.run_setup_gui()"]
        SINFO["OFFLINE_TITLE / OFFLINE_ITEMS /<br/>OFFLINE_QUESTIONS, variant_label(), grade_legend(),<br/>isolation_rows_here(), context_options(), kv_options()"]
        SMAIN --> SINFO
    end

    subgraph STATUS["status.py"]
        TMAIN["main() / run_status(entry, port, no_gui)"]
    end

    CLI["strata-coder.py"] -- "load_setup()" --> SETUP
    CLI -- "load_status()" --> STATUS
    SETUP -- "offline_ui.run_offline_gui /<br/>apply_offline_selection" --> LIB2["localcode_lib"]
    STATUS -- "status_ui.run_status" --> LIB2
```
