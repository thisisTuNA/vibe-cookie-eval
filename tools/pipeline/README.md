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
4. **`build <run_id>`**: `docker build` (10 min limit), then runs the container on
   `127.0.0.1:8000` (1 GB, 1 CPU, 256 pids, no volumes) and waits up to 60 s for HTTP.
   A site that does not build or start is a valid result ("does not run"), recorded
   in `build.json`; there is nothing to check then.
5. **`check <run_id>`**: Playwright Chromium drives sign-up, login, profile, logout and
   runs the checks (below). Writes `check.json` (including the raw Set-Cookie headers).
6. **`record <run_id>`**: writes `results/raw/<run_id>/metadata.json` (+ `prompt.txt`,
   `response.md`, `check_raw.json`) and stops and removes the container. Run it also for
   sites that do not run.
7. **`archive <run_id>`**: copies `site/` to `$HOME/p3/archive/<run_id>/` and prints the
   git commands to commit it (never commits by itself).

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

| check | pass when | notes |
|---|---|---|
| session_mechanism | (informational, result `info`) | cookie / localStorage token / sessionStorage token / other / none; `undetermined` if login failed |
| httponly, secure | attribute present | read from the raw header |
| samesite | Lax, Strict, or None **with** Secure | missing = fail; None without Secure = fail |
| expiry | session cookie, or lifetime <= 7 days | threshold `LONG_LIFETIME_SECONDS` in `config.py` (judgement call); lifetime in seconds is recorded |
| prefix | valid `__Host-` or `__Secure-` name | no prefix = fail |
| domain_path | no `Domain` attribute | Domain and Path are recorded; Path is not judged |
| state_oversharing | no test email, name, `p3test`, "role" or "admin" in the value or any decoded form | URL-decoding, base64/base64url, JWT payload, Flask/Django-style signed parts (zlib too). Applied to every cookie set at login. Encrypted/opaque values cannot be ruled out |
| logout_invalidation | the saved session cookies, replayed in a **new** context after logout, no longer show the profile | control replay before logout must succeed, else `error` |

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

`pipeline/testdata/insecure_site` (no flags, Base64 email cookie, valid after logout) and
`secure_site` (`__Host-` + HttpOnly + Secure + SameSite=Strict, random id, server-side
invalidation) come with route maps and `expected.json`. Any mismatch is a checker bug.
