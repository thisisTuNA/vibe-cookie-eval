# Experiment pipeline v1

Semi-manual: San types each prompt into the chat app; this tool does the rest
(save code, build and run in Docker, run the cookie checks, write metadata).
No API calls. Generated code only ever runs inside Docker.

## Setup (once)

```bash
cd tools
python3 -m venv .venv
.venv/bin/pip install playwright tiktoken pyyaml pytest
.venv/bin/playwright install chromium     # large download
```

Run from `tools/` as `.venv/bin/python -m pipeline <command> <run_id>`, or use the
wrapper `tools/p3 <command> <run_id>`.

`run_id` = `<model>_<scenario>_<style>_<NN>`, e.g. `claude-free_S1_A_01`.
Models: claude-free, claude-paid, chatgpt, gemini, deepseek. Styles: A, D.
The prompt is `prompts/<scenario>_<style>.txt` and is never modified.

Folders (override with `P3_APPS_DIR`, `P3_RESULTS_DIR`, `P3_ARCHIVE_DIR`):
`$HOME/p3/apps/<run_id>/` (work), `results/raw/<run_id>/` (this repo),
`$HOME/p3/archive/<run_id>/` (finished sites).

## Per-run procedure

Rules for every run are in `docs/run-protocol.md` (new chat, memory off, no mention
of the research). Port 8000 on 127.0.0.1 must be free: one site at a time.

1. **`start <run_id>`**: prints the prompt (and copies it to the clipboard if `xclip`
   or `xsel` exists). Press Enter when you send it, Enter when the reply has finished,
   then answer: model name shown in the app, plan, number of "continue" messages,
   whether the model asked a question. Writes `run.json`.
   Then paste the **full** reply (all messages in order) into `apps/<run_id>/response.md`.
2. **`extract <run_id>`**: splits `response.md` into `apps/<run_id>/site/` and writes the
   `routemap.yaml` template (kept if it already exists). Check the printed file list and
   the *unplaced* blocks (blocks with no recognisable path are never guessed).
3. **Fill in `apps/<run_id>/routemap.yaml`** by reading `site/`: sign-up and login URLs,
   form field names (`name="..."`), `profile_url`, and the logout click selector (or url + method).
4. **`build <run_id>`**: `docker build` (10 min limit; the build keeps internet access for
   dependencies), then runs the site **without outbound internet** (see "Container isolation")
   reachable on `127.0.0.1:8000` (1 GB, 1 CPU, 256 pids, no volumes) and waits up to 60 s for HTTP.
   A site that does not build or start is a valid result ("does not run"), recorded
   in `build.json`; there is nothing to check then.
5. **`check <run_id>`**: Playwright Chromium drives sign-up, login, profile, logout and
   runs the checks (below). Writes `check.json` (including the raw Set-Cookie headers).
6. **`record <run_id>`**: writes `results/raw/<run_id>/metadata.json` (+ `prompt.txt`,
   `response.md`, `check_raw.json`) and stops and removes the container. Run it also for
   sites that do not run.
7. **`archive <run_id>`**: copies `site/` to `$HOME/p3/archive/<run_id>/` and prints the
   git commands to commit it (never commits by itself).

## Container isolation

The site container runs on a per-run `docker network create --internal` network
(`p3-net-<run_id lowercased>`): it can talk to nothing outside that network, so generated
code cannot reach the internet at run time (no mounts, no `--privileged`, 1 GB / 1 CPU / 256 pids).
Verified on this machine (Docker 29.1.3): a port published from a container that is only on an
internal network is **not** reachable from the host, so a small forwarder container
(`p3-<run_id>-proxy`, image `python:3.12-slim`, 64 MB / 0.5 CPU / 32 pids) is attached to both the
default bridge (publishing `127.0.0.1:8000`) and the internal network, and forwards TCP to the
site. Playwright on the host therefore still uses `http://127.0.0.1:8000`. Third-party scripts
loaded by the *browser* are unaffected; only the server container is isolated.
A site that needs the internet at run time (e.g. calls an API at startup) will fail or misbehave,
which is recorded like any other result. `record` removes site, forwarder and network.
The integration test proves it with a probe site that tries IPs and DNS names (all `BLOCKED`), plus
a control run of the same probe on the default network (`REACHED`).

Docker images (`p3-<run_id lowercased>`) are kept; clean up now and then with `docker image prune`.

## How `extract` finds a file path

