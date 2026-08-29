"""
local_model.py — Ollama wrapper for local LLM inference.

Provides a simple `generate()` function that talks to a local Ollama instance
(default: http://localhost:11434).  Configure via environment variables:

    LOCAL_MODEL_NAME      Model to use.  Default: qwen2.5:14b
    LOCAL_MODEL_HOST      Ollama host.   Default: http://localhost:11434
    LOCAL_MODEL_TIMEOUT   Request timeout in seconds.  Default: 300

Usage:
    from local_model import generate

    text = generate(system="You are helpful.", user="Say hi.")
    print(text)
"""

import os
import json
import subprocess
import urllib.request
import urllib.error
from typing import Generator

_DEFAULT_MODEL = "qwen2.5:14b"
_DEFAULT_HOST  = "http://localhost:11434"
_DEFAULT_TIMEOUT = 300  # seconds


def _host() -> str:
    return os.environ.get("LOCAL_MODEL_HOST", _DEFAULT_HOST).rstrip("/")


def _model() -> str:
    return os.environ.get("LOCAL_MODEL_NAME", _DEFAULT_MODEL)


def _timeout() -> int:
    return int(os.environ.get("LOCAL_MODEL_TIMEOUT", str(_DEFAULT_TIMEOUT)))


def _is_wsl() -> bool:
    try:
        with open("/proc/version") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


def _wsl_gateway_host() -> str | None:
    """On WSL2, Ollama commonly runs on the Windows host, reached via the
    default-route gateway IP (e.g. 172.x.x.1). That IP can change across a
    Windows reboot, so this is used as a fallback when LOCAL_MODEL_HOST is
    unreachable — not as the primary source of truth."""
    if not _is_wsl():
        return None
    try:
        out = subprocess.run(
            ["ip", "route", "show", "default"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout
        # "default via 172.18.176.1 dev eth0 proto kernel"
        parts = out.split()
        if "via" in parts:
            gw = parts[parts.index("via") + 1]
            return f"http://{gw}:11434"
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate(
    user: str,
    system: str = "",
    model: str | None = None,
    temperature: float = 0.3,
    stream_to_stderr: bool = False,
) -> str:
    """
    Send a chat prompt to Ollama and return the full response text.

    Args:
        user:             The user-turn message (the main prompt).
        system:           Optional system prompt.
        model:            Override the model name (defaults to LOCAL_MODEL_NAME env var).
        temperature:      Sampling temperature (lower = more deterministic).
        stream_to_stderr: If True, stream tokens to stderr while generating.

    Returns:
        The model's response as a single string.

    Raises:
        RuntimeError: If Ollama is unreachable or returns an error.
    """
    chosen_model = model or _model()

    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    payload = json.dumps({
        "model": chosen_model,
        "messages": messages,
        "stream": True,
        "options": {
            "temperature": temperature,
            # Reasoning models (e.g. gpt-oss) spend hidden "thinking" tokens
            # out of this same budget before the visible answer, so leave
            # generous headroom above input+output or generation gets cut
            # off mid-response with no error.
            "num_ctx": int(os.environ.get("LOCAL_MODEL_NUM_CTX", "24576")),
        },
    }).encode()

    # Try the configured host first. On WSL2, if that fails, fall back to
    # the current default-gateway IP — the Windows-host bridge address can
    # change across a Windows reboot even though LOCAL_MODEL_HOST in .env
    # stays pinned to the old one.
    primary_host = _host()
    candidates = [primary_host]
    fallback_host = _wsl_gateway_host()
    if fallback_host and fallback_host != primary_host:
        candidates.append(fallback_host)

    chunks: list[str] = []
    last_exc: Exception | None = None
    used_host = primary_host
    for host in candidates:
        req = urllib.request.Request(
            f"{host}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        chunks = []
        try:
            with urllib.request.urlopen(req, timeout=_timeout()) as resp:
                for raw_line in resp:
                    if not raw_line.strip():
                        continue
                    try:
                        event = json.loads(raw_line)
                    except json.JSONDecodeError:
                        continue
                    delta = event.get("message", {}).get("content", "")
                    if delta:
                        chunks.append(delta)
                        if stream_to_stderr:
                            import sys
                            print(delta, end="", flush=True, file=sys.stderr)
                    if event.get("done"):
                        break
            used_host = host
            last_exc = None
            break
        except urllib.error.URLError as exc:
            last_exc = exc
            continue

    if last_exc is not None:
        raise RuntimeError(
            f"Cannot reach Ollama at {primary_host}"
            + (f" (also tried fallback {fallback_host})" if fallback_host and fallback_host != primary_host else "")
            + ".  Is it running?  Start it with: ollama serve\n"
            f"Original error: {last_exc}"
        ) from last_exc

    if used_host != primary_host:
        import sys
        print(
            f"[local_model] Note: {primary_host} was unreachable; used {used_host} instead. "
            f"Consider updating LOCAL_MODEL_HOST in .env.",
            file=sys.stderr,
        )

    if stream_to_stderr:
        import sys
        print(file=sys.stderr)  # newline after streaming

    return "".join(chunks)


def _resolve_host() -> str | None:
    """Return the first reachable Ollama host: the configured one, or the
    WSL2 gateway fallback. None if neither responds."""
    primary_host = _host()
    candidates = [primary_host]
    fallback_host = _wsl_gateway_host()
    if fallback_host and fallback_host != primary_host:
        candidates.append(fallback_host)
    for host in candidates:
        try:
            with urllib.request.urlopen(f"{host}/api/tags", timeout=10) as resp:
                if resp.status == 200:
                    return host
        except Exception:
            continue
    return None


def check_model_available(model: str | None = None) -> bool:
    """Return True if the model is already pulled locally."""
    chosen_model = model or _model()
    host = _resolve_host()
    if host is None:
        return False
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=10) as resp:
            data = json.loads(resp.read())
        names = [m.get("name", "") for m in data.get("models", [])]
        # Ollama names can be "qwen2.5:14b" or "qwen2.5:14b-instruct-q4_K_M"
        return any(chosen_model.split(":")[0] in n for n in names)
    except Exception:
        return False


def ensure_model(model: str | None = None, verbose: bool = True) -> None:
    """Pull the model if not already available (blocking).

    Pulls via the Ollama HTTP API rather than shelling out to the `ollama`
    CLI — on setups like WSL2, Ollama runs on a separate host (e.g. the
    Windows machine) and no local `ollama` binary exists to shell out to.
    """
    import sys
    chosen_model = model or _model()
    if check_model_available(chosen_model):
        return
    host = _resolve_host()
    if host is None:
        raise RuntimeError(
            f"Cannot reach Ollama at {_host()} to pull '{chosen_model}'. "
            f"Is the Ollama server running and reachable?"
        )
    if verbose:
        print(f"[local_model] Pulling model '{chosen_model}' from Ollama registry via {host}…", file=sys.stderr)
    req = urllib.request.Request(
        f"{host}/api/pull",
        data=json.dumps({"model": chosen_model, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=1800) as resp:
        for raw_line in resp:
            if not raw_line.strip():
                continue
            try:
                event = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if verbose and "status" in event:
                print(f"[local_model] {event['status']}", file=sys.stderr)
            if event.get("error"):
                raise RuntimeError(f"Ollama pull failed: {event['error']}")
