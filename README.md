# Llama Gadget

Small PyQt6 desktop gadget and utility for CachyOS to chat with, monitor, and toggle local `llama.cpp` and Basalt inference profiles across multiple GPUs.

## Profiles

The gadget selects **Basalt · Qwen4 Uncensored** on first launch and remembers later selections. Selecting a profile does not start the model. Click **Start** to load it.

- **Services (always-on)**: Qwen3.5-9B IQ4_XS pinned to **GPU 1** (RTX 3050), port `8080`, **128K context**, with the Qwen3.5-9B `mmproj-F16` sidecar for **image analysis** (the vision encoder runs on CPU via `--no-mmproj-offload` so the tier stays inside its VRAM budget — a few seconds per image). Supports image file attachment, image drag & drop, and direct clipboard image pasting (`Ctrl+V`). Managed by `systemd --user` (`llama-services.service`).
- **Agent GPU0 (Fast agentic workflow)**: Qwen3.5-9B IQ4_XS pinned to **GPU 0** (RTX 5060 Ti), port `8081`, **256K context** (native), `--jinja` enabled for tool calling and agentic tasks. Runs alongside the services tier with ~68 tok/s generation.
- **Basalt · Qwen4 Uncensored** runs AtomicChat v6 + Repair NVFP4 at 128K with vision and tool calls. It uses Blackwell GPU0 only, on port `8082`. Starting it parks the GPU0 agent if needed. Stopping it restores that agent. GPU1 services stay available.
- **Agent Qwen4 (optional llama.cpp)** uses the original UD-IQ4_XS GGUF shards and BF16 projector on both GPUs at 128K on port `8080`. It parks services and conflicts with both single-GPU agents. Restore all three files to the companion launcher's model directory to use this profile after removing its weights.

### Install Basalt on Linux x64

