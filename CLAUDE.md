# vibe-cookie-eval — Project context

Owner: San (solo). Course: HUST "Project 3", semester 20261 (to confirm; earlier
notes said 20271).
Weekly progress report in **Vietnamese** on the advisor's template, due **before
Wednesday** each week. No final report required for now.

## Research question
How do different AI models, and adding explicit security constraints to the
prompt, affect the **cookie security and privacy** of websites generated through
vibe coding?

## Advisor's goals (translated)
Main objective: build a **tool that evaluates web apps made with vibe coding**.
Steps:
1. Define vibe-coding workflows.
2. Run them to generate websites.
3. Scan/check the generated code and collect results.
4. Build a dataset.
5. Build the evaluation tool's functions.

The background brief is guidance, not a strict spec.

## Background brief
PDF to be placed in `references/`. Risks it names:
- Missing `HttpOnly` / `Secure` / `SameSite` flags.
- "State oversharing": user info or role stored in a cookie, only Base64-encoded.
- "Framework roulette": safety depends on which library the AI picks.
- Weak cookie lifecycle: very long expiry, no revocation on logout or password change.
- Cookies set before consent.
- Third-party scripts (analytics, video) adding tracking cookies.
- Data-minimization violations (UI state or search history in cookies).
It proposes a prompt benchmark (**CookieSecBench**) and **"Secure Vibe Coding"**
(security constraints written into prompts).

## Design (agreed with advisor 2026-11-26)

### Pipeline
Semi-manual. San types each prompt into the model's chat app by hand. Tooling
automates the rest:
1. Save the code from the response into a run folder.
2. Build and run the site in Docker (no outbound internet for the running container).
3. Run the cookie checks.
4. Write one metadata record.

No API calls.

### Models (main comparison)
Start with **Claude free** and **Claude paid** (claude.ai). Add ChatGPT, Gemini
and DeepSeek if time allows.

### Prompt styles — see `workflows/`
- **A** Plain one-shot prompt describing the features.
- **D** The same prompt plus explicit security constraints ("Secure Vibe Coding"
  from the brief).

Workflows B, C and E are dropped.

Every prompt includes the same neutral **packaging instruction** so the pipeline
can run any site. See `workflows/packaging.md`.

### Scenarios (what the AI is asked to build) — see `scenarios/`
- **S1** Login and session.
- **S2** User state or role kept in a cookie.
- **S3** Session lifecycle (remember me, logout, password change).
- **S4** Cookie consent and tracking.
- **S5** Third-party embeds (analytics, video).
- **S6** Data minimization (cart, search history, UI preferences).
- Optional: **S7** admin area by role; **S8** OAuth login.

Scope is flexible.

### Repeated runs
Every (model, style, scenario) combination is run several times. The number of
repeats is decided after the S1 pilot.

### Checks run on every site
Checks are **behaviour-based**: they test the running site over HTTP, so results
do not depend on the framework the model picks. Own checks are the main
contribution; SonarQube is optional.
- **Easy:** Set-Cookie flags, expiry (over 7 days fails), `__Host-` / `__Secure-` prefixes
  (recorded as info, not pass/fail), Domain/Path, `SameSite=None` (fails), hardcoded session secrets, tokens in localStorage.
- **Medium:** session fixation, old session still valid after logout or password
  change, session ID randomness, edited-cookie acceptance, CSRF, CORS with
  credentials, HSTS / CSP / Cache-Control.
- **Harder:** cookies set before consent, third-party trackers (Playwright).

### Metadata per run
- Model name as shown in the app, plan (free/paid), date.
- Scenario, prompt style, run number.
- Prompt verbatim and full response text.
- Start and end timestamps, number of messages.
- Token count: an **estimate** (method to be decided), always labelled as an
  estimate.
- Each check's result.

### Open questions
- How to estimate tokens.
- How to disable memory in each chat app.
- Number of repeats per combination.
- Which extra models.

## Rules for this project
1. **Experimental hygiene.**
   - Every run starts in a **new chat**.
   - Memory/personalization is off, or a temporary/incognito chat is used.
   - Never mention the research in a chat.
   - Record the model name and date for every run.
   - Run each model's series within a short time window, because chat apps do
     not let you pin a model version.
2. **Folder layout.**
   - `$HOME/p3/research` = this repo.
   - `$HOME/p3/archive` = git repo of finished generated sites.
   - `$HOME/p3/apps` = working folder for runs, not in git.
   - Run folders are named `<model>_<scenario>_<style>_<run>`,
     e.g. `claude-free_S1_A_01`.
   - Metadata lives in this repo at `results/raw/<run>/metadata.json`.
3. **Safety.** Generated apps are untrusted and may be insecure. Run them only on
   localhost or in Docker (running containers have no outbound internet), never deploy them, and use no real credentials or
   personal data.
4. **Ask San first** before any long or expensive run (token cost) and before
   installing heavy software.
5. **Honesty.** Be direct. If unsure, say so. Never invent results, references
   or numbers.
6. Respond in **English**. Keep the dated decisions log in `docs/decisions.md`.

## Repository layout
```
CLAUDE.md          this file
docs/decisions.md  dated decisions log
docs/plan.md       6-week plan
docs/run-protocol.md  rules for every run
references/        background brief PDF and papers
prompts/           exact prompt texts, frozen (never edit after first use)
workflows/         prompt styles (A and D)
scenarios/         scenario definitions (S1-S6)
tools/             pipeline, check scripts and scanner configs
scans/             scanner outputs
results/raw/       raw per-run results and metadata (large files git-ignored)
results/tables/    aggregated tables
report/            weekly reports
```
