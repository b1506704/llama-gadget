# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

PyQt6 desktop gadget for CachyOS/Linux that chats with, monitors, and toggles local `llama.cpp` inference profiles across two NVIDIA GPUs. It is machine-specific by design: it shells out to `systemctl --user`, `systemd-run`, and `nvidia-smi`, and `llama_gadget/profiles.py` hardcodes paths to the companion project `~/Production/Image Description GGUF` (llama.cpp build + `start-server.sh`), overridable via `LLAMA_PROJECT`, `QWEN_MODEL_DIR`, and `AGENT_GPU0_CTX` env vars. Don't "port" these to be cross-platform.

## Commands

```bash
./run.sh                                        # run the app (prefers .venv/bin/python)
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v   # full test suite
QT_QPA_PLATFORM=offscreen python -m unittest tests.test_tools -v    # one module
QT_QPA_PLATFORM=offscreen python -m unittest tests.test_tools.ToolTests.test_read_and_listing  # one test
python -m compileall -q llama_gadget tests      # syntax check
./install.sh [--autostart]                      # desktop menu entry / autostart
npm run deploy                                  # menu entry + login autostart
npm run app:start                               # launch now as a transient systemd user app
npm run app:status / app:logs / app:stop        # manage the running app
npm run build / npm run test                    # compile check / full test suite
```

- Use a Python interpreter with PyQt6 installed (`sudo pacman -S python-pyqt6`, or the repo's `.venv`). Dependencies: PyQt6, `mcp>=2.3.0,<3`, `jsonschema>=4.23,<5`.
- Tests need no GPU or model: `tests/support.py` ships a fake streaming OpenAI-compatible SSE server; tests use temp workspaces/databases and run under `QT_QPA_PLATFORM=offscreen`.
- There is no linter/formatter config; style is hand-maintained (newer modules — `chat.py`, `tools.py`, `tool_catalog.py`, `mcp_client.py`, `mcp_config.py` — use single quotes and a denser style than the older ones). Match the file you are editing.

## Architecture

Three threads cooperate: the Qt UI thread (`Gadget` in `app.py`), one `ChatWorker(QThread)` per turn (`chat.py`), and a dedicated asyncio thread inside `MCPManager` (`mcp_client.py`). Communication is Qt signals downward/strands upward, plus a condition variable for the approval round-trip.

**Turn lifecycle.** `Gadget.send()` builds the payload (system prompt, folder context, attachments) and starts a `ChatWorker`, which does the agentic loop itself: stream SSE from `/v1/chat/completions` via raw `http.client` (no requests/aiohttp), collect streamed tool-call fragments, execute them, append `assistant`+`tool` messages, and repeat — bounded by `max_rounds=16` / `max_executions=32`. Protocol messages stream back to the UI via `exchange_completed`/`message_completed`; `Gadget._on_exchange` persists each complete exchange to SQLite in one transaction **on the UI thread** (`Database.add_exchange`). Tool protocol data lives in the `messages.metadata` JSON column.

**Approval bridge.** `ChatWorker._approve()` emits `approval_requested` and blocks on a condition variable; the UI's modal calls `worker.decide(approval_id, bool)`. Each approval gets a unique `call_id:sequence` identity so a late answer can't authorize a different invocation. YOLO mode just auto-approves in the UI. Cancel propagates via `threading.Event` + socket shutdown; `Stop` never undoes completed side effects.

**Profiles → systemd.** `profiles.py` defines three frozen `Profile`s. `services` is a persistent unit (`llama-services.service`, `managed=True`) installed by the companion project; the others run as transient `systemd-run --user` units. Each profile has a `conflicts` tuple: the dual-GPU `agent-qwen4` profile parks `services`/`agent-gpu0` and restores `services` when stopped — conflict handling is the caller's job (`Gadget._on_profile`/`toggle_service`). `service.py` provides health (`/health`), context size (`/props`), model info (`/v1/models`), and `nvidia-smi` stats polled by a UI timer.

**Tool routing.** `ToolRegistry` (`tools.py`) = built-in workspace tools; `ToolCatalog` (`tool_catalog.py`) is the frozen per-turn router that wraps it plus MCP tools from an `MCPManager` snapshot. MCP tool names are rewritten to `mcp_<server>_<name>_<sha256-16>`; input schemas must be object schemas with local-only refs and are enforced with jsonschema. Approval policy lives in the catalog: built-ins per `DEFINITIONS`, every MCP call always. `ChatWorker` enforces approval and re-prepares arguments before execution (`prepared=True` refuses if the target changed between approval and execution) — the registry's `execute()` deliberately does not check approval itself.

**Workspace-tool hardening** (`tools.py` — don't weaken these): paths must resolve inside the workspace; file access walks components from `/` with `O_NOFOLLOW` directory descriptors so symlink swaps can't escape; writes are temp-file + `os.replace` atomic; output bounded to 64 KiB; bash runs in its own process group with 60s timeout and group `SIGKILL` (also kills background descendants holding pipes).

**MCP client.** `MCPManager` owns an asyncio loop on a daemon thread; one "actor" task per server (stdio or Streamable HTTP only). A `generation` counter stamped on tools/clients invalidates everything on reconnect — a call referencing a stale generation fails instead of hitting a server the user disconnected. Config is strictly validated, stored atomically at `~/.config/llama-gadget/mcp.json` (0o600), `${env:VAR}` expanded at resolve time, and resolved secret values redacted from tool descriptions, errors, and results before they can reach the model. Servers connect only on explicit Connect/Refresh, never on launch or config save.

**Persistence** (`db.py`): SQLite at repo root (`llama_gadget.db`, gitignored). Tables: `users` (system prompt keyed by hostname), `sessions`, `messages` (with `attachments` and `metadata` JSON), `clips` (50-entry clipboard ring buffer).

**Supporting modules.** `files.py` parses attachments (incl. `.docx` via zip+XML, `.pdf` via `pdftotext`/`pypdf`) and does the git-aware folder-context scan; `images.py` downscales vision attachments to ≤1568px, flattens alpha onto white, and embeds as JPEG data URLs; `chat_ui.py`/`tool_ui.py` hold dialogs and per-message widgets.

**Theme & accessibility.** All colors come from the tokens in the `llama_gadget/theme/` package (`DARK_TOKENS`/`LIGHT_TOKENS`); `stylesheet(tokens, scale)` is set once on `Gadget` and cascades to dialogs parented to it — don't add hardcoded hex colors or per-dialog stylesheets. `tests/test_theme.py` gates every token pairing at WCAG AA (4.5:1 text, 3:1 UI/focus ring). `a11y.py` holds app-wide event filters owned by `Gadget`: `KeyboardFocusTracker` (sets the `keyboardFocus` property → focus ring, keyboard only), `OverlayFocusTrap` (auto-traps Tab in every shown `QDialog`, restores focus to the trigger or `Gadget.input`), and `ZoomShortcuts` (Cmd/Ctrl + = / - / 0 → `UiScaleState`, persisted as `ui_scale`). New interactive controls need a readable accessible name: use `register_accessible_control` for icon-only/input widgets; `accessibility_gaps` in `tests/test_a11y.py` enforces this.

## Design docs

Feature specs, plans, and execution logs live in `docs/superpowers/{specs,plans,execution}/` — check the matching dated doc before extending tool calling or MCP behavior.
