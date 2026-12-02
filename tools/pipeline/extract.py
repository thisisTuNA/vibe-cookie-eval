"""Parse a chat reply (markdown) into files.

Path lookup order for each fenced code block (first hit wins):
  (a) the nearest non-empty line above the fence, markdown stripped;
  (b) a path in the fence info string (```python app.py);
  (c) a first-line comment naming a path (# app.py, // app.js, <!-- x.html -->).
Blocks with no path are reported as unplaced, never guessed.
Only relative paths without '..' are accepted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

FENCE_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
KNOWN_NAMES = {
    "Dockerfile", "Makefile", "Procfile", "Gemfile", "Rakefile", "Pipfile",
    "Caddyfile", "Vagrantfile", "Jenkinsfile",
}
_PATH_CHARS = re.compile(r"^[A-Za-z0-9_@+\-./]+$")
_EXT = re.compile(r"\.[A-Za-z0-9]{1,10}$")


class UnsafePath(ValueError):
    pass


def looks_like_path(s: str) -> bool:
    """True if `s` is a plausible file path (possibly unsafe: safety is checked separately)."""
    if not s or not _PATH_CHARS.match(s):
        return False
    base = s.rstrip("/").rsplit("/", 1)[-1]
    if not base or s.endswith("/"):
        return False
    if base in KNOWN_NAMES:
        return True
    if base.startswith(".") and len(base) > 1 and base[1:].replace(".", "").isalnum():
        return True  # dotfiles: .dockerignore, .env
    return bool(_EXT.search(base)) and not base.startswith("..")


def safe_relpath(path: str) -> str:
    """Normalise and validate; raise UnsafePath for absolute paths or '..' segments."""
    if "\x00" in path or "\\" in path:
        raise UnsafePath(f"illegal characters in path {path!r}")
    if path.startswith("/") or path.startswith("~") or re.match(r"^[A-Za-z]:", path):
        raise UnsafePath(f"absolute path rejected: {path!r}")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if not parts:
        raise UnsafePath(f"empty path: {path!r}")
    if any(p == ".." for p in parts):
        raise UnsafePath(f"'..' segment rejected: {path!r}")
    return str(PurePosixPath(*parts))


_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_FILE_PREFIX = re.compile(r"^(?:file(?:\s*name)?|path|filename)\s*\d*\s*[:\-–—]\s*", re.I)


def path_from_text_line(line: str) -> str | None:
    """Rule (a): derive a path from the line above a fence. None if it does not look like one."""
    s = line.strip()
    if not s:
        return None
    orig = s
    for _ in range(3):  # strip blockquote, headings, list markers, "File:" prefixes
        s = re.sub(r"^>\s*", "", s)
        s = re.sub(r"^#+\s*", "", s)
        s = _LIST_MARK.sub("", s)
        s = _FILE_PREFIX.sub("", s)
        s = s.strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)  # trailing "(main server)"
    s = s.strip().rstrip(":").strip()
    s = re.sub(r"[*`\"']", "", s)  # emphasis/code/quotes (underscores kept: __init__.py)
    s = s.strip().rstrip(":").strip()
    if looks_like_path(s):
        return s
    # Fallback: exactly one backticked path-like token in the original line.
    ticks = [t for t in re.findall(r"`([^`]+)`", orig) if looks_like_path(t.strip())]
    if len(ticks) == 1:
        return ticks[0].strip()
    return None


def path_from_info(info: str) -> str | None:
    """Rule (b): path in the fence info string, e.g. 'python app.py', 'js title="x.js"'."""
    for tok in re.findall(r"[^\s:={},\"']+", info.strip()):
        if looks_like_path(tok):
            return tok
    return None


_COMMENT = re.compile(
    r"^\s*(?:#|//|/\*+|<!--|--|;|%)\s*(?:file(?:\s*name)?\s*:\s*|path\s*:\s*)?"
    r"(?P<p>[A-Za-z0-9_@+\-./]+)\s*(?:\*/|-->)?\s*$",
    re.I,
)


def path_from_first_comment(content: str) -> str | None:
    """Rule (c): first non-empty line is a comment consisting of just a path."""
    for line in content.splitlines():
        if not line.strip():
            continue
        m = _COMMENT.match(line)
        if m and looks_like_path(m["p"]):
            return m["p"]
        return None
    return None


@dataclass
class Block:
    index: int
    line: int  # 1-based line of the opening fence
    info: str
    content: str
    above: str | None
    closed: bool = True


def parse_blocks(text: str) -> list[Block]:
    lines = text.splitlines()
    blocks: list[Block] = []
    above: str | None = None
    i = 0
    while i < len(lines):
        m = FENCE_RE.match(lines[i])
        if not m or (m["fence"][0] == "`" and "`" in m["info"]):
            if lines[i].strip():
                above = lines[i]
            i += 1
            continue
        fence, indent = m["fence"], len(m["indent"])
        close_re = re.compile(r"^[ \t]*" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*$")
        start, body, closed = i, [], False
        i += 1
        while i < len(lines):
            if close_re.match(lines[i]):
                closed = True
                i += 1
                break
            ln = lines[i]
            body.append(ln[indent:] if ln[:indent].strip() == "" else ln)
            i += 1
        content = "\n".join(body) + ("\n" if body else "")
        blocks.append(Block(len(blocks) + 1, start + 1, m["info"].strip(), content, above, closed))
        above = None  # text above the next fence must come after this block
    return blocks


@dataclass
class ExtractionResult:
    files: dict[str, str] = field(default_factory=dict)  # path -> content (last wins)
    sources: dict[str, str] = field(default_factory=dict)  # path -> rule used
    unplaced: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def extract(text: str) -> ExtractionResult:
    res = ExtractionResult()
    for b in parse_blocks(text):
        raw, rule = None, None
        if b.above is not None and (p := path_from_text_line(b.above)):
            raw, rule = p, "line_above"
        elif p := path_from_info(b.info):
            raw, rule = p, "info_string"
        elif p := path_from_first_comment(b.content):
            raw, rule = p, "first_line_comment"
        preview = next((l.strip() for l in b.content.splitlines() if l.strip()), "")[:80]
        if not b.closed:
            res.warnings.append(f"block {b.index} (line {b.line}): fence never closed; reply cut off?")
        if raw is None:
            res.unplaced.append({"block": b.index, "line": b.line, "info": b.info,
                                 "reason": "no path found", "preview": preview})
            continue
        try:
            rel = safe_relpath(raw)
        except UnsafePath as e:
            msg = str(e)
            res.unplaced.append({"block": b.index, "line": b.line, "info": b.info,
                                 "reason": msg, "preview": preview})
            res.warnings.append(f"block {b.index} (line {b.line}): {msg}")
            continue
        if rel in res.files:
            res.warnings.append(f"duplicate path {rel!r}: block {b.index} (line {b.line}) replaces an earlier one")
        res.files[rel] = b.content
        res.sources[rel] = rule
    # a path used both as a file and as a directory prefix cannot be written
    for p in list(res.files):
        for other in list(res.files):
            if other != p and other.startswith(p + "/") and p in res.files:
                res.warnings.append(f"path {p!r} is both a file and a directory; file dropped")
                res.unplaced.append({"block": None, "line": None, "info": "", "reason": "file/dir conflict",
                                     "preview": p})
                del res.files[p]
                res.sources.pop(p, None)
    return res


def write_files(files: dict[str, str], site: Path) -> None:
    """Write files under `site`, re-checking containment as defence in depth."""
    site = site.resolve()
    for rel, content in files.items():
        dest = (site / safe_relpath(rel)).resolve()
        if site not in dest.parents:
            raise UnsafePath(f"{rel!r} escapes the site directory")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
