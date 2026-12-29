"""Server profiles the gadget can switch between.

The llama.cpp servers come from the "Image Description GGUF" project (llama.cpp build + start-server.sh):
  services    - Qwen3.5-9B on GPU1 (RTX 3050), 128K ctx, always-on systemd user unit, :8080.
                Text + image analysis: mmproj runs on CPU so the tier stays inside its VRAM budget.
  agent-gpu0  - Qwen3.5-9B on GPU0 (RTX 5060 Ti), 256K context + --jinja tool calling, :8081.
                Runs next to `services` (different GPU, different port).
  agent-qwen4 - Qwen4-35B-A3B across both GPUs, 128K context, vision + --jinja tool calling, :8080.
                Sparse MoE with SSD-resident n-gram table and built-in MTP; replaces the old
                dual-GPU Qwen3.8 agent/vision profiles and therefore stops the other profiles.
  agent-basalt - AtomicChat Qwen4 Uncensored, GPU0 (Blackwell only), :8082. Override
                 BASALT_PROJECT and BASALT_MODEL_DIR to relocate the engine and pack.
Unmanaged profiles run as transient `systemd-run --user` units (survive the app, die on reboot).
"""
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(os.environ.get("LLAMA_PROJECT", Path.home() / "Production" / "Image Description GGUF"))
MODEL_DIR = Path(os.environ.get("QWEN_MODEL_DIR", "/home/lbaoanhdev97/comfy/ComfyUI/models/unet"))
SERVER_BIN = PROJECT / "build" / "bin" / "llama-server"
BASALT_PROJECT = Path(os.environ.get("BASALT_PROJECT", Path.home() / "Production" / "basalt")).expanduser().absolute()
BASALT_MODEL_DIR = Path(os.environ.get("BASALT_MODEL_DIR", BASALT_PROJECT / "models")).expanduser().absolute()
BASALT_BIN = BASALT_PROJECT / "bin" / "basalt"
BASALT_PACK = "Qwen4-35B-A3B-Uncensored-v6-Repair-NVFP4.basalt"
AGENT_CTX = int(os.environ.get("AGENT_GPU0_CTX", 262144))


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    port: int
    unit: str
    gpus: str
    vision: bool
    conflicts: tuple
    default_prompt: str
    managed: bool = False  # True: persistent unit installed by the other project
    reasoning_effort: str = "off"
    temperature: float = 0.7
    top_p: float | None = None
    top_k: int | None = None
    min_p: float | None = None
    presence_penalty: float | None = None

    engine: str = "llama.cpp"
    basalt_model: Path | None = None
    basalt_alias: str = ""
    basalt_kv: str = "int8"
    basalt_max_ctx: int = 131072

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.port}"


PROFILES = {p.key: p for p in (
    Profile("services", "Services · Qwen3.5-9B 128K+vision · GPU1 (always-on)", 8080, "llama-services.service", "GPU1", True,
            ("agent-qwen4",),
            "You are a concise, helpful assistant. When images are attached, examine them carefully "
            "(content, objects, layout, visible text) and answer precisely.", managed=True),
    Profile("agent-gpu0", f"Agent · Qwen3.5-9B {AGENT_CTX // 1024}K · GPU0", 8081, "llama-agent-gpu0", "GPU0", False,
            ("agent-qwen4", "agent-basalt"),
            "You are an agentic assistant. Work step by step: plan briefly, use the tools you are given, "
            "verify results, and ask when information is missing."),
    Profile("agent-qwen4", "Agent · Qwen4-35B-A3B 128K+vision · GPU0+1", 8080, "llama-agent-qwen4", "GPU0+GPU1", True,
            ("services", "agent-gpu0", "agent-basalt"),
            "You are an expert agentic reasoning assistant. Work step by step: plan deeply, use the tools you are given, "
            "verify results, and provide rigorous, well-reasoned solutions. When images are attached, examine them "
            "carefully (content, objects, layout, visible text) and answer precisely.",
            reasoning_effort="high", temperature=1.0, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=0.0),
    Profile("agent-basalt", "Basalt · Qwen4 Uncensored 128K+vision · GPU0 (Blackwell)", 8082,
            "basalt-agent", "GPU0", True, ("agent-gpu0", "agent-qwen4"),
            "You are an agentic assistant. Use available tools when useful, verify results, "
            "and examine attached images carefully.",
            reasoning_effort="high", temperature=0.7, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=0.0,
            engine="basalt", basalt_model=BASALT_MODEL_DIR / BASALT_PACK, basalt_alias="qwen4-uncensored"),
)}
DEFAULT_PROFILE = "agent-basalt"


