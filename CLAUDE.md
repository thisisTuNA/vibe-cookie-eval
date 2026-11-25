# vibe-cookie-eval — Project context

Owner: San (solo). Course: HUST "Project 3", semester 20271.
Final report due: **3 Jan 2027**. Time budget: ~4-6 h/week.
Advisor meetings: Thursdays and Sundays.

## Research question
How does the prompting workflow used with an AI coding assistant ("vibe coding")
affect the security and quality of the generated website, with a focus on
**cookie security and privacy**?

## Advisor's goals (translated)
1. Define vibe-coding workflows (one-shot, few-shot / multiple prompts, ...).
   (Advisor confirmed we may interpret this freely. We use B = incremental
   multi-turn and candidate E = classic few-shot.)
2. Run them to generate websites.
3. Scan the generated code with scanners (SonarQube was named) and collect results.
4. Build a dataset.
5. Build the functions of an evaluation tool.
The advisor encourages diverse scenarios.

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

## Design (DRAFT — to be confirmed with advisor on 26 Nov 2026)

### Workflows (how we ask) — see `workflows/`
- **A** One-shot detailed prompt.
- **B** Incremental multi-turn: several short prompts, one feature at a time.
  Not called few-shot.
- **C** Fix-loop: scanner findings fed back to the AI, 2 rounds.
- **D** One-shot plus explicit security constraints.
- **E** (candidate, pilot on S1 only): classic few-shot. The prompt includes
  example code taken from a DIFFERENT feature than the one being built, so the
  AI cannot copy a solution.

### Scenarios (what the AI is asked to build) — see `scenarios/`
- **S1** Login and session.
- **S2** User state or role kept in a cookie.
- **S3** Session lifecycle (remember me, logout, password change).
- **S4** Cookie consent and tracking.
- **S5** Third-party embeds (analytics, video).
- **S6** Data minimization (cart, search history, UI preferences).
- Optional: **S7** admin area by role; **S8** OAuth login.

### Matrix
4 workflows x 6 scenarios = **24 sites**, plus an S1_E pilot. Number of repeat
runs per cell: undecided. Generator model pinned to `claude-sonnet-5-5`.
A second model only if time remains.

### Checks run on every site
- **Easy:** Set-Cookie flags, expiry, `__Host-` / `__Secure-` prefixes, Domain/Path,
  `SameSite=None` without `Secure`, hardcoded session secrets, tokens in localStorage.
- **Medium:** session fixation, old session still valid after logout or password
  change, session ID randomness, edited-cookie acceptance, CSRF, CORS with
  credentials, HSTS / CSP / Cache-Control.
- **Harder:** cookies set before consent, third-party trackers (Playwright).

### Tools
- SonarQube (Docker): static analysis + code-quality metrics.
- Own Python script: cookie and session-behaviour checks.
- Playwright: consent and third-party checks.
- OWASP ZAP baseline scan: only if time allows.

### Open questions
- Does SonarQube have cookie rules for JavaScript/TypeScript? (It does for some
  languages, e.g. Java, C#, PHP, Python, Go.) Not yet verified for JS/TS.
- Fixed framework for all sites, or let the AI choose?
- Does the advisor agree with this meaning of "scenario"?
- How is workflow C measured without being graded by the scanner used in its
  own loop?
- How many repeat runs per cell?
- Is effort (turns, tokens, time) a metric?
- Final scenario list.

## Rules for this project
1. **Experimental hygiene.**
   - Folder layout: this repo is `$HOME/p3/research`. Generated sites live in
     `$HOME/p3/apps/<scenario>_<workflow>_<run>/` with two-digit runs,
     e.g. `S1_A_01`.
   - San creates each site folder by hand. Each site is generated in a fresh
     Claude Code session opened inside its own empty site folder, started with:
     `claude --model claude-sonnet-5-5`
   - If a generation session asks to read anything outside its own site folder,
     San denies it.
   - Helper sessions (like this one) use Opus and never create, read, edit or
     list anything in `$HOME/p3/apps`.
   - Never put CLAUDE.md, README or any notes in `$HOME/p3` or `$HOME/p3/apps`,
     because those are parent folders of every site.
   - Metadata is NOT stored in site folders. It goes in this repo at
     `results/raw/<site>/metadata.json`, written by San, with: model ID, effort
     setting, Claude Code version, date, every prompt verbatim, number of
     turns/iterations.
2. **Safety.** Generated apps are untrusted and may be insecure. Run them only on
   localhost or in Docker, never deploy them, and use no real credentials or
   personal data.
3. **Ask San first** before any long or expensive run (token cost) and before
   installing heavy software.
4. **Honesty.** Be direct. If unsure, say so. Never invent results, references
   or numbers.
5. Respond in **English**. Keep the dated decisions log in `docs/decisions.md`.

## Repository layout
```
CLAUDE.md          this file
docs/decisions.md  dated decisions log
docs/plan.md       6-week plan
references/        background brief PDF and papers
workflows/         workflow definitions (A-E)
scenarios/         scenario definitions (S1-S6)
tools/             scanner configs and own check scripts
scans/             scanner outputs
results/raw/       raw per-site results (large files git-ignored)
results/tables/    aggregated tables
report/            final report
```
