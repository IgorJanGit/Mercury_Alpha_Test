#!/usr/bin/env python3
"""
build_application_local.py — Build resume + cover letter using a local LLM.

Replaces the Claude-based Job-Application-Builder agent for lower-cost runs.
Uses Ollama (local inference) instead of the Claude API.

Usage:
    python3 scripts/build_application_local.py <job_folder>
    python3 scripts/build_application_local.py data/jobs/acme_swe_a1b2c3d4/

    # Build ALL scouted jobs:
    python3 scripts/build_application_local.py --all

Environment variables:
    LOCAL_MODEL_NAME   Model to use (default: qwen2.5:14b)
    LOCAL_MODEL_HOST   Ollama host (default: http://localhost:11434)
"""

import os
import sys
import glob
import json
import subprocess
import textwrap
from datetime import date
from pathlib import Path

# Allow importing local_model from the same scripts/ directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_model import generate, ensure_model

REPO_ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
TEMPLATES_DIR = REPO_ROOT / "templates"
JOBS_DIR = REPO_ROOT / "data" / "jobs"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_yaml_raw(path: Path) -> str:
    """Return raw YAML text (we pass it as context to the LLM)."""
    try:
        return path.read_text()
    except FileNotFoundError:
        return ""


# Template files left behind by setup.md for future manual additions — never
# real candidate data. They must never reach the model's context: it can't be
# trusted not to select "Company Name" / "Default resume-ready bullet point..."
# placeholder content into a real resume just because it's included in the
# same directory as real entries. See knowledge/experience/example-role.yaml
# and knowledge/projects/example-project.yaml.
_TEMPLATE_FILE_STEMS = {"example-role", "example-project"}


def _read_all_knowledge() -> str:
    """Build a single context string containing all knowledge base files."""
    parts: list[str] = []

    profile_path = KNOWLEDGE_DIR / "profile.yaml"
    if profile_path.exists():
        parts.append(f"=== profile.yaml ===\n{profile_path.read_text()}")

    skills_path = KNOWLEDGE_DIR / "skills.yaml"
    if skills_path.exists():
        parts.append(f"=== skills.yaml ===\n{skills_path.read_text()}")

    for exp_file in sorted((KNOWLEDGE_DIR / "experience").glob("*.yaml")):
        if exp_file.stem in _TEMPLATE_FILE_STEMS:
            continue
        parts.append(f"=== experience/{exp_file.name} ===\n{exp_file.read_text()}")

    for proj_file in sorted((KNOWLEDGE_DIR / "projects").glob("*.yaml")):
        if proj_file.stem in _TEMPLATE_FILE_STEMS:
            continue
        parts.append(f"=== projects/{proj_file.name} ===\n{proj_file.read_text()}")

    return "\n\n".join(parts)


def _read_job(job_dir: Path) -> str:
    return (job_dir / "job.yaml").read_text()


def _read_template(name: str) -> str:
    return (TEMPLATES_DIR / name).read_text()


def _update_job_status(job_dir: Path, status: str, note: str) -> None:
    """Append a status_history entry and set the top-level status field."""
    import yaml  # lazy import
    job_yaml_path = job_dir / "job.yaml"
    data = yaml.safe_load(job_yaml_path.read_text()) or {}
    data["status"] = status
    history = data.get("status_history", [])
    history.append({
        "date": date.today().isoformat(),
        "status": status,
        "note": note,
    })
    data["status_history"] = history

    # Write back preserving most formatting (dump with block style)
    import yaml as _yaml
    job_yaml_path.write_text(_yaml.dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False))


