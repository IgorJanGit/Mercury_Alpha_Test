# Local Model Setup

Run the build and proposal phases entirely locally using **Ollama** — no Claude API cost for these steps. Browser automation (scout, submit) still uses Claude Code.

## This machine (Mac host + Linux VM)

This project moved from a Windows+WSL2 machine to a Mac (running this Linux
environment inside a VM under Apple Virtualization). Ollama runs on the
**Mac host**, not inside this VM — there's no `ollama` binary here, and none
is needed. The VM reaches it over the VM's own NAT gateway IP, the same
general shape as the old WSL2↔Windows bridge but with Apple Virtualization
in place of WSL2.

Current `.env`:

```bash
LOCAL_MODEL_HOST=http://192.168.64.1:11434
LOCAL_MODEL_NAME=qwen2.5:14b
```

Models pulled on the Mac host (checked 2026-09-11):

| Model | Use |
|---|---|
| `qwen2.5:14b` | Default — build + propose. Good resume/cover-letter quality, runs well on Apple Silicon via Metal. |
| `llama3.2:3b` | Faster fallback; also used by job_tracker_app.py's manual-assist chat feature |
| `llama2:latest` (7B) | Pulled but not currently wired into anything in this pipeline |

Confirmed working end-to-end: `local_model.generate()` reaches the Mac host, and `python3 scripts/build_application_local.py --all` runs cleanly.

**Known gotcha**: the VM's gateway IP (`192.168.64.1` above) can change — either through ordinary DHCP lease renewal, or because the VM's network mode itself can flip between NAT (`192.168.64.x`, gateway `192.168.64.1`) and bridged (a real LAN IP like `192.168.1.x`) across a Mac reboot or VM reconfiguration; both have happened during this project's life. `scripts/local_model.py` auto-falls-back to whatever the VM's current default-gateway IP is if the configured `LOCAL_MODEL_HOST` stops responding — this used to be WSL-only (gated on `/proc/version` containing "microsoft") but was generalized to work under any hypervisor's NAT, since the exact same problem happens here. It prints a note to stderr telling you to update `.env` when the fallback kicks in. To silence the note permanently, re-sync `.env`:

```bash
ip route show default | awk '{print $3}'
# then update LOCAL_MODEL_HOST=http://<that-ip>:11434 in .env
```

Also worth checking directly on the Mac if Ollama seems unreachable even after fixing the IP — the brew service binds to `localhost` only by default, which the VM can never reach regardless of IP:

```bash
lsof -iTCP:11434 -sTCP:LISTEN   # should show *:11434, not localhost:11434
launchctl setenv OLLAMA_HOST 0.0.0.0
brew services restart ollama
```

`launchctl setenv` doesn't persist across a Mac reboot, so this may need re-running after one.

To pull a different/better model on the Mac host, run this **in a Terminal on the Mac itself**, not in this VM:

```bash
ollama pull qwen2.5:14b
```

Everything below (LaTeX, usage, env vars) applies the same regardless of OS — skip the install section (next) unless you're setting Ollama up fresh.

---

## Installing Ollama on macOS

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
python3 scripts/build_application_local.py data/jobs/acme_swe_a1b2c3d4/

# Build all scouted jobs via script
python3 scripts/build_application_local.py --all
```

### Write Upwork proposals locally

```bash
# Write proposals for all scouted contracts (no API cost)
pipeline upwork propose-local

# Or with explicit env var
LOCAL_MODEL=1 pipeline upwork propose

# Single contract
python3 scripts/upwork_propose_local.py data/contracts/acme_react_a1b2c3d4/

# All scouted contracts
python3 scripts/upwork_propose_local.py --all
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
