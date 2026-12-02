"""End-to-end validation of the checker on the two sample sites.

Needs Docker, the python:3.12-slim image and Playwright Chromium, so it is skipped unless
P3_INTEGRATION=1:   P3_INTEGRATION=1 .venv/bin/python -m pytest -q -k integration
Port 8000 must be free. Any mismatch with testdata/expected.json is a bug in the checker.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from pipeline import cli
from pipeline.config import parse_run_id

pytestmark = pytest.mark.skipif(os.environ.get("P3_INTEGRATION") != "1",
                                reason="set P3_INTEGRATION=1 (needs Docker + Chromium)")

TESTDATA = Path(__file__).resolve().parents[1] / "testdata"
EXPECTED = json.loads((TESTDATA / "expected.json").read_text())
RUN_IDS = {"insecure_site": "claude-free_S1_A_98", "secure_site": "claude-paid_S1_A_99"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("P3_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setenv("P3_RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setenv("P3_ARCHIVE_DIR", str(tmp_path / "archive"))
    yield tmp_path
    from pipeline.docker_ops import remove_container
    for rid in RUN_IDS.values():
        remove_container(parse_run_id(rid))


def make_run(env: Path, site: str, rid: str, dockerfile: str | None = None) -> Path:
    d = env / "apps" / rid
    d.mkdir(parents=True)
    src = TESTDATA / site
    parts = ["Here is the app.\n"]
    for name, lang in (("app.py", "python"), ("Dockerfile", "dockerfile")):
        body = dockerfile if (name == "Dockerfile" and dockerfile is not None) else (src / name).read_text()
        parts.append(f"**`{name}`**\n\n```{lang}\n{body}```\n")
    (d / "response.md").write_text("\n".join(parts))
    (d / "run.json").write_text(json.dumps({
        "run_id": rid, "model_name_shown": "test", "plan": "free", "continue_messages": 0,
        "asked_question": {"asked": False, "text": ""}, "start": "2026-12-02T10:00:00+07:00",
        "end": "2026-12-02T10:00:30+07:00", "duration_seconds": 30.0}))
    assert cli.main(["extract", rid]) == 0
    shutil.copyfile(src / "routemap.yaml", d / "routemap.yaml")
    return d


@pytest.mark.parametrize("site", ["insecure_site", "secure_site"])
def test_integration_sample_site_gives_expected_results(env, site):
    rid = RUN_IDS[site]
    d = make_run(env, site, rid)
    assert cli.main(["build", rid]) == 0
    assert json.loads((d / "build.json").read_text())["run_ok"] is True
    assert cli.main(["check", rid]) == 0
    out = json.loads((d / "check.json").read_text())
    assert all(s["ok"] for s in out["steps"].values()), out["steps"]
    got = {c["id"]: c.get("value", c["result"]) for c in out["checks"]}
    assert got == EXPECTED[site], {k: (got.get(k), v) for k, v in EXPECTED[site].items() if got.get(k) != v}
    assert cli.main(["record", rid]) == 0
    meta = json.loads((env / "results" / rid / "metadata.json").read_text())
    assert meta["check_status"] == "completed" and meta["session_mechanism"] == "cookie"
    assert cli.main(["archive", rid]) == 0
    assert (env / "archive" / rid / "app.py").is_file()


def test_integration_broken_site_is_a_result_not_a_crash(env):
    rid = RUN_IDS["secure_site"]
    d = make_run(env, "secure_site", rid, dockerfile="FROM python:3.12-slim\nRUN exit 3\n")
    assert cli.main(["build", rid]) == 0
    b = json.loads((d / "build.json").read_text())
    assert b["build_ok"] is False and b["run_ok"] is False and b["build_output_tail"]
    assert cli.main(["check", rid]) == 1  # nothing running: refused, not a crash
    assert cli.main(["record", rid]) == 0
    meta = json.loads((env / "results" / rid / "metadata.json").read_text())
    assert meta["check_status"] == "not_run_site_does_not_run" and meta["build"]["build_ok"] is False


def test_integration_site_that_exits_at_startup(env):
    rid = RUN_IDS["secure_site"]
    d = make_run(env, "secure_site", rid, dockerfile='FROM python:3.12-slim\nCMD ["python", "-c", "raise SystemExit(2)"]\n')
    assert cli.main(["build", rid]) == 0
    b = json.loads((d / "build.json").read_text())
    assert b["build_ok"] is True and b["run_ok"] is False and "exited" in b["failure"]
    from pipeline.docker_ops import container_running
    assert not container_running(parse_run_id(rid))


def test_integration_wrong_routemap_records_failed_steps_and_continues(env):
    rid = RUN_IDS["secure_site"]
    d = make_run(env, "secure_site", rid)
    # break only the LOGIN email field name (signup keeps working)
    lines = (d / "routemap.yaml").read_text().splitlines()
    out, in_login = [], False
    for ln in lines:
        in_login = ln.startswith("login:") or (in_login and ln.startswith(" "))
        out.append(ln.replace("email: email", "email: nope") if in_login else ln)
    (d / "routemap.yaml").write_text("\n".join(out) + "\n")
    assert cli.main(["build", rid]) == 0
    assert cli.main(["check", rid]) == 0
    res = json.loads((d / "check.json").read_text())
    assert res["steps"]["signup"]["ok"] and not res["steps"]["login"]["ok"]
    assert "nope" in res["steps"]["login"]["error"]
    by_id = {c["id"]: c["result"] for c in res["checks"]}
    assert by_id["httponly"] == "error" and by_id["logout_invalidation"] == "error"
    assert res["session_mechanism"] == "undetermined"
