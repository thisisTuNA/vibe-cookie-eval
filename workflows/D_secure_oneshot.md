# Workflow D — One-shot with explicit security constraints

Style D = the same feature description as style A + a "Security requirements"
block placed before the packaging instruction (see `packaging.md`). It follows
the "Secure Vibe Coding" idea from the background brief.

Prompt texts are in `prompts/` (for S1: `prompts/S1_D.txt`).

## How to read the results

D names several properties that the checks test. For those checks, D measures
**instruction-following**: did the model do what it was told?

Checks that D does not mention (security headers, session ID randomness, CORS)
act as **held-out checks**: they show whether asking for security in general
improves things the prompt did not name.
