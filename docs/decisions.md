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
