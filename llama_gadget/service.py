"""Control + health-check for local inference profiles."""
import json
import subprocess
import urllib.request

UNIT = "llama-services.service"
BASE_URL = "http://127.0.0.1:8080"


def _systemctl(*args, timeout=60):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=timeout)


def unit_state(unit=UNIT) -> str:
    """systemd ActiveState: active, inactive, activating, failed, ..."""
    try:
        return _systemctl("is-active", unit, timeout=5).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def healthy(base_url=BASE_URL, engine="llama.cpp") -> bool:
    try:
        with urllib.request.urlopen(base_url + "/health", timeout=1.5) as r:
            return r.status == 200 and (engine != "basalt" or json.load(r).get("loaded") is True)
    except Exception:
        return False


def status(base_url=BASE_URL, unit=UNIT, engine="llama.cpp") -> str:
    """One of: online, loading, offline (the unit must be running AND answering /health)."""
    if unit_state(unit) in ("active", "activating"):
        return "online" if healthy(base_url, engine) else "loading"
    return "offline"


def start():
    return _systemctl("start", UNIT, timeout=240)


def stop():
    return _systemctl("stop", UNIT, timeout=60)


def n_ctx(base_url=BASE_URL, engine="llama.cpp", fallback=None):
    """Server context window size, or None."""
    try:
        with urllib.request.urlopen(base_url + "/props", timeout=2) as r:
            value = json.load(r)["default_generation_settings"]["n_ctx"]
            if engine != "basalt" or (type(value) is int and value > 0):
                return value
    except Exception:
        pass
    return fallback if engine == "basalt" else None


def gpu_stats():
    """List of dicts (index, name, util %, mem_used MiB, mem_total MiB, temp C) via nvidia-smi."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return []
    gpus = []
    for line in out.strip().splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) == 6:
            gpus.append(dict(index=int(f[0]), name=f[1].replace("NVIDIA GeForce ", ""), util=int(f[2]),
                             used=int(f[3]), total=int(f[4]), temp=int(float(f[5]))))
    return gpus


def model_info(base_url=BASE_URL, engine="llama.cpp"):
    """(model file name, size string) of the loaded model, or None."""
    from pathlib import Path
    try:
        with urllib.request.urlopen(base_url + "/v1/models", timeout=2) as r:
            m = json.load(r)["data"][0]
    except Exception:
        return None
    if engine == "basalt" and not m.get("id"):
        return None
    n = (m.get("meta") or {}).get("n_params")
    return Path(m["id"]).name, (f"{n / 1e9:.1f}B params" if n else "")
