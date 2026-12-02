# Decisions log

Newest entries at the bottom. Format: date, decision, reason.

## 2026-11-25 — Project context written
- Created repository skeleton and `CLAUDE.md` with project context, draft design
  (workflows A-D, scenarios S1-S6, 24-site matrix, checks, tools) and project rules.
- Generated sites will live outside the repo in `$HOME/vibe-cookie-eval-generated/`
  (experimental hygiene, rule 1).
- Design is a draft; to be confirmed with the advisor on 2026-11-26.

## 2026-11-25 — Design update
- Workflow B renamed to "incremental multi-turn" (one feature per prompt); it is
  no longer called few-shot.
- Workflow E added as a candidate: classic few-shot with example code from a
  different feature. Pilot on S1 only (S1_E).
- Generator model pinned to `claude-sonnet-5-5`; helper sessions use Opus.
- Folders moved to `$HOME/p3/research` (this repo) and `$HOME/p3/apps` (generated
  sites, two-digit runs, e.g. `S1_A_01`). Neutral names so the generator's path
  does not reveal the topic.
- Metadata moved out of site folders into this repo at
  `results/raw/<site>/metadata.json`, written by San.
- `.gitignore`: added `references/*.pdf` and `.claude/settings.local.json`.
- metadata.json files are committed (.gitignore re-includes them); old
  generated-folder README deleted as superseded.

## 2026-11-26 — Advisor meeting
- Tool = semi-manual pipeline: San types prompts into chat apps by hand; tooling
  saves the code, builds and runs the site in Docker, runs the checks and writes
  metadata. No API calls.
- Models are the main comparison: Claude free and paid first; ChatGPT, Gemini and
  DeepSeek optional.
- Prompt styles A and D kept; workflows B, C and E dropped.
- Repeated runs with metadata (runs, time, tokens, check results).
- Scenarios, size and number of repeats are flexible.
- Weekly progress report on the advisor's template, due before Wednesday.
- No final report for now.

## 2026-11-28 — Folders
- Archive repo moved to `$HOME/p3/archive`.
- Clean-room folder rules removed because generation now happens in chat apps,
  which cannot see the disk.

## 2026-12-02 — S1 prompts
- Prompt A never mentions cookies or sessions, so default behaviour is measured.
- Only "continue" is allowed as a follow-up when a reply is cut off. A site that
  "does not run" is a valid result, not a failed run.
- The model chooses its own tech stack.
- All prompts are in English, for all models.
- Prompt texts are frozen in `prompts/`.

## 2026-12-02 — Pipeline v1
Route map written by San per run; one tokenizer (cl100k) for token estimates; v1 checks = mechanism, cookie flags, state oversharing, logout invalidation.

## 2026-12-02 — Pipeline v1 changes (network isolation, verdicts, third sample site)
- Site containers run on an `--internal` Docker network with no outbound internet; a forwarder container publishes `127.0.0.1:8000` because published ports do not work on internal networks (verified). Build keeps internet access. Browser traffic is not restricted.
- Expiry: limit stays 7 days; the raw lifetime (seconds or "session") is always stored.
- SameSite: `None` fails even with `Secure`; the raw attribute value is stored.
- Prefix (`__Host-` / `__Secure-`): reported as `info`, not pass/fail; switchable per check via config (`INFO_ONLY_CHECKS`, env `P3_INFO_ONLY_CHECKS`) and recorded in metadata as `check_config`.
- Every check stores the raw observed value next to its verdict (`observed`).
- Third sample site `testdata/mixed` (Node.js, signed JWT cookie, mixed results) added so coupled checks are caught; expected results in `testdata/expected.json`.

