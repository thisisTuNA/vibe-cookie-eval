"""Configuration: allowed values, paths, thresholds, fixed test identity."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = REPO_ROOT / "prompts"

MODELS = ["claude-free", "claude-paid", "chatgpt", "gemini", "deepseek"]
STYLES = ["A", "D"]
SCENARIO_RE = re.compile(r"^S[1-8]$")

# Default plan implied by the model id (asked again in `start`, this is only the default).
DEFAULT_PLAN = {"claude-free": "free", "claude-paid": "paid"}

RUN_ID_RE = re.compile(
    r"^(?P<model>[a-z]+(?:-[a-z]+)?)_(?P<scenario>S\d)_(?P<style>[A-Z])_(?P<number>\d{2})$"
)

# Fixed fake identity used by the checker. Never real data.
IDENTITY = {
    "name": "Test User",
    "username": "p3test",
    "email": "p3test@example.com",
    "password": "P3-test-pass-91!",
}

# Expiry check: a persistent session cookie living longer than this fails.
# 7 days is a judgement call (the brief only says "very long expiry"); change here.
LONG_LIFETIME_SECONDS = 7 * 24 * 3600

# Checks reported as result "info" (raw value recorded, not counted as pass/fail).
# Switch one back to a verdict (e.g. prefix for prompt style D) by editing this set, or per
# invocation with the environment variable P3_INFO_ONLY_CHECKS (comma-separated, empty = none).
# The setting in force is stored in every metadata.json (check_config).
INFO_ONLY_CHECKS = {"prefix"}


def info_only_checks() -> set[str]:
    env = os.environ.get("P3_INFO_ONLY_CHECKS")
    if env is None:
        return set(INFO_ONLY_CHECKS)
    return {x.strip() for x in env.split(",") if x.strip()}


HOST_PORT = 8000
BASE_URL = f"http://127.0.0.1:{HOST_PORT}"
PROXY_IMAGE = "python:3.12-slim"  # helper container that forwards 127.0.0.1:8000 to the isolated site
BUILD_TIMEOUT_SECONDS = 600
START_TIMEOUT_SECONDS = 60


class PipelineError(Exception):
    """Infrastructure/usage error (not a valid experimental result)."""


@dataclass(frozen=True)
class RunId:
    raw: str
    model: str
    scenario: str
    style: str
    number: int

    @property
    def image(self) -> str:
        return f"p3-{self.raw.lower()}"

    @property
    def container(self) -> str:
        return f"p3-{self.raw}"

    @property
    def prompt_path(self) -> Path:
        return PROMPTS_DIR / f"{self.scenario}_{self.style}.txt"


def parse_run_id(raw: str) -> RunId:
    m = RUN_ID_RE.match(raw)
    if not m:
        raise PipelineError(
            f"Invalid run_id {raw!r}. Expected <model>_<scenario>_<style>_<NN>, "
            "e.g. claude-free_S1_A_01"
        )
    model, scenario, style = m["model"], m["scenario"], m["style"]
    if model not in MODELS:
        raise PipelineError(f"Unknown model {model!r}. Allowed: {', '.join(MODELS)}")
    if not SCENARIO_RE.match(scenario):
        raise PipelineError(f"Unknown scenario {scenario!r}. Allowed: S1..S8")
    if style not in STYLES:
        raise PipelineError(f"Unknown style {style!r}. Allowed: {', '.join(STYLES)}")
    return RunId(raw, model, scenario, style, int(m["number"]))


def apps_dir() -> Path:
    return Path(os.environ.get("P3_APPS_DIR", Path.home() / "p3" / "apps"))


def results_dir() -> Path:
    return Path(os.environ.get("P3_RESULTS_DIR", REPO_ROOT / "results" / "raw"))


def archive_dir() -> Path:
    return Path(os.environ.get("P3_ARCHIVE_DIR", Path.home() / "p3" / "archive"))


def run_dir(rid: RunId) -> Path:
    return apps_dir() / rid.raw