Extract the [Basalt v0.11.0 Linux x64 release](https://github.com/jesdga95/basalt/releases/tag/v0.11.0) into `~/Production/basalt` with `bin/basalt` directly underneath. The tested system has a 16 GiB RTX 5060 Ti, 32 GiB RAM, CUDA 13 and cuBLAS 13. Override `BASALT_PROJECT` and `BASALT_MODEL_DIR` in the gadget environment for other paths. Use the pinned [AtomicChat pack](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-Basalt/tree/c060f145b58228bb3b06cb953be2554eac9c9705).

```bash
cd "${BASALT_PROJECT:-$HOME/Production/basalt}"
uv sync --frozen
bin/basalt doctor
models="${BASALT_MODEL_DIR:-$PWD/models}"
pack=Qwen4-35B-A3B-Uncensored-v6-Repair-NVFP4.basalt
hf download AtomicChat/Qwen4-35B-A3B-Uncensored-Basalt "$pack" --revision c060f145b58228bb3b06cb953be2554eac9c9705 --local-dir "$models"
echo "a94238c84680661965478d5d4e99afe65b00e6076e1c6cdee6f222c277d1d894  $models/$pack" | sha256sum -c -
```

After the checksum passes, select **Basalt · Qwen4 Uncensored** and click **Start**. The gadget generates `basalt-gadget-agent-basalt.json` and launches the `basalt-agent` user unit. Expect **loading** until `http://127.0.0.1:8082/health` reports `loaded=true`. Inspect failures with `journalctl --user -u basalt-agent`. Repair and vision are bundled. The 11 GiB expert budget leaves room for desktop applications and GPU1 services.

## Features

- **Profile switching & service toggle**: Start/Stop button and system tray icon (green = online, amber = loading, red = offline).
- **Live monitoring**:
  - Live generation speed (tok/s during streaming and final prompt/generation stats from `llama.cpp`).
  - Context tokens used vs context window limit (`n_ctx`), plus turn count.
  - Per-GPU hardware monitoring: GPU utilization %, VRAM used/total, and temperatures via `nvidia-smi`.
  - Endpoint URL and loaded model metadata (`n_params`, context size).
- **Editable Endpoint**: Modify the OpenAI-compatible endpoint URL directly using the ✎ button in the header or via the Settings tab. Persisted per profile with automatic URL sanitization and one-click reset to default.
- **Rich formatting**: Markdown rendering (tables, code blocks, lists) with per-message timestamps.
- **Persistent Chat History**: SQLite storage (`llama_gadget.db` in project root, gitignored). Browse, open, and delete past sessions.
- **Folder Context**: Smart git-aware folder scanner (skips binaries, node_modules, lockfiles, virtual environments). Priority ranking (docs → config → source) and interactive selection dialog sized to the available context window.
- **File & Image attachments**:
  - Text: `.txt`, `.md`, `.py`, `.json`, `.csv`, `.html`, `.docx`, `.pdf` (via `pdftotext` or `pypdf`).
  - Vision mode: `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`, clipboard image paste.
- **Clipboard memory**: Automatically saves text copies to an SQLite ring buffer (last 50 clips). Quick menu via `📋 Clips` button or `Ctrl+Shift+V`.
- **Customizable System Prompts**: Saved per user (defaults to PC hostname) and per profile.
- **Local agent tools & MCP**: Workspace file reads/listings, approved file writes and bash commands, Model Context Protocol (MCP) server integration (stdio and Streamable HTTP), streamed tool calls, and automatic continuation to a final answer. Tool requests and results persist in chat history.
- **Chat Controls & Previews**:
  - Show tool details toggle (initially off): hide protocol request/result JSON to keep transcripts clean while keeping assistant prose and approval dialogs visible.
  - Exact-text response copying: Copy button copies assistant Markdown/code directly to clipboard with brief visual confirmation.
  - Stored-image previews: clickable thumbnails in composer and historical messages open a resizable viewer with fit-to-window and actual-size modes, decoded safely from stored data.
  - Tool inspector: browse available built-in and MCP tools, schemas, and provider statuses.
  - YOLO mode: optional checkbox to auto-approve all tool calls (file writes, bash, MCP) without prompting.
- **Gadget mode**: Frameless, translucent background, stays-on-top, draggable. Closing window minimizes to the system tray.
- **Keyboard-first navigation** (`Ctrl` on Linux/Windows, `Cmd` on macOS):
  - `Ctrl+K` command palette: fuzzy-search every action, model profile and view; recently used commands first; `↑`/`↓` wrap, `Enter` runs, `Esc` closes and returns focus.
  - `Ctrl+/` (or `?` outside text fields) opens a read-only shortcut cheat sheet grouped by category.
  - Highlights: `Ctrl+M` / `Ctrl+Shift+M` next/previous model, `Ctrl+N` new chat, `Ctrl+I` focus prompt, `Ctrl+B` sidebar, `Ctrl+,` settings, `Ctrl+Shift+T` tool panel (`Ctrl+Return` / `Ctrl+Shift+K` connect / disconnect MCP inside it), `Ctrl+Shift+P` parameter controls, `Ctrl+Shift+D` dark/light theme.
  - `Tab` / `Shift+Tab` follow the visual layout (the prompt box no longer swallows `Tab`), focus stays inside open dialogs, and list arrows wrap.

## Run
```bash
sudo pacman -S python-pyqt6   # or: pip install -r requirements.txt
./run.sh

# npm conveniences (no Node dependencies are required):
npm run start          # run in the foreground
npm run build          # Python syntax/compile validation
npm run test           # full offscreen test suite
npm run deploy         # install menu entry + login autostart
npm run deploy:menu    # install menu entry only
npm run deploy:stop    # remove menu/autostart entries
npm run app:start      # launch now as a transient systemd user app
npm run app:status     # inspect the running app
npm run app:logs       # follow app logs
npm run app:stop       # stop the transient app
```

## Using agent tools & MCP

Select **Agent GPU0** or **Agent Qwen4**, then check **Enable tools**. Tools start disabled. Built-in workspace tools require selecting **Workspace…**, while MCP tools can be used independently without a local workspace directory.

### Built-in workspace tools
- `read_file(path)` and `list_directory(path)` run automatically within the selected workspace. Paths that resolve outside it are rejected, including symlinks.
- `write_file(path, content)` shows the destination and complete proposed content for approval. It replaces the file atomically.
- `bash_command(command)` shows the exact command for approval. Approved commands run as your desktop user with the workspace as their working directory. They are **not sandboxed**.

### Model Context Protocol (MCP) tools
Configure external tools via **Settings → Configure MCP…** or inspect them via **Tools…**:
- Supports **stdio** (`command`, `args`, optional `env`, `cwd`) and **Streamable HTTP** (`url`, optional `headers`).
- Configuration is stored atomically at `~/.config/llama-gadget/mcp.json` with owner-only permissions (`0o600`).
- Environment variable expansion is supported via `${env:VARIABLE_NAME}` in `env` and `headers`. Unresolved variables raise a sanitized error. Config secrets and credentials are redacted from model context and error summaries.
- Explicit connection: launch or config changes do not auto-start servers. Click **Connect / Refresh** in the tool inspector to connect enabled servers.
- **Approval policy**: All MCP tool invocations require explicit user approval regardless of annotations. The approval dialog displays the original provider name, tool name, and formatted arguments.
- **Scope & Limitations**: Tools-only scope. OAuth login, legacy HTTP+SSE, resources, prompts, and server auto-installation are unsupported. Remote call cancellation is best-effort and does not guarantee reversing external side effects.
- Output is bounded to 64 KiB with truncation notices. Default per-call timeout is 60s (configurable between 1–300s).

### Approvals and session control
By default, file writes, bash commands, and all MCP tool calls show an approval modal. Choose **Deny** or close the dialog to refuse a call. Its denial is sent back to the agent.
- **YOLO mode**: Check the **YOLO mode** box to automatically approve all tool calls immediately without prompt modals. Use with care as actions execute right away.

**Stop** cancels the turn and terminates any running command or
MCP call; it does not undo completed side effects. Completed tool exchanges remain
in history after cancellation or a later model error. Starting a new session or
opening history waits for the active worker to finish before switching.

The endpoint must support OpenAI-compatible tool calls. Basalt streams function calls natively. The llama.cpp agents use
`--jinja`, as required by the [llama.cpp function-calling documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md).

## Tests

Use a Python interpreter with PyQt6 installed:

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
python -m compileall -q llama_gadget tests
```

Tests use temporary workspaces/databases and a local fake streaming server;
they do not require a model or GPU.
