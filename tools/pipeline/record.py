"""metadata.json assembly, token estimates, pipeline version, archive."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from .config import REPO_ROOT, PipelineError, RunId, archive_dir, results_dir, run_dir


def load_json(path: Path, required: bool = True):
    if not path.is_file():
        if required:
            raise PipelineError(f"{path} not found; run the earlier command first")
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def pipeline_version(repo: Path = REPO_ROOT) -> tuple[str, bool]:
    """(HEAD commit hash, dirty). Dirty = any tracked change OR untracked, non-ignored file
    under tools/ (git status --porcelain lists both)."""
    try:
        h = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                           text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", "tools"],
                                    capture_output=True, text=True).stdout.strip())
        return h, dirty
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown", False


def estimate_tokens(prompt: str, response: str) -> dict:
    note = "estimate, same tokenizer for all models"
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")
        return {"method": "tiktoken cl100k_base", "prompt": len(enc.encode(prompt)),
                "response": len(enc.encode(response)), "note": note}
    except Exception as e:  # e.g. offline: the BPE file is downloaded on first use
        return {"method": "tiktoken cl100k_base", "prompt": None, "response": None,
                "note": f"{note}; FAILED: {e}"}


def build_metadata(rid: RunId) -> dict:
    d = run_dir(rid)
    run = load_json(d / "run.json")
    extraction = load_json(d / "extraction.json")
    build = load_json(d / "build.json")
    check = load_json(d / "check.json", required=False)
    prompt_bytes = rid.prompt_path.read_bytes()
    prompt = prompt_bytes.decode("utf-8")
    response = (d / "response.md").read_text(encoding="utf-8")
    ver, dirty = pipeline_version()
    if check:
        check_status, checks, mech = check["status"], check["checks"], check["session_mechanism"]
        check_config = check.get("check_config")
    elif not build.get("run_ok"):
        check_config = None
        check_status, checks, mech = "not_run_site_does_not_run", [], None
    else:
        check_status, checks, mech, check_config = "not_run", [], None, None
    return {
        "run_id": rid.raw, "model": rid.model, "plan": run["plan"],
        "model_name_shown": run["model_name_shown"], "date": run["start"][:10],
        "scenario": rid.scenario, "style": rid.style, "run_number": rid.number,
        "prompt_file": f"prompts/{rid.prompt_path.name}",
        "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        "start": run["start"], "end": run["end"], "duration_seconds": run["duration_seconds"],
        "messages_sent": 1 + run["continue_messages"],
        "asked_question": run["asked_question"],
        "token_estimate": estimate_tokens(prompt, response),
        "extraction": {"files": extraction["files"], "unplaced_blocks": extraction["unplaced_blocks"],
                       "warnings": extraction["warnings"]},
        "build": {k: build.get(k) for k in ("build_ok", "build_seconds", "failure", "build_output_tail")},
        "run": {k: build.get(k) for k in ("run_ok", "run_output_tail")},
        "check_status": check_status,
        "session_mechanism": mech,
        "checks": checks,
        "check_config": check_config,
        "network": build.get("network"),
        "pipeline_version": ver, "pipeline_dirty": dirty,
    }


def write_record(rid: RunId) -> Path:
    from .docker_ops import remove_container
    d = run_dir(rid)
    meta = build_metadata(rid)
    out = results_dir() / rid.raw
    out.mkdir(parents=True, exist_ok=True)
    (out / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.copyfile(rid.prompt_path, out / "prompt.txt")
    shutil.copyfile(d / "response.md", out / "response.md")
    if (d / "check.json").is_file():  # raw Set-Cookie headers etc. (git-ignored by .gitignore)
        shutil.copyfile(d / "check.json", out / "check_raw.json")
    remove_container(rid)
    return out


def archive_site(rid: RunId) -> Path:
    src = run_dir(rid) / "site"
    if not src.is_dir():
        raise PipelineError(f"{src} not found; run `extract` first")
    dest = archive_dir() / rid.raw
    if dest.exists():
        raise PipelineError(f"{dest} already exists; not overwriting")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
    return dest
