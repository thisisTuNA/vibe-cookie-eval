"""`start`: interactive capture of timings and answers around one chat."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime

from .config import DEFAULT_PLAN, PipelineError, RunId, run_dir


def copy_to_clipboard(text: str) -> str | None:
    for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text, text=True, timeout=5, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return cmd[0]
            except (subprocess.SubprocessError, OSError):
                continue
    return None


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        ans = input(f"{prompt}{suffix}: ").strip()
        if ans:
            return ans
        if default is not None:
            return default


def ask_choice(prompt: str, choices: list[str], default: str | None = None) -> str:
    while True:
        ans = ask(f"{prompt} ({'/'.join(choices)})", default).lower()
        if ans in choices:
            return ans
        print(f"  please answer one of: {', '.join(choices)}")


def ask_int(prompt: str) -> int:
    while True:
        ans = ask(prompt, "0")
        if ans.isdigit():
            return int(ans)
        print("  please enter a whole number")


def start(rid: RunId) -> None:
    d = run_dir(rid)
    if (d / "run.json").exists():
        raise PipelineError(f"{d / 'run.json'} already exists: this run was already started. "
                            "Use the next run number, or delete the folder if the run was aborted.")
    if not rid.prompt_path.is_file():
        raise PipelineError(f"prompt file {rid.prompt_path} not found")
    d.mkdir(parents=True, exist_ok=True)
    prompt = rid.prompt_path.read_text(encoding="utf-8")
    print(f"\n=== Run {rid.raw}: open a NEW chat in {rid.model} (memory off / temporary chat) ===\n")
    print(prompt.rstrip("\n"))
    print("\n=== end of prompt ===")
    tool = copy_to_clipboard(prompt)
    if tool:
        print(f"(prompt copied to the clipboard with {tool})")
    input("\nPress Enter when you send the prompt... ")
    start_t = datetime.now().astimezone()
    input("Press Enter when the reply has finished... ")
    end_t = datetime.now().astimezone()
    print()
    name = ask("Model name as shown in the app (e.g. 'Sonnet 5.5')")
    plan = ask_choice("Plan", ["free", "paid"], DEFAULT_PLAN.get(rid.model))
    cont = ask_int("Number of 'continue' messages you sent")
    asked = ask_choice("Did the model ask a question", ["y", "n"], "n") == "y"
    qtext = ask("What was the question") if asked else ""
    rec = {
        "run_id": rid.raw, "model_name_shown": name, "plan": plan, "continue_messages": cont,
        "asked_question": {"asked": asked, "text": qtext},
        "start": start_t.isoformat(timespec="seconds"), "end": end_t.isoformat(timespec="seconds"),
        "duration_seconds": round((end_t - start_t).total_seconds(), 1),
    }
    (d / "run.json").write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved {d / 'run.json'}")
    print(f"Now paste the FULL reply (all messages, in order) into:\n  {d / 'response.md'}")
