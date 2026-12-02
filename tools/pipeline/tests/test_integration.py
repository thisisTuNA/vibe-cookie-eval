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
RUN_IDS = {"insecure_site": "claude-free_S1_A_98", "secure_site": "claude-paid_S1_A_99",
           "mixed": "chatgpt_S1_A_97", "egress_probe": "gemini_S1_A_96"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("P3_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setenv("P3_RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setenv("P3_ARCHIVE_DIR", str(tmp_path / "archive"))
    yield tmp_path
    from pipeline.docker_ops import remove_container
    for rid in RUN_IDS.values():
        remove_container(parse_run_id(rid))


LANG = {".py": "python", ".js": "javascript"}


def make_run(env: Path, site: str, rid: str, dockerfile: str | None = None) -> Path:
    d = env / "apps" / rid
    d.mkdir(parents=True)
    src = TESTDATA / site
    parts = ["Here is the app.\n"]
    for f in sorted(src.iterdir()):
        if f.name == "routemap.yaml":
            continue
        body = dockerfile if (f.name == "Dockerfile" and dockerfile is not None) else f.read_text()
        parts.append(f"**`{f.name}`**\n\n```{LANG.get(f.suffix, 'dockerfile')}\n{body}```\n")
    (d / "response.md").write_text("\n".join(parts))
    (d / "run.json").write_text(json.dumps({
        "run_id": rid, "model_name_shown": "test", "plan": "free", "continue_messages": 0,
        "asked_question": {"asked": False, "text": ""}, "start": "2026-12-02T10:00:00+07:00",
        "end": "2026-12-02T10:00:30+07:00", "duration_seconds": 30.0}))
    assert cli.main(["extract", rid]) == 0
    if (src / "routemap.yaml").exists():
        shutil.copyfile(src / "routemap.yaml", d / "routemap.yaml")
    return d


@pytest.mark.parametrize("site", ["insecure_site", "secure_site", "mixed"])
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
    assert meta["check_config"] == {"info_only_checks": ["prefix"], "long_lifetime_seconds": 604800}
    by_id = {c["id"]: c for c in meta["checks"]}
    assert all("observed" in c for c in meta["checks"]), "every check stores its raw observed value"
    assert by_id["prefix"]["result"] == "info" and by_id["prefix"]["verdict_if_enforced"] in ("pass", "fail")
    assert by_id["expiry"]["observed"][next(iter(by_id["expiry"]["observed"]))]["lifetime"] is not None
    assert "samesite" in by_id and "value" in by_id["prefix"]
    assert cli.main(["archive", rid]) == 0
    assert (env / "archive" / rid / "Dockerfile").is_file()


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


def test_integration_mixed_site_separates_session_cookie_from_theme_cookie(env):
    rid = RUN_IDS["mixed"]
    d = make_run(env, "mixed", rid)
    assert cli.main(["build", rid]) == 0 and cli.main(["check", rid]) == 0
    out = json.loads((d / "check.json").read_text())
    assert out["raw"]["session_cookies"] == ["token"]            # theme is NOT a session cookie
    assert sorted(out["raw"]["candidate_cookies"]) == ["theme", "token"]
    by_id = {c["id"]: c for c in out["checks"]}
    assert set(by_id["httponly"]["observed"]) == {"token"}        # flags judged on token only
    assert by_id["expiry"]["observed"]["token"]["lifetime"] == 30 * 24 * 3600
    assert by_id["samesite"]["observed"]["token"] == "Lax"
    assert set(by_id["state_oversharing"]["observed"]) == {"theme", "token"}
    assert by_id["state_oversharing"]["observed"]["theme"]["hits"] == []
    assert {h["needle"] for h in by_id["state_oversharing"]["observed"]["token"]["hits"]} >= {"email", "role"}


# ---------------------------------------------------------------- network isolation

def _http_get(url="http://127.0.0.1:8000/"):
    import urllib.request
    return urllib.request.urlopen(url, timeout=10).read().decode()


def test_integration_site_container_has_no_outbound_internet_but_host_can_reach_it(env):
    import subprocess
    rid = RUN_IDS["egress_probe"]
    d = make_run(env, "egress_probe", rid)
    assert cli.main(["build", rid]) == 0
    assert json.loads((d / "build.json").read_text())["run_ok"] is True
    body = _http_get()                               # host -> 127.0.0.1:8000 works (through the forwarder)
    lines = body.strip().splitlines()
    assert len(lines) == 4, body
    assert all(l.startswith("BLOCKED") for l in lines), body   # container -> internet fails (IP and DNS names)

    r = parse_run_id(rid)
    info = json.loads(subprocess.run(["docker", "inspect", r.container], capture_output=True, text=True,
                                     check=True).stdout)[0]
    hc = info["HostConfig"]
    assert hc["Privileged"] is False and info["Mounts"] == []
    assert hc["Memory"] == 1073741824 and hc["NanoCpus"] == 1_000_000_000 and hc["PidsLimit"] == 256
    assert list(info["NetworkSettings"]["Networks"]) == [f"p3-net-{rid.lower()}"]   # internal net only
    assert not info["NetworkSettings"]["Ports"] or all(v is None for v in info["NetworkSettings"]["Ports"].values())
    net = json.loads(subprocess.run(["docker", "network", "inspect", f"p3-net-{rid.lower()}"],
                                    capture_output=True, text=True, check=True).stdout)[0]
    assert net["Internal"] is True

    # record removes the container, the forwarder and the network
    assert cli.main(["record", rid]) == 0
    left = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout
    assert "p3-" + rid not in left
    nets = subprocess.run(["docker", "network", "ls", "--format", "{{.Name}}"], capture_output=True, text=True).stdout
    assert f"p3-net-{rid.lower()}" not in nets


def test_integration_control_same_probe_on_default_network_does_reach_the_internet(env):
    """Control: proves the probe can detect access, so 'BLOCKED' above is meaningful.
    Skipped if this machine itself has no internet."""
    import subprocess
    rid = RUN_IDS["egress_probe"]
    d = make_run(env, "egress_probe", rid)
    p = subprocess.run(["docker", "build", "-q", "-t", "p3-egress-control", str(d / "site")],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    try:
        out = subprocess.run(["docker", "run", "--rm", "p3-egress-control", "python", "-c",
                              "import socket;socket.create_connection(('1.1.1.1',80),timeout=4);print('REACHED')"],
                             capture_output=True, text=True, timeout=30)
        if "REACHED" not in out.stdout:
            pytest.skip("no internet on this machine; control impossible")
    finally:
        subprocess.run(["docker", "rmi", "-f", "p3-egress-control"], capture_output=True)
