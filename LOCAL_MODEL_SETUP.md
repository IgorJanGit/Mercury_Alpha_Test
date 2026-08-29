# Local Model Setup

Run the build and proposal phases entirely locally using **Ollama** — no Claude API cost for these steps. Browser automation (scout, submit) still uses Claude Code.

## This machine (Windows + WSL2)

Ollama runs on the **Windows host**, not inside WSL2 — there's no `ollama` binary in this Linux environment, and none is needed. WSL2 reaches it over the NAT bridge at the Windows host's gateway IP.

Current `.env`:

```bash
LOCAL_MODEL_HOST=http://172.18.176.1:11434
LOCAL_MODEL_NAME=gpt-oss:20b
```

Models already pulled on the Windows host (checked 2026-08-28):

| Model | Size | Use |
|---|---|---|
| `gpt-oss:20b` | 12.7 GB (MXFP4, GPU-resident) | Default — build + propose. Reasoning-capable, fully offloaded to the RX 7800 XT (16 GB VRAM). ~2–3s for a short reply once warm, ~30s cold-load. |
| `llama3.2:3b` | 2.0 GB | Fast fallback if `gpt-oss:20b` feels slow for a batch run |
| `nomic-embed-text` | 274 MB | Embeddings (not currently wired into this pipeline) |

Confirmed working end-to-end: `local_model.generate()` reaches the Windows host, and `python scripts/build_application_local.py --all` runs cleanly (scans jobs, calls Ollama, exits 0).

**Known gotcha**: the WSL2↔Windows bridge IP (`172.18.176.1` above) is the default-route gateway assigned by Windows' NAT, and it *can* change after a Windows reboot. `scripts/local_model.py` now auto-falls-back to whatever the current gateway IP is if the configured `LOCAL_MODEL_HOST` stops responding (WSL detection via `/proc/version`), and prints a note to stderr telling you to update `.env` when that happens. If you want to silence the note permanently, just re-sync `.env`:

```bash
ip route show default | awk '{print $3}'
# then update LOCAL_MODEL_HOST=http://<that-ip>:11434 in .env
```

To pull a different/better model on the Windows host, run this **in a Windows terminal** (PowerShell/cmd), not in WSL:

```powershell
ollama pull qwen2.5:14b
```

Everything below (LaTeX, usage, env vars) applies the same regardless of OS — skip the Mac-specific install section (next) unless you're setting this up on a Mac.

---

## Mac setup (reference)

### 1. Install Ollama

```bash
brew install ollama
```

Or download from https://ollama.com/download.

### 2. Pull a model

```bash
# Recommended — great quality, fits 16 GB RAM
ollama pull qwen2.5:14b

# Faster, lower quality — fits 8 GB RAM
ollama pull qwen2.5:7b

# Alternatives
ollama pull llama3.1:8b
ollama pull mistral:7b
```

### 3. Start the Ollama server

```bash
ollama serve
```

Keep this running in a separate terminal tab while you use the pipeline.
Ollama starts automatically on macOS after `brew install` if you enable the launchd service:

```bash
brew services start ollama
```

### 4. Install a LaTeX compiler

```bash
brew install tectonic
# Or BasicTeX (smaller than full MacTeX)
brew install --cask basictex
```

---

## What runs locally vs what still uses Claude

| Phase | Default | With local model |
|---|---|---|
| **Scout** (browser) | Claude Code + haiku | Still Claude (browser automation required) |
| **Build** (resume + cover letter) | Claude haiku agent | **Ollama — free** |
| **Submit** (browser) | Claude Code + haiku | Still Claude (browser automation required) |
| **Upwork Propose** | Claude haiku agent | **Ollama — free** |

The build and propose phases consume the most tokens per run. Switching them to local can cut API spend by 60–80%.

---

## Usage

### Build resume + cover letter locally

```bash
# Build all scouted jobs (no API cost)
pipeline build-local

# Or with explicit env var
LOCAL_MODEL=1 pipeline build

# Build a single job directly
python scripts/build_application_local.py data/jobs/acme_swe_a1b2c3d4/

# Build all scouted jobs via script
python scripts/build_application_local.py --all
```

### Write Upwork proposals locally

```bash
# Write proposals for all scouted contracts (no API cost)
pipeline upwork propose-local

# Or with explicit env var
LOCAL_MODEL=1 pipeline upwork propose

# Single contract
python scripts/upwork_propose_local.py data/contracts/acme_react_a1b2c3d4/

# All scouted contracts
python scripts/upwork_propose_local.py --all
```

### Use a different model

```bash
LOCAL_MODEL_NAME=llama3.1:8b pipeline build-local

# Or set in .env
echo 'LOCAL_MODEL_NAME=qwen2.5:7b' >> .env
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LOCAL_MODEL` | (unset) | Set to `1` to enable local mode in pipeline |
| `LOCAL_MODEL_NAME` | `qwen2.5:14b` | Ollama model name |
| `LOCAL_MODEL_HOST` | `http://localhost:11434` | Ollama server URL |
| `LOCAL_MODEL_TIMEOUT` | `300` | Request timeout in seconds |

Add these to your `.env` file:

```bash
LOCAL_MODEL=1
LOCAL_MODEL_NAME=qwen2.5:14b
```

---

## LaTeX compiler

The build script compiles PDFs using **tectonic** (preferred) or **pdflatex**. On this machine, `tectonic` is already installed at `~/.local/bin/tectonic`. For Mac, see the install step above.

---

## Quality notes

- **qwen2.5:14b** produces resume/cover letter quality comparable to Claude haiku for most jobs
- For highly technical roles, Claude haiku may still produce better tailoring — use `pipeline build` (Claude) for those
- The selection prompt uses `temperature=0.2` to keep outputs deterministic
- If a PDF fails to compile, the raw `.tex` files are saved in the job directory for manual inspection

---

## Troubleshooting

**"Cannot reach Ollama" (Mac)**
→ Start the server: `ollama serve`

**"Cannot reach Ollama" (this machine / WSL2)**
→ Ollama runs on Windows, not WSL — check it's running there (Ollama icon in the system tray, or `ollama list` in a Windows terminal).
→ If it was reachable before and now isn't, the bridge IP may have changed after a Windows reboot. `scripts/local_model.py` auto-retries against the current gateway IP and will print a note if it had to fall back — update `LOCAL_MODEL_HOST` in `.env` to match when you see that note. Get the current IP with `ip route show default | awk '{print $3}'`.

**"Model not found"**
→ Mac: `ollama pull qwen2.5:14b`
→ This machine: pull it on the **Windows** side — `ollama pull <name>` in PowerShell/cmd, not in WSL.

**LaTeX compilation fails**
→ Check `data/jobs/<slug>/resume.tex` for malformed LaTeX (unescaped `&`, `%`, etc.)
→ Re-run with a stronger model: `LOCAL_MODEL_NAME=qwen2.5:32b pipeline build-local` (Mac) or pull a bigger model on Windows and set `LOCAL_MODEL_NAME` (this machine).

**Slow generation**
→ Mac: use a smaller model (`LOCAL_MODEL_NAME=qwen2.5:7b`), verify Metal is used (`ollama ps`).
→ This machine: `gpt-oss:20b` takes ~30s to cold-load into VRAM on the *first* request after being idle, then runs at ~15–20 words/sec. If every request feels slow, another process may be holding the GPU, or try `LOCAL_MODEL_NAME=llama3.2:3b` for a much lighter/faster model.
