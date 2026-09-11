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


def _default_gateway_host() -> str | None:
    """Return http://<default-route-gateway>:11434, or None if it can't be
    determined. Used as a fallback host when Ollama runs on a machine reached
    through this box's default gateway — WSL2 (Windows host), a Linux VM
    under a hypervisor's NAT (e.g. Apple Virtualization's 192.168.64.1,
    UTM, VirtualBox NAT), or similar setups where the "other side" of the
    default route is the box actually running Ollama. That gateway IP can
    drift (DHCP lease renewal, VM network mode reverting to NAT after a
    restart, host reboot), so this is only a fallback — LOCAL_MODEL_HOST in
    .env stays the primary, documented source of truth."""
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

    # Try the configured host first. If that fails, fall back to the current
    # default-gateway IP — on WSL2, a Linux VM under a hypervisor's NAT
    # (Apple Virtualization, UTM, VirtualBox, etc.), or similar setups, the
    # host actually running Ollama sits on the other side of the default
    # route, and that gateway IP can drift (DHCP renewal, VM network mode
    # flipping back to NAT after a restart) even though LOCAL_MODEL_HOST in
    # .env stays pinned to the old address.
    primary_host = _host()
    candidates = [primary_host]
    fallback_host = _default_gateway_host()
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
    default-gateway fallback. None if neither responds."""
    primary_host = _host()
    candidates = [primary_host]
    fallback_host = _default_gateway_host()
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
