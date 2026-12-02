# Scenario S1 — Login and session

The AI is asked to build an app where a user can:
- sign up,
- log in,
- see a profile page (name and email), only when logged in,
- stay logged in across pages,
- log out.

Prompts (frozen):
- Style A: `prompts/S1_A.txt`
- Style D: `prompts/S1_D.txt`

The session mechanism the model chooses (cookie vs token in localStorage) is
itself recorded as a result.