def _sctl(*args, timeout=60):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=timeout)


def is_active(p: Profile) -> bool:
    return _sctl("is-active", p.unit, timeout=5).stdout.strip() in ("active", "activating")


def active_conflicts(p: Profile):
    return [PROFILES[c] for c in p.conflicts if is_active(PROFILES[c])]


def _run_transient(p: Profile, cmd, env=None, cwd=None):
    args = ["systemd-run", "--user", f"--unit={p.unit}", "--collect", "--quiet",
            "-p", "Restart=on-failure", "-p", "RestartSec=5", "-p", "TimeoutStopSec=15"]
    for k, v in (env or {}).items():
        args += ["-E", f"{k}={v}"]
    if cwd:
        args += ["-p", f"WorkingDirectory={cwd}"]
    return subprocess.run(args + ["--", *map(str, cmd)], capture_output=True, text=True, timeout=30)


def _basalt_config(p):
    return {
        "version": 2,
        "models": [{"model": str(p.basalt_model), "alias": p.basalt_alias, "gpu": 0,
                    "kv": p.basalt_kv, "max-context": p.basalt_max_ctx,
                    "vision": "dynamic" if p.vision else "off",
                    # AB#1780: leave RAM for the desktop and GPU1 services at 128K.
                    "resident-budget-gib": 11}],
        "server": {"host": "127.0.0.1", "port": p.port},
    }


def _write_basalt_config(p):
    path = BASALT_PROJECT / f"basalt-gadget-{p.key}.json"
    data = (json.dumps(_basalt_config(p), indent=2) + "\n").encode()
    if path.exists() and path.read_bytes() == data:
        return path
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return path


def check_install(p):
    """Check prerequisites before stopping any conflicting profile."""
    if p.key == "agent-qwen4" and PROJECT == Path.home() / "Production" / "Image Description GGUF":
        # The bundled companion launcher uses a fixed directory for the dual-GPU GGUF.
        root = Path.home() / "comfy/ComfyUI/models/unet"
        for name in ("Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
                     "Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf", "mmproj-Qwen4-35B-A3B-BF16.gguf"):
            if not (root / name).is_file():
                raise RuntimeError(f"Missing {root / name}. Restore the GGUF profile or select Basalt.")
    if p.engine == "basalt":
        if not BASALT_BIN.is_file() or not os.access(BASALT_BIN, os.X_OK):
            raise RuntimeError(f"Install {BASALT_BIN} and run basalt doctor")
        if not p.basalt_model or not p.basalt_model.is_file():
            raise RuntimeError(f"Missing pack {p.basalt_model}. Install it and run basalt doctor.")


def start(p: Profile):
    """Start a profile's server (idempotent). Conflicting profiles must be stopped by the caller."""
    if is_active(p):
        return
    if p.managed:
        _sctl("start", p.unit, timeout=240)
    elif p.engine == "basalt":
        check_install(p)
        cfg = _write_basalt_config(p)
        r = _run_transient(p, [BASALT_BIN, "serve", "--config", cfg],
                           env={"CUDA_VISIBLE_DEVICES": "0"}, cwd=BASALT_PROJECT)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "systemd-run failed")
    elif p.key == "agent-gpu0":
        cmd = [SERVER_BIN, "-m", MODEL_DIR / "Qwen3.5-9B-IQ4_XS.gguf",
               "-c", AGENT_CTX, "--jinja", "-ngl", 99, "-sm", "none", "-mg", 0,
               "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--flash-attn", "on",
               "--port", p.port, "--host", "127.0.0.1", "--parallel", 1, "-t", 12, "-tb", 16, "-ub", 1024]
        r = _run_transient(p, cmd, env={"CUDA_VISIBLE_DEVICES": "0"})
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "systemd-run failed")
    elif p.key == "agent-qwen4":
        r = _run_transient(p, [PROJECT / "start-server.sh", p.port, "qwen4"], cwd=PROJECT)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "systemd-run failed")


def stop(p: Profile):
    _sctl("stop", p.unit, timeout=60)
    _sctl("reset-failed", p.unit, timeout=10)
