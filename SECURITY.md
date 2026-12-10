# Security

This document lists every security measure strata-coder implements, why it is there, and
where in the code it lives. The shared measures live in the `localcode_lib/` submodule
(the references below name the library module); the project-side tail is in
`strata-coder.py` and the `sc_*.py` modules. It also states plainly what the tool covers
on its own, what depends on the surrounding environment, and how the controls line up
with the publicly published OWASP Top 10 lists for LLM and agentic applications.

## Threat model

strata-coder is a **local launcher**: it downloads and runs a local LLM inference server
(Strata) and the OpenCode coding agent on a single workstation, with no user accounts, no
remote access, and no data of its own. The realistic threats it defends against are:

1. **Local exposure of the model** — anything on the machine (or a malicious process, or an
   agent's tool) reaching the plain-HTTP `/v1` endpoints.
2. **Supply-chain tampering** — corrupted or altered Strata/OpenCode/ripgrep/model downloads.
3. **Agent escape / data exfiltration** — the OpenCode agent (or anything it spawns) calling
   out to the internet or damaging the host while working on a project.
4. **Malicious or corrupted files** — booby-trapped archives, symlinks, reparse points,
   tampered model weights, hostile text from a server.

What it is **not**: a multi-user service, a training pipeline, a data platform, or a
replacement for the surrounding environment's own controls (disk encryption, MFA, EDR).

## 1. Secrets: the API key

The Strata server speaks plain HTTP, so every `/v1` endpoint can require a Bearer key.

| Measure | Where |
|---|---|
| Key is suggested (not forced) on first run, and the answer is recorded so the prompt never repeats | `strata-coder.py` (the key prompt), `localcode_lib.server.load_api_key_settings` / `save_api_key_settings` |
| Key is a 256-bit random hex string, validated by a strict regex on every read (`[0-9a-f]{32,128}`) | `localcode_lib.server.generate_api_key`, `_safe_api_key` |
| Key lives in `%LOCALAPPDATA%\strata-coder\` — never inside the repository, so it can never be committed (`.gitignore` backstop) | `localcode_lib.paths.API_KEY_PATH` |
| Owner-only protection on both platforms: POSIX `0600`, and on Windows an ACL that strips inheritance and grants only the current user | `localcode_lib.server.protect_private_file`, applied to the key file, the settings file, and the OpenCode config (which carries the key, via `localcode_lib.opencode.write_config_file`) |
| **Rotation**: best practice (every 90 days) is offered once and recorded; an expired key is regenerated automatically before the server starts; `-RotateApiKey` rotates on demand | `localcode_lib.server.ensure_api_key` / `rotate_api_key`, `API_KEY_ROTATE_DEFAULT_DAYS`, `strata-coder.py` |
| The key is attached as `Authorization: Bearer` to the status panel and every readiness probe | `localcode_lib.server.api_key_headers`, `localcode_lib.status_ui` |
| The key is **never written to the run logs**; the incident bundle redacts both the raw key and `STRATA_API_KEY=<hex>` occurrences | `write_incident_bundle` |

**Honest limitation:** the key reaches the server process in a form other local accounts on a
shared machine can read: the local server receives it through its environment (`STRATA_API_KEY`,
readable by same-user processes), and the container backends through `-e` / `--setenv` (visible
in `docker inspect`). It is no longer on a command line, where EDR/ETW telemetry and process
listings capture it. The sandbox isolation modes (§3) are the answer for the shared-machine
threat; on a single-user machine the loopback-only binding
(§4) already removes the remote attack surface. Per-run scratch files that carry the key
(the WSL extras files) are removed on clean exit; stale ones from a hard-killed run are swept
at startup (`localcode_lib.sandbox.cleanup_stale_scratch`).

## 2. Supply chain: downloads, updates, and model files

| Measure | Where |
|---|---|
| Every downloaded artifact (Strata, OpenCode, ripgrep, cached images) is verified against a **SHA-256** hash before use; a mismatch deletes the file and fails the run | `localcode_lib.util.download_file`, `_verify_sha256`, `asset_digest_sha256` |
| Downloads go to a temp file and are atomically moved into place only after the check passes | `localcode_lib.util.download_file` |
| A fresh install uses the Strata release **pinned and tested in code** (`PINNED_STRATA`); `-Update` only moves to real GitHub releases and keeps the old Strata if the new one fails | `sc_data.PINNED_STRATA`, `sc_install.py` |
| Version strings from the network are validated before they touch a filesystem path or a URL | `localcode_lib.util.is_safe_version`, `sanitize_version_tag`, `SAFE_VERSION_RE` |
| `-Update` self-update is `git pull --ff-only` on a clone (no merge, no rebase, refuses divergence) | `localcode_lib.util.self_update_code` (plus a `git submodule update`, so localcode_lib moves with it) |
| **Model-file integrity**: after setup, a SHA-256 fingerprint of every GGUF shard is recorded in `model_integrity.json`. Later runs trust an unchanged size+mtime without re-hashing; a changed file is re-hashed, and a **fingerprint mismatch stops the run before the server loads the model** | `check_model_integrity` / `_model_shard_paths` in `strata-coder.py`, the policy in `localcode_lib.integrity.check_sha256` |
| An offline installer bundle can move a fully verified install to a machine with no network | `sc_offline.py` |

**Honest limitation:** the GGUF fingerprints are recorded at first download, so they detect
tampering *after* that point, not a compromised initial fetch. Which repositories are
trusted enough to download weights from is an organizational decision the tool cannot make.

## 3. Isolation: containers, sandboxing, and the offline sinkhole

Two independent switches keep the Strata server and/or the OpenCode agent away from the
network. Both are optional; neither is needed for the local-exposure threat (§1, §4).

| Measure | Where |
|---|---|
| **Strata isolation** runs the server in its own Docker/Podman container (or inside WSL 2): attached only to an **internal container network with no internet route**, `--security-opt no-new-privileges`, GPU passed through, model and engine folders mounted **read-only** | `sc_sandbox.start_strata_container_server`, `prepare_isolated_strata_config` |
| **OpenCode isolation** runs the agent in a `debian:bookworm-slim` container as a **non-root `sandbox` user**, with no network interfaces (only the relay's loopback) | `localcode_lib.sandbox.SANDBOX_DOCKERFILE`, `run_opencode_sandbox` |
| Relay containers run with `--cap-drop ALL` and `no-new-privileges` | `localcode_lib.sandbox.start_sandbox_relay` |
| Inside an isolated OpenCode session, web tools are **denied by policy** (`webfetch`, `websearch`) and a list of network/diagnostic shell commands is denied in the bash tool | `localcode_lib.sandbox.offline_permission_block` (its default is the deny list) |
| A **dead-proxy sinkhole** (`http://127.0.0.1:9`) is set for every process the agent spawns, so even tools that ignore the policy hit a wall; `NO_PROXY` keeps the local endpoint working; existing proxy settings are saved and restored on exit (and via `atexit` if the run is killed) | `localcode_lib.sandbox.set_offline_proxy_sinkhole` / `clear_offline_proxy_sinkhole`, wired in `strata-coder.py` |
| The sinkhole is stripped from the environment before Strata's own setup runs, so isolation never blocks the launcher's legitimate downloads | `localcode_lib.sandbox.without_sinkhole_proxy` |

## 4. Network exposure

| Measure | Where |
|---|---|
| The Strata server binds **127.0.0.1 only** in every mode; nothing listens on the LAN | server launch arguments in `strata-coder.py`, `sc_sandbox.py`, `sc_data.py` |
| Container/WSL ports are published back onto the Windows loopback (`-p 127.0.0.1:<port>`) or via Unix-socket relays — never `0.0.0.0` | `sc_sandbox.start_strata_host_relay`, `localcode_lib.sandbox.WSL_RELAY_PY` |
| Every port that reaches a socket or a relay is range-validated | `localcode_lib.server._valid_port`, `sc_data` port checks |
| The status panel refuses any URL that is not `http://127.0.0.1:` | `localcode_lib.status_ui._fetch_json_dict` |
| All outbound HTTP(S) is scheme-validated, and **redirect targets are re-validated** at every hop | `localcode_lib.util._validate_http_url`, `_SafeRedirectHandler` |

## 5. Untrusted input hardening

| Measure | Where |
|---|---|
| **Archive extraction**: rejects absolute paths, drive letters, `..` traversal, NUL bytes, symlinks/hardlinks/FIFOs/device files, and extraction into any symlink or reparse point; uses Python's `filter="data"` on modern tarfile | `localcode_lib.util._validate_archive_member_path`, `extract_archive` |
| **Symlink/reparse defenses** everywhere a file is created or opened with privileges that matter: lock files, log files, server logs, extraction targets, model directories | `localcode_lib.console._is_symlink_or_reparse`, used across the library and `strata-coder.py` |
| Server responses are **size-capped** before parsing (1 MB for API reads, a separate cap for the status panel) | `localcode_lib.server._MAX_RESPONSE_BYTES`, `localcode_lib.status_ui.MAX_STATUS_BYTES` |
| Text returned by the server is stripped of control characters, ANSI escapes, and Unicode bidi overrides before it reaches the terminal (terminal-injection defense) | `localcode_lib.console._clean_server_text` |
| The API key is only ever accepted in the exact hex format above — no commas (Strata splits on commas), no header-unsafe bytes | `localcode_lib.server._safe_api_key` |
| Lock files refuse to open through symlinks and are created `0600` | `localcode_lib.console._open_lock_handle` |

## 6. Incident handling and forensics

| Measure | Where |
|---|---|
| Every run keeps a transcript (`logs\run-*.log`, capped retention) | `localcode_lib.console.open_transcript`, `strata-coder.py` |
| The server's output always lands in `logs\server.log` (previous run kept as `server.prev.log`) | `strata-coder.py` (Start Strata) |
| On an unexpected crash, an **incident bundle** (`logs\incident-<timestamp>.log`) captures the reason, version, saved state, the run-log path, and the last 200 lines of both server logs — with the API key redacted | `write_incident_bundle` |
| Setup runs are serialized by a lock file so two runs cannot race on the same install | `localcode_lib.console` lock helpers |

## 7. What the tool covers, and what belongs to the environment

An honest split, because no launcher script can claim the whole security picture:

**Covered by this tool**

- **Access control to the model**: an API key on every `/v1` endpoint, with rotation,
  owner-only key files, and redaction from logs (§1)
- **Exposure**: nothing listens beyond the loopback interface in any mode (§4), which also
  removes the remote denial-of-service surface by design
- **Supply chain**: hash-verified downloads, a pinned Strata version, validated version
  tags, and post-download model fingerprints (§2)
- **Containment**: optional container isolation for the server and/or the agent — internal
  network, non-root user, no privilege escalation, read-only mounts, denied web tools,
  dead-proxy sinkhole (§3)
- **Forensics**: transcripts, server logs, and a redacted incident bundle on unexpected
  failures (§6)

**Belongs to the environment, not the tool**

- Disk encryption (BitLocker/FileVault/LUKS), endpoint protection, and workstation logon /
  MFA — the tool adds no storage of its own and no second user, so these are the OS's job
- Authorization paperwork, use-case registration, and data-classification decisions —
  organizational, owned by whoever operates the machine
- Backup, recovery, and incident-response planning — the tool contributes levers
  (`-Stop`, `-RotateApiKey` to invalidate a leaked key, sandbox modes to contain a suspect
  agent, the incident bundle as evidence) but the plan itself is the organization's

**Not applicable to this tool**

- Training-pipeline controls (bias mitigation, data poisoning defenses, dataset
  versioning, PII stripping): no training, fine-tuning, or data ingestion happens here —
  it runs inference on locally downloaded weights
- Drift monitoring and production accuracy alerts: there is no production inference
  service, only a local one on the operator's own machine

### Alignment with the OWASP Top 10 (LLM and Agentic Applications)

| OWASP item | How this tool addresses it |
|---|---|
| LLM04 / ASI04 Supply chain | SHA-256 verification of every download, pinned Strata version, validated version tags, model fingerprinting (§2) |
| LLM06 Unbounded consumption | Loopback-only exposure removes the remote attack surface; context/output limits are set from the server's reported capacity (`strata-coder.py`, OpenCode config) |
| LLM08 Hidden context / credential exposure | No credentials in the repo or prompts; key outside the repository, owner-only files, redacted logs (§1) |
| LLM10 / ASI05 Improper output handling / RCE | The agent's shell runs inside the optional sandbox with denied commands and a dead-proxy sinkhole (§3); terminal-injection stripping on server text (§5) |
| ASI02 Tool misuse | `webfetch`/`websearch` denied and dangerous bash commands denied in isolated mode (§3) |

## 8. Known limitations (stated plainly)

1. **First-download trust**: hashes pin artifacts from the moment they are fetched; a
   compromised *initial* fetch is caught only by the source's published hash (GitHub
   releases) — GGUF weights have no out-of-band hash to compare against at download time.
2. **Environment-passed key**: readable by other local processes running as the same user
   (it is no longer on a command line); mitigated by isolation modes, inherent to the
   design otherwise.
3. **Single-user by design**: no accounts, no per-user authorization, no audit of *who* used
   the key — every local process that can read `%LOCALAPPDATA%` under the same user can use
   the model. That is the OS's boundary, not the tool's.
4. **Model quality controls** (bias, drift, hallucination guardrails) belong to the model and
   its evaluation, not to this launcher.