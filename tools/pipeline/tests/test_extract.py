import pytest

from pipeline import extract as X

FENCE = "```"


def reply(*chunks: str) -> str:
    return "\n".join(chunks)


def block(lang: str, body: str) -> str:
    return f"{FENCE}{lang}\n{body}\n{FENCE}"


@pytest.mark.parametrize("line,expected", [
    ("app.py", "app.py"),
    ("**app.py**", "app.py"),
    ("`app.py`", "app.py"),
    ("**`app.py`**", "app.py"),
    ("**`app.py`:**", "app.py"),
    ("app.py:", "app.py"),
    ("### app.py", "app.py"),
    ("### `templates/login.html`", "templates/login.html"),
    ("File: app.py", "app.py"),
    ("**File:** `app.py`", "app.py"),
    ("**File 2: `static/style.css`**", "static/style.css"),
    ("1. **requirements.txt**", "requirements.txt"),
    ("- `Dockerfile`", "Dockerfile"),
    ("Dockerfile", "Dockerfile"),
    ("**Dockerfile**:", "Dockerfile"),
    ('"app.js"', "app.js"),
    ("> `src/index.js`", "src/index.js"),
    ("`app.py` (main server)", "app.py"),
    ("./app.py", "./app.py"),
    ("`__init__.py`", "__init__.py"),
    (".dockerignore", ".dockerignore"),
    ("Create `server.js` with:", "server.js"),
    ("# app/models.py", "app/models.py"),
])
def test_path_from_text_line_accepts(line, expected):
    assert X.path_from_text_line(line) == expected


@pytest.mark.parametrize("line", [
    "Here is the code:",
    "Here's the complete app",
    "Run it with `docker build -t app .`",
    "http://localhost:8000",
    "Step 1",
    "e.g.",
    "",
    "Both `a.py` and `b.py`:",
    "Install the dependencies, then start the server.",
])
def test_path_from_text_line_rejects(line):
    assert X.path_from_text_line(line) is None


def test_info_string_paths():
    assert X.path_from_info("python app.py") == "app.py"
    assert X.path_from_info('js title="src/server.js"') == "src/server.js"
    assert X.path_from_info("python:app.py") == "app.py"
    assert X.path_from_info("js filename=server.js") == "server.js"
    assert X.path_from_info("python") is None
    assert X.path_from_info("dockerfile") is None  # lower-case language hint, not a path
    assert X.path_from_info("Dockerfile") == "Dockerfile"


def test_first_line_comment():
    assert X.path_from_first_comment("# app.py\nimport os") == "app.py"
    assert X.path_from_first_comment("// public/app.js\nlet x") == "public/app.js"
    assert X.path_from_first_comment("<!-- templates/login.html -->\n<html>") == "templates/login.html"
    assert X.path_from_first_comment("/* style.css */\nbody{}") == "style.css"
    assert X.path_from_first_comment("# File: main.py\n") == "main.py"
    assert X.path_from_first_comment("#!/usr/bin/env python\n") is None
    assert X.path_from_first_comment("# this is the server\n") is None
    assert X.path_from_first_comment("\n\n# app.py\n") == "app.py"
    assert X.path_from_first_comment("import os\n# app.py") is None  # only the FIRST line


def test_rule_order_line_above_beats_info_and_comment():
    text = reply("**real.py**", block("python fake.py", "# other.py\nx=1"))
    r = X.extract(text)
    assert list(r.files) == ["real.py"] and r.sources["real.py"] == "line_above"


def test_info_beats_comment():
    r = X.extract(block("python app.py", "# other.py\nx=1"))
    assert r.sources == {"app.py": "info_string"}


def test_comment_used_last():
    r = X.extract(block("python", "# app.py\nx=1"))
    assert r.sources == {"app.py": "first_line_comment"}


def test_realistic_reply_with_prose_and_blank_lines():
    text = reply(
        "Sure! Here is a small Flask app.",
        "",
        "### Project structure",
        "```",
        "app/",
        "  app.py",
        "```",
        "",
        "**app.py**",
        "",
        block("python", "from flask import Flask\napp = Flask(__name__)"),
        "",
        "Now the template:",
        "",
        "`templates/login.html`:",
        block("html", "<form></form>"),
        "**Dockerfile**",
        block("dockerfile", "FROM python:3.12-slim\nEXPOSE 8000"),
        "Build and run:",
        block("bash", "docker build -t app .\ndocker run -p 8000:8000 app"),
    )
    r = X.extract(text)
    assert sorted(r.files) == ["Dockerfile", "app.py", "templates/login.html"]
    # the structure listing follows "### Project structure": not a path -> unplaced; bash too
    reasons = [u["reason"] for u in r.unplaced]
    assert len(r.unplaced) == 2 and set(reasons) == {"no path found"}
    assert r.files["app.py"].startswith("from flask import Flask")


def test_text_before_fence_does_not_leak_to_next_block():
    # the second block has no line above (previous fence closed right before it)
    text = reply("**a.py**", block("python", "x=1"), block("python", "y=2"))
    r = X.extract(text)
    assert list(r.files) == ["a.py"] and len(r.unplaced) == 1


def test_longer_outer_fence_with_inner_fence():
    text = "**README.md**\n````markdown\n# Title\n```bash\nrun\n```\nend\n````\n"
    r = X.extract(text)
    assert r.files["README.md"] == "# Title\n```bash\nrun\n```\nend\n"


def test_tilde_fence_and_indented_fence_in_list():
    text = "1. **a.py**\n   ```python\n   print(1)\n   ```\n~~~\n~~~"
    r = X.extract(text)
    assert r.files == {"a.py": "print(1)\n"}


def test_crlf():
    r = X.extract("**a.py**\r\n```python\r\nx=1\r\n```\r\n")
    assert r.files == {"a.py": "x=1\n"}


def test_unclosed_fence_is_kept_with_warning():
    r = X.extract("**a.py**\n```python\nx=1\ny=2")
    assert r.files == {"a.py": "x=1\ny=2\n"}
    assert any("never closed" in w for w in r.warnings)


def test_duplicate_path_keeps_last_and_warns():
    text = reply("**a.py**", block("python", "v=1"), "**a.py**", block("python", "v=2"))
    r = X.extract(text)
    assert r.files == {"a.py": "v=2\n"}
    assert any("duplicate" in w for w in r.warnings)


def test_file_and_directory_conflict():
    text = reply("**app.cfg**", block("", "x"), "**app.cfg/main.py**", block("python", "y"))
    r = X.extract(text)
    assert "app.cfg" not in r.files and "app.cfg/main.py" in r.files
    assert any("both a file and a directory" in w for w in r.warnings)


def test_inline_triple_backticks_are_not_fences():
    r = X.extract("Use ```code``` inline.\n**a.py**\n```python\nx=1\n```")
    assert list(r.files) == ["a.py"]


# ---------------------------------------------------------------- path safety

@pytest.mark.parametrize("bad", [
    "/etc/passwd", "../evil.py", "a/../../evil.py", "a/b/../../../x.py", "..", "~/x.py",
    "C:/x.py", "a\\b.py", "a/..", "",
])
def test_safe_relpath_rejects(bad):
    with pytest.raises(X.UnsafePath):
        X.safe_relpath(bad)


@pytest.mark.parametrize("good,norm", [("app.py", "app.py"), ("./app.py", "app.py"),
                                       ("a//b.py", "a/b.py"), ("a/./b.py", "a/b.py"),
                                       ("a/..b/c.py", "a/..b/c.py"), ("dir/.env", "dir/.env")])
def test_safe_relpath_accepts(good, norm):
    assert X.safe_relpath(good) == norm


def test_traversal_blocks_are_unplaced_with_warning_and_not_written(tmp_path):
    text = reply("**../evil.py**", block("python", "x"), "**/etc/cron.d/x.sh**", block("sh", "y"),
                 "**ok/a.py**", block("python", "z"))
    r = X.extract(text)
    assert list(r.files) == ["ok/a.py"]
    assert len(r.unplaced) == 2 and len(r.warnings) == 2
    site = tmp_path / "site"
    site.mkdir()
    X.write_files(r.files, site)
    assert (site / "ok/a.py").read_text() == "z\n"
    assert not (tmp_path / "evil.py").exists()


def test_traversal_in_info_string_and_comment_also_rejected():
    r = X.extract(block("python ../x.py", "a=1") + "\n" + block("python", "# /abs/y.py\nb=1"))
    assert r.files == {} and len(r.unplaced) == 2


def test_write_files_defends_even_if_called_with_bad_path(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(X.UnsafePath):
        X.write_files({"../x.py": "boom"}, site)
    assert not (tmp_path / "x.py").exists()
