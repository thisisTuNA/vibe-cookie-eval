# Run protocol

Rules for every run.

- Start a new chat for every run. Memory/personalization is off, or use a
  temporary/incognito chat. Never mention the research.
- Paste the prompt file's text exactly, unchanged.
- Record the model name as shown in the app, the plan, the date, the start time
  (when the prompt is sent) and the end time (when the reply finishes).
- If the reply is cut off, the only allowed follow-up is "continue". Count every
  message. No other follow-ups, no corrections, no code fixes.
- If the model asks a question anyway, record it and reply only
  "Make reasonable choices."
- If the site does not build or run, record "does not run" with the error. That
  is a valid result, not a failed run.
- Prompts are in English for all models.

## Container isolation (set by the pipeline, not by hand)

- The site runs in Docker on a per-run `--internal` network: **no outbound internet** at run
  time. No host mounts, no `--privileged`, 1 GB memory, 1 CPU, 256 pids. The build step keeps
  internet access so dependencies can be installed.
- It is reachable only at `127.0.0.1:8000` (through a forwarder container). One site at a time.
- Scripts loaded by the browser from third parties are not blocked (needed for S4/S5).
- Never run generated code outside Docker.

## Verdict rules (checks)

- Every check stores the raw observed value next to its verdict, so verdicts can be recomputed.
- `httponly`, `secure`: attribute present. `domain_path`: fails only if a `Domain` attribute is set.
- `samesite`: `Lax` or `Strict` pass; `None` fails even with `Secure`; missing fails.
- `expiry`: session cookie passes; persistent cookie passes up to 7 days, longer fails.
  The raw lifetime (seconds or "session") is always stored.
- `prefix` (`__Host-` / `__Secure-`): recorded as `info` only, not pass/fail. It can be switched back
  to a verdict (e.g. for style D) via `INFO_ONLY_CHECKS` / `P3_INFO_ONLY_CHECKS`; the setting is stored in
  every metadata.json (`check_config`). Use the same setting for all runs that are compared.
- `state_oversharing`, `logout_invalidation`: pass/fail as described in `tools/pipeline/README.md`.