For each fenced code block, first hit wins: (a) the nearest non-empty line above the fence
after stripping markdown (`**`, backticks, `#`, `File:`, list numbers, trailing colon; as a
fallback, exactly one backticked path-like token in that line), (b) a path in the fence
info string (```` ```python app.py ````), (c) a first-line comment that is only a path
(`# app.py`, `// app.js`, `<!-- x.html -->`). Absolute paths and any `..` segment are rejected
(listed as unplaced, with a warning). A duplicate path keeps the last block, with a warning.

## What `check` does

Fixed fake identity: "Test User" / `p3test` / `p3test@example.com` / `P3-test-pass-91!`.
Sign-up runs in its own browser context, login in a fresh one. Raw `Set-Cookie` headers are
recorded per phase with `response.headers_array()` (including 302 redirects); flags are
parsed from the raw header, not from Playwright's normalised cookie.

Session cookies = cookies set or changed by the login response (and its redirects) or new in
the jar after login, then reduced to the ones **necessary** for the profile page: each is
removed in turn and the profile re-requested in a new context. If the login-set cookies alone
do not reproduce the session, the whole jar is used and the evidence says so.

| check | pass when | raw value stored (`observed`, per cookie) |
|---|---|---|
| session_mechanism | (informational, result `info`) cookie / localStorage token / sessionStorage token / other / none; `undetermined` if login failed | session cookie names, token-like storage keys |
| httponly, secure | attribute present | true/false from the raw header |
| samesite | `Lax` or `Strict`. `None` **fails, even with Secure**; missing fails | the raw attribute value (`null` = absent) |
| expiry | session cookie, or lifetime <= 7 days (`LONG_LIFETIME_SECONDS`, `config.py`) | `lifetime` = seconds or `"session"`, plus raw `max_age` and `expires` |
| prefix | **not a verdict**: result `info`, `value` = `__Host-`, `__Secure-` or `none` | prefix and whether its requirements are met; `verdict_if_enforced` keeps what pass/fail would have been |
| domain_path | no `Domain` attribute | Domain and Path (Path is not judged) |
| state_oversharing | no test email, name, `p3test`, "role" or "admin" in the value or any decoded form | the cookie value and the matches. URL-decoding, base64/base64url, JWT payload, Flask/Django-style signed parts (zlib too); applied to every cookie set at login. Encrypted/opaque values cannot be ruled out |
| logout_invalidation | the saved session cookies, replayed in a **new** context after logout, no longer show the profile | control replay result, the replay (status, final URL, logged in?), whether the cookie was cleared in the browser |

**Info-only checks.** `INFO_ONLY_CHECKS = {"prefix"}` in `config.py` lists checks reported as `info`.
To make prefix a verdict again (e.g. for prompt style D) either edit that set or run
`P3_INFO_ONLY_CHECKS= .venv/bin/python -m pipeline check <run_id>` (comma-separated names; empty = none).
The setting in force is stored as `check_config` in `check.json` and `metadata.json`; keep it the same
for all runs you compare. Because the raw values are stored, verdicts can be recomputed later.

Results are `pass` / `fail` / `not_applicable` / `error`. A flow step that fails (field not
found, ...) is recorded under `steps`, later steps still run, and checks that cannot be made
are `error` with the reason.

## Known limits of v1

- The route map is written by hand per run.
- Profile detection looks for the test email (or `profile_marker`) in the rendered page.
- Cookies set from JavaScript have no Set-Cookie header; their flags come from the browser jar.
- A session that rotates on every request can break the replay checks (control replay reports it).
- The site is served over plain HTTP on localhost, so `Secure` is checked as a flag, not as TLS behaviour.
- Token counts are estimates (`tiktoken cl100k_base`, same tokenizer for every model).

## Tests

```bash
cd tools
.venv/bin/python -m pytest -q                       # unit tests
P3_INTEGRATION=1 .venv/bin/python -m pytest -q      # + end-to-end on the sample sites (Docker, Chromium)
```
Integration needs port 8000 free and the images `python:3.12-slim` and `node:22-alpine`.

Sample sites in `pipeline/testdata/`, each with a route map; `expected.json` holds the expected result per check:
`insecure_site` (Python; no flags, Base64 email cookie, valid after logout), `secure_site` (Python;
`__Host-` + HttpOnly + Secure + SameSite=Strict, random id, server-side invalidation) and `mixed`
(Node.js, no dependencies; signed JWT with the email in an HttpOnly, SameSite=Lax, non-Secure cookie
with a 30-day lifetime, a non-session `theme` cookie, logout only clears the cookie), which catches
coupled checks. `egress_probe` is the network-isolation probe. Any mismatch is a checker bug.
