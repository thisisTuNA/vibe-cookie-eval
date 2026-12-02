"""Command-line interface: python -m pipeline <command> <run_id>."""
from __future__ import annotations

import argparse
import json
import shutil
import sys

from . import docker_ops, extract as X, record, routemap
from .config import PipelineError, RunId, archive_dir, parse_run_id, run_dir
from .start import start as start_cmd


def cmd_start(rid: RunId) -> None:
    start_cmd(rid)


def cmd_extract(rid: RunId) -> None:
    d = run_dir(rid)
    resp = d / "response.md"
    if not resp.is_file() or not resp.read_text(encoding="utf-8").strip():
        raise PipelineError(f"{resp} is missing or empty: paste the full reply there first")
    res = X.extract(resp.read_text(encoding="utf-8"))
    site = d / "site"
    if site.exists():
        shutil.rmtree(site)  # our own output folder from an earlier extract
    site.mkdir(parents=True)
    X.write_files(res.files, site)
    info = {"files": sorted(res.files), "sources": res.sources, "unplaced_blocks": res.unplaced,
            "warnings": res.warnings}
    (d / "extraction.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    rm = d / "routemap.yaml"
    if rm.exists():
        print(f"(routemap.yaml already exists, kept as is)")
    else:
        routemap.write_template(rm, rid.raw)
    print(f"Extracted {len(res.files)} file(s) into {site}:")
    for f in sorted(res.files):
        print(f"  {f}  [{res.sources[f]}]")
    if res.unplaced:
        print(f"\nUNPLACED blocks ({len(res.unplaced)}), not written:")
        for u in res.unplaced:
            print(f"  block {u['block']} line {u['line']}: {u['reason']}: {u['preview']!r}")
    for w in res.warnings:
        print(f"WARNING: {w}")
    if "Dockerfile" not in res.files:
        print("WARNING: no Dockerfile among the extracted files; the build will fail")
    print(f"\nFill in {rm} before running check.")


def cmd_build(rid: RunId) -> None:
    d = run_dir(rid)
    site = d / "site"
    if not site.is_dir():
        raise PipelineError(f"{site} not found; run `extract` first")
    print(f"Building {rid.image} (timeout 10 min) ...")
    rec = docker_ops.build_and_run(rid, site)
    (d / "build.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    if rec["run_ok"]:
        print(f"OK: built in {rec['build_seconds']}s, answering on http://127.0.0.1:8000/")
    else:
        print(f"DOES NOT RUN ({rec['failure']}). This is a valid result and is recorded.")
        tail = rec["build_output_tail"] or rec["run_output_tail"]
        if tail:
            print("--- last output ---\n" + tail)


def cmd_check(rid: RunId) -> None:
    from .check import run_checks
    d = run_dir(rid)
    rm = routemap.load(d / "routemap.yaml")
    if not docker_ops.container_running(rid):
        raise PipelineError(f"container {rid.container} is not running; run `build` first "
                            "(if the build failed there is nothing to check)")
    out = run_checks(rm)
    (d / "check.json").write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print("Steps:")
    for k, v in out["steps"].items():
        print(f"  {k:8} {'ok' if v['ok'] else 'FAILED: ' + str(v['error'])}")
    print(f"\nSession mechanism: {out['session_mechanism']}")
    print("Checks:")
    for c in out["checks"]:
        if c["id"] != "session_mechanism":
            print(f"  {c['id']:20} {c['result']:15} {c['evidence']}")
    print(f"\nSaved {d / 'check.json'}")


def cmd_record(rid: RunId) -> None:
    out = record.write_record(rid)
    print(f"Wrote {out / 'metadata.json'} (+ prompt.txt, response.md); container removed.")


def cmd_archive(rid: RunId) -> None:
    dest = record.archive_site(rid)
    root = archive_dir()
    print(f"Copied site to {dest}. Not committed. To commit:")
    print(f"  cd {root} && git add {rid.raw} && git commit -m \"Add {rid.raw}\"")


COMMANDS = {"start": cmd_start, "extract": cmd_extract, "build": cmd_build, "check": cmd_check,
            "record": cmd_record, "archive": cmd_archive}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline", description="vibe-cookie-eval experiment pipeline v1")
    ap.add_argument("command", choices=list(COMMANDS))
    ap.add_argument("run_id", help="<model>_<scenario>_<style>_<NN>, e.g. claude-free_S1_A_01")
    args = ap.parse_args(argv)
    try:
        COMMANDS[args.command](parse_run_id(args.run_id))
    except PipelineError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\naborted", file=sys.stderr)
        return 130
    return 0