def _compile_pdf(job_dir: Path, tex_file: str) -> bool:
    """Compile a .tex file with tectonic or pdflatex. Returns True on success."""
    # Prefer tectonic (self-contained, no TeX distro needed)
    for compiler in ["tectonic", "pdflatex"]:
        if subprocess.run(["which", compiler], capture_output=True).returncode == 0:
            result = subprocess.run(
                [compiler, tex_file],
                cwd=str(job_dir),
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                return True
            # pdflatex needs two passes for some templates
            if compiler == "pdflatex":
                result2 = subprocess.run(
                    [compiler, tex_file],
                    cwd=str(job_dir),
                    capture_output=True,
                    text=True,
                )
                if result2.returncode == 0:
                    return True
            print(f"[build] Compiler {compiler} failed:\n{result.stderr[-800:]}", file=sys.stderr)
            return False
    print("[build] No LaTeX compiler found. Install tectonic or pdflatex.", file=sys.stderr)
    return False


def _parse_json_response(raw: str, label: str) -> dict | None:
    """Parse a JSON object out of an LLM response, tolerating markdown fences
    and stray commentary around the object. Returns None (and prints an
    error) if no valid JSON object could be extracted."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Fallback: grab the outermost {...} span in case the model added
    # commentary before/after the JSON despite instructions.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    print(f"[build] ERROR: LLM returned invalid JSON for {label}:\n{text[:400]}", file=sys.stderr)
    return None


def _parse_delimited_sections(raw: str, keys: list[str], label: str) -> dict | None:
    """Parse a response of the form:
        ===KEY_ONE===
        content...
        ===KEY_TWO===
        content...
        ===END===
    into {key_one: content, key_two: content}. Plain-text delimiters avoid
    the JSON-string-escaping failure mode (models reliably mangle backslash
    escaping when asked to cram LaTeX into a JSON string value).
    """
    import re
    text = _strip_fences(raw)
    pattern = r"===\s*(" + "|".join(re.escape(k.upper()) for k in keys) + r"|END)\s*===\s*\n?"
    parts = re.split(pattern, text)
    # re.split with a capturing group yields: [pre, marker1, content1, marker2, content2, ...]
    result: dict[str, str] = {}
    i = 1
    while i < len(parts) - 1:
        marker = parts[i].strip().lower()
        content = parts[i + 1]
        if marker != "end":
            result[marker] = content.strip()
        i += 2
    missing = [k for k in keys if k not in result or not result[k]]
    if missing:
        print(f"[build] ERROR: LLM response for {label} missing section(s) {missing}:\n{text[:500]}", file=sys.stderr)
        return None
    return result


def _autoescape_latex_specials(text: str) -> str:
    """Backslash-escape LaTeX special characters (# & % $) that aren't
    already escaped. A safety net for model output — LLMs reliably escape
    these in most spots but occasionally miss one occurrence (e.g. "C#" in
    prose), and a single miss aborts the whole PDF compile. ~, ^, and _ are
    deliberately excluded: ~ and ^ need different (accent-command) escaping
    in LaTeX, and _ appears legitimately inside this template's own
    environment name (resume_list) — blanket-escaping it breaks
    \\begin{resume_list}. All three are rare in generated prose anyway.
    """
    import re
    return re.sub(r"(?<!\\)([#&%$])", r"\\\1", text)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
        if text.endswith("```"):
            text = text[:-3]
    return text.strip()


# ---------------------------------------------------------------------------
# LLM prompt builders
# ---------------------------------------------------------------------------

_SYSTEM_BUILD = textwrap.dedent("""\
    You are a professional resume and cover letter writer.
    You write concise, achievement-oriented content for software engineering roles.
    You only reference projects and experience that exist in the provided knowledge base.
    Never invent metrics, projects, or skills that are not documented.
    Respond with valid LaTeX only when asked to fill templates — no markdown fences, no commentary.
""")

_SELECTION_PROMPT = textwrap.dedent("""\
    Given the job posting and knowledge base below, select the best content to include in the resume.

    Return a JSON object with these keys:
    - "projects": list of 2-3 project file names (e.g. ["volttron-ai.yaml", "followbot.yaml"])
    - "bullet_variant": one of "technical", "impact", "leadership", or "default"
    - "experiences": list of 1-2 experience file names
    - "skills_categories": list of 4-5 skill category objects like
        {{"category": "Languages", "skills": ["Python", "Go", "TypeScript"]}}
    - "summary": a 1-2 sentence tailored summary for this role (plain text, not LaTeX)

    Rules:
    - Match project keywords and tech_stack to job requirements
    - Use "technical" variant for engineering-depth roles, "impact" for product/business roles
    - Always include the most recent or most relevant full-time experience
    - Skills should only be intermediate proficiency or above from skills.yaml

    ===JOB POSTING===
    {job}

    ===KNOWLEDGE BASE===
    {knowledge}

    Respond ONLY with the JSON object, no other text.
""")

_RESUME_FILL_PROMPT = textwrap.dedent("""\
    Generate the three content sections below for a LaTeX resume. The resume
    header, education, and overall document structure are already fixed —
    you are only writing the LaTeX snippets that get inserted into three
    slots. Do NOT reproduce the template, the preamble, or \\begin{{document}}
    / \\end{{document}} — only the snippet content for each section.

    LaTeX format for PROJECTS and EXPERIENCE (each entry follows this
    shape, 2-3 entries for projects, 1-2 for experience):
    \\headingBf{{Project Name -- Short Description}}{{Date Range}}
    \\headingIt{{Tech1, Tech2, Tech3}}{{}}
    \\begin{{resume_list}}
      \\item Strong action-verb bullet with quantified metric where possible
      \\item Second bullet demonstrating technical depth
    \\end{{resume_list}}

    LaTeX format for SKILLS (4-5 categories):
    \\heading{{Languages:}}{{Python, Go, TypeScript}}
    \\heading{{Frameworks:}}{{React, FastAPI, ...}}

    IMPORTANT:
    - Keep it concise — this must fit one page total.
    - Escape special LaTeX chars: & % $ # _ {{ }} ~ ^ — but write backslashes for LaTeX
      commands (\\headingBf, \\item, etc.) completely normally, single backslash, no extra escaping.
    - Every \\begin{{...}} must have a matching \\end{{...}}; every {{ must have a matching }}.
    - Output PLAIN TEXT, not JSON. Use exactly this format, with each marker on its own line
      and the raw LaTeX for that section immediately after it:

    ===PROJECTS===
    <latex for projects here>
    ===EXPERIENCE===
    <latex for experience here>
    ===SKILLS===
    <latex for skills here>
    ===END===

    No commentary, no markdown code fences — just the three markers and their raw LaTeX content.

    ===SELECTED CONTENT===
    {content}
""")

_COVER_LETTER_PROMPT = textwrap.dedent("""\
    Generate the four content fields below for a LaTeX cover letter. The
    letter header, date, greeting, and signature are already fixed — you are
    only writing the content for four slots. Do NOT reproduce the template,
    the preamble, or \\begin{{document}} / \\end{{document}} — only the field
    values.

    Fields:
      COMPANY_NAME       — company name from the job
      OPENING_PARAGRAPH  — 2-3 sentences expressing interest, mentioning what draws you to the company
      BODY_PARAGRAPHS    — 2-3 paragraphs connecting candidate experience to job requirements.
                            Reference specific projects by name with concrete details.
                            Use \\\\[6pt] between paragraphs (as a LaTeX line break, single backslash-backslash).
      CLOSING_PARAGRAPH  — 2-3 sentences of enthusiasm + call to action

    Rules:
    - First person, confident engineer voice, not generic
    - No cliches ("passionate team player", "great fit")
    - Reference specific projects and real metrics only
    - Total: ~3-4 short paragraphs, fits one page
    - Escape special LaTeX chars: & % $ # _ {{ }} ~ ^ — but write LaTeX command backslashes normally.
    - Output PLAIN TEXT, not JSON. Use exactly this format, with each marker on its own line
      and the raw content for that field immediately after it:

    ===COMPANY_NAME===
    <company name here>
    ===OPENING_PARAGRAPH===
    <latex here>
    ===BODY_PARAGRAPHS===
    <latex here>
    ===CLOSING_PARAGRAPH===
    <latex here>
    ===END===

    No commentary, no markdown code fences — just the four markers and their raw content.

    ===JOB===
    {job}

    ===SELECTED PROJECTS===
    {projects}

    ===PROFILE===
    {profile}
""")


# ---------------------------------------------------------------------------
# Core build logic
# ---------------------------------------------------------------------------

def _load_selected_files(selection: dict, knowledge: str) -> dict:
    """Return the raw YAML text for each selected file."""
    result: dict[str, str] = {}

    for proj_name in selection.get("projects", []):
        if Path(proj_name).stem in _TEMPLATE_FILE_STEMS:
            continue  # defense in depth — should never be selectable, see _read_all_knowledge
        path = KNOWLEDGE_DIR / "projects" / proj_name
        if path.exists():
            result[f"project:{proj_name}"] = path.read_text()

    for exp_name in selection.get("experiences", []):
        if Path(exp_name).stem in _TEMPLATE_FILE_STEMS:
            continue  # defense in depth — should never be selectable, see _read_all_knowledge
        path = KNOWLEDGE_DIR / "experience" / exp_name
        if path.exists():
            result[f"experience:{exp_name}"] = path.read_text()

    return result


def build_job(job_dir: Path) -> bool:
    """
    Build resume + cover letter for a single job directory.
    Returns True on full success (both PDFs compiled).
    """
    job_dir = Path(job_dir).resolve()
    job_yaml_path = job_dir / "job.yaml"

    if not job_yaml_path.exists():
        print(f"[build] No job.yaml found in {job_dir}", file=sys.stderr)
        return False

    job_text = _read_job(job_dir)
    print(f"[build] Loading knowledge base…")
    knowledge_text = _read_all_knowledge()

    resume_template = _read_template("resume.tex")
    cover_template = _read_template("cover_letter.tex")
    profile_text = (KNOWLEDGE_DIR / "profile.yaml").read_text()

    # --- Phase 1: Content selection ----------------------------------------
    print(f"[build] Selecting content (this may take a minute)…")
    selection_prompt = _SELECTION_PROMPT.format(job=job_text, knowledge=knowledge_text)
    raw_selection = generate(
        user=selection_prompt,
        system=_SYSTEM_BUILD,
        temperature=0.2,
        stream_to_stderr=True,
    )

    selection = _parse_json_response(raw_selection, "content selection")
    if selection is None:
        return False

    selected_files = _load_selected_files(selection, knowledge_text)
    content_summary = "\n\n".join(
        f"--- {k} ---\n{v}" for k, v in selected_files.items()
    )
    content_summary += f"\n\n--- skills (selected) ---\n{json.dumps(selection.get('skills_categories', []), indent=2)}"
    content_summary += f"\n\n--- summary ---\n{selection.get('summary', '')}"

    # --- Phase 2: Resume fill (generate snippets, substitute into template) -
    print(f"[build] Generating resume content…")
    raw_resume = generate(
        user=_RESUME_FILL_PROMPT.format(content=content_summary),
        system=_SYSTEM_BUILD,
        temperature=0.1,
        stream_to_stderr=True,
    )
    resume_fields = _parse_delimited_sections(
        raw_resume, ["projects", "experience", "skills"], "resume content"
    )
    if resume_fields is None:
        return False

    resume_latex = resume_template
    for key, placeholder in (
        ("projects", "<<PROJECTS>>"),
        ("experience", "<<EXPERIENCE>>"),
        ("skills", "<<SKILLS>>"),
    ):
        resume_latex = resume_latex.replace(placeholder, _autoescape_latex_specials(resume_fields[key]))

    resume_tex_path = job_dir / "resume.tex"
    resume_tex_path.write_text(resume_latex)
    print(f"[build] Wrote {resume_tex_path}")

    # --- Phase 3: Cover letter fill (generate fields, substitute) -----------
    print(f"[build] Generating cover letter content…")
    raw_cover = generate(
        user=_COVER_LETTER_PROMPT.format(
            job=job_text,
            projects=content_summary,
            profile=profile_text,
        ),
        system=_SYSTEM_BUILD,
        temperature=0.3,
        stream_to_stderr=True,
    )
    cover_fields = _parse_delimited_sections(
        raw_cover,
        ["company_name", "opening_paragraph", "body_paragraphs", "closing_paragraph"],
        "cover letter content",
    )
    if cover_fields is None:
        return False

    cover_latex = cover_template
    for key, placeholder in (
        ("company_name", "<<COMPANY_NAME>>"),
        ("opening_paragraph", "<<OPENING_PARAGRAPH>>"),
        ("body_paragraphs", "<<BODY_PARAGRAPHS>>"),
        ("closing_paragraph", "<<CLOSING_PARAGRAPH>>"),
    ):
        cover_latex = cover_latex.replace(placeholder, _autoescape_latex_specials(cover_fields[key]))

    cover_tex_path = job_dir / "cover_letter.tex"
    cover_tex_path.write_text(cover_latex)
    print(f"[build] Wrote {cover_tex_path}")

    # --- Phase 4: Compile PDFs ----------------------------------------------
    print(f"[build] Compiling resume.pdf…")
    resume_ok = _compile_pdf(job_dir, "resume.tex")

    print(f"[build] Compiling cover_letter.pdf…")
    cover_ok = _compile_pdf(job_dir, "cover_letter.tex")

    if resume_ok and cover_ok:
        _update_job_status(job_dir, "built", "Resume and cover letter generated by local model")
        print(f"[build] SUCCESS: Built {job_dir.name}")
        return True
    else:
        failures = []
        if not resume_ok:
            failures.append("resume.pdf")
        if not cover_ok:
            failures.append("cover_letter.pdf")
        print(f"[build] PARTIAL FAILURE: Could not compile {', '.join(failures)}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _jobs_with_status(status: str) -> list[Path]:
    import yaml
    results = []
    for job_yaml in sorted(JOBS_DIR.glob("*/job.yaml")):
        try:
            data = yaml.safe_load(job_yaml.read_text()) or {}
            history = data.get("status_history", [])
            current = history[-1].get("status") if history else data.get("status")
            if current == status:
                results.append(job_yaml.parent)
        except Exception:
            pass
    return results


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Build job applications using a local LLM.")
    parser.add_argument(
        "job_folder",
        nargs="?",
        help="Path to job directory (e.g. data/jobs/acme_swe_a1b2c3d4/)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Build all jobs with status 'scouted'",
    )
    parser.add_argument(
        "--model",
        help="Ollama model to use (overrides LOCAL_MODEL_NAME env var)",
    )
    args = parser.parse_args()

    if args.model:
        os.environ["LOCAL_MODEL_NAME"] = args.model

    # Ensure model is pulled
    ensure_model(verbose=True)

    if args.all:
        scouted = _jobs_with_status("scouted")
        if not scouted:
            print("[build] No jobs with status 'scouted' found.")
            return 0
        print(f"[build] Building {len(scouted)} scouted job(s)…")
        results = [(d, build_job(d)) for d in scouted]
        ok = sum(1 for _, r in results if r)
        fail = len(results) - ok
        print(f"\n[build] Done: {ok} succeeded, {fail} failed.")
        return 0 if fail == 0 else 1

    if not args.job_folder:
        parser.print_help()
        return 1

    job_dir = Path(args.job_folder)
    if not job_dir.is_absolute():
        job_dir = Path.cwd() / job_dir

    success = build_job(job_dir)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
