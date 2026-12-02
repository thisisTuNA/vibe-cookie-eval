import json
import subprocess

import pytest

from pipeline import record, routemap
from pipeline.config import PipelineError, parse_run_id


# ---- `check` with a missing or unfilled route map (the check command loads it first)

def test_routemap_missing_is_an_error(tmp_path):
    with pytest.raises(PipelineError, match="not found"):
        routemap.load(tmp_path / "routemap.yaml")


def test_routemap_unfilled_template_lists_missing_fields(tmp_path):
    p = tmp_path / "routemap.yaml"
    routemap.write_template(p, "claude-free_S1_A_01")
    with pytest.raises(PipelineError, match="incomplete") as e:
        routemap.load(p)
    assert "signup.url" in str(e.value) and "logout" in str(e.value)


def test_check_command_fails_cleanly_before_touching_docker(tmp_path, monkeypatch, capsys):
    from pipeline import cli
    monkeypatch.setenv("P3_APPS_DIR", str(tmp_path))
    (tmp_path / "claude-free_S1_A_01").mkdir()
    assert cli.main(["check", "claude-free_S1_A_01"]) == 1
    assert "not found" in capsys.readouterr().err
    routemap.write_template(tmp_path / "claude-free_S1_A_01" / "routemap.yaml", "x")
    assert cli.main(["check", "claude-free_S1_A_01"]) == 1
    assert "incomplete" in capsys.readouterr().err


def test_routemap_bad_yaml_and_bad_method(tmp_path):
    p = tmp_path / "r.yaml"
    p.write_text("signup: [unclosed")
    with pytest.raises(PipelineError, match="not valid YAML"):
        routemap.load(p)
    good = {"signup": {"url": "/s", "fields": {"email": "e", "password": "p"}},
            "login": {"url": "/l", "fields": {"email": "e", "password": "p"}},
            "profile_url": "/p", "logout": {"url": "/o", "method": "PUT"}}
    with pytest.raises(PipelineError, match="GET or POST"):
        routemap.validate(good)
    good["logout"]["method"] = "post"
    routemap.validate(good)


# ---- archive

def _make_site(tmp_path, monkeypatch):
    monkeypatch.setenv("P3_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setenv("P3_ARCHIVE_DIR", str(tmp_path / "archive"))
    rid = parse_run_id("claude-free_S1_A_01")
    site = tmp_path / "apps" / rid.raw / "site"
    (site / "sub").mkdir(parents=True)
    (site / "app.py").write_text("x")
    (site / "sub" / "a.txt").write_text("y")
    return rid


def test_archive_copies_and_refuses_to_overwrite(tmp_path, monkeypatch):
    rid = _make_site(tmp_path, monkeypatch)
    dest = record.archive_site(rid)
    assert (dest / "app.py").read_text() == "x" and (dest / "sub" / "a.txt").read_text() == "y"
    (dest / "app.py").write_text("changed")
    with pytest.raises(PipelineError, match="already exists"):
        record.archive_site(rid)
    assert (dest / "app.py").read_text() == "changed"  # untouched


def test_archive_prints_git_commands_and_does_not_commit(tmp_path, monkeypatch, capsys):
    from pipeline import cli
    rid = _make_site(tmp_path, monkeypatch)
    arch = tmp_path / "archive"
    arch.mkdir()
    subprocess.run(["git", "init", "-q", str(arch)], check=True)
    assert cli.main(["archive", rid.raw]) == 0
    out = capsys.readouterr().out
    assert "git add claude-free_S1_A_01" in out and "git commit" in out
    log = subprocess.run(["git", "-C", str(arch), "log", "--oneline"], capture_output=True, text=True)
    assert log.stdout.strip() == ""  # nothing committed (no commits at all)


# ---- pipeline_dirty

def _git(repo, *a):
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                   check=True, capture_output=True)


def test_pipeline_dirty_semantics(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "a.py").write_text("1")
    (tmp_path / "other.txt").write_text("1")
    (tmp_path / ".gitignore").write_text("ignored.txt\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "x")
    h, dirty = record.pipeline_version(tmp_path)
    assert len(h) == 40 and dirty is False
    (tmp_path / "other.txt").write_text("2")             # outside tools/: not counted
    assert record.pipeline_version(tmp_path)[1] is False
    (tmp_path / "tools" / "ignored.txt").write_text("i")  # ignored file: not counted
    assert record.pipeline_version(tmp_path)[1] is False
    (tmp_path / "tools" / "new.py").write_text("n")      # UNTRACKED file under tools/: counted
    assert record.pipeline_version(tmp_path)[1] is True
    (tmp_path / "tools" / "new.py").unlink()
    (tmp_path / "tools" / "a.py").write_text("2")        # modified tracked file: counted
    assert record.pipeline_version(tmp_path)[1] is True
