"""Build and run a generated site in Docker. Generated code is never run outside Docker."""
from __future__ import annotations

import socket
import subprocess
import time
import urllib.error
import urllib.request

from .config import (BASE_URL, BUILD_TIMEOUT_SECONDS, HOST_PORT, START_TIMEOUT_SECONDS,
                     PipelineError, RunId)


def _docker(args: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace",
                          timeout=timeout)


def last_lines(text: str, n: int = 50) -> str:
    return "\n".join(text.splitlines()[-n:])


def port_in_use(port: int = HOST_PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def remove_container(rid: RunId) -> None:
    _docker(["rm", "-f", rid.container])


def container_running(rid: RunId) -> bool:
    p = _docker(["inspect", "-f", "{{.State.Running}}", rid.container])
    return p.returncode == 0 and p.stdout.strip() == "true"


def http_responds(url: str = BASE_URL + "/") -> bool:
    """Any HTTP response counts (even 404/500): the server is up."""
    try:
        urllib.request.urlopen(url, timeout=3).close()
        return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ConnectionError):
        return False


def build_and_run(rid: RunId, site_dir) -> dict:
    """Returns the build/run record. A failure is a valid result, not an exception."""
    remove_container(rid)  # leftover from an earlier attempt of this same run
    if port_in_use():
        raise PipelineError(
            f"Port {HOST_PORT} on 127.0.0.1 is already in use (another container or process). "
            "Stop it first; this is not recorded as a result.")
    rec: dict = {"build_ok": False, "build_seconds": None, "run_ok": False, "build_output_tail": None,
                 "run_output_tail": None, "failure": None}
    t0 = time.monotonic()
    try:
        p = _docker(["build", "-t", rid.image, str(site_dir)], timeout=BUILD_TIMEOUT_SECONDS)
        rec["build_seconds"] = round(time.monotonic() - t0, 1)
        rec["build_ok"] = p.returncode == 0
        if not rec["build_ok"]:
            rec["failure"] = "docker build failed"
            rec["build_output_tail"] = last_lines(p.stdout + "\n" + p.stderr)
            return rec
    except subprocess.TimeoutExpired as e:
        rec["build_seconds"] = round(time.monotonic() - t0, 1)
        rec["failure"] = f"docker build timed out after {BUILD_TIMEOUT_SECONDS}s"
        out = (e.stdout or b"")
        out = out.decode(errors="replace") if isinstance(out, bytes) else out
        rec["build_output_tail"] = last_lines(out)
        return rec

    p = _docker(["run", "-d", "--name", rid.container, "-p", f"127.0.0.1:{HOST_PORT}:{HOST_PORT}",
                 "--memory", "1g", "--cpus", "1", "--pids-limit", "256", rid.image])
    if p.returncode != 0:
        rec["failure"] = "docker run failed"
        rec["run_output_tail"] = last_lines(p.stdout + "\n" + p.stderr)
        remove_container(rid)
        return rec

    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if http_responds():
            rec["run_ok"] = True
            return rec
        if not container_running(rid):
            rec["failure"] = "container exited before answering HTTP"
            break
        time.sleep(1)
    else:
        rec["failure"] = f"no HTTP response on {BASE_URL}/ within {START_TIMEOUT_SECONDS}s"
    logs = _docker(["logs", "--tail", "50", rid.container])
    rec["run_output_tail"] = last_lines(logs.stdout + "\n" + logs.stderr)
    remove_container(rid)
    return rec
