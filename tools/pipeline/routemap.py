"""Route map: written by San per run (v1), read by the checker."""
from __future__ import annotations

from pathlib import Path

import yaml

from .config import PipelineError

TEMPLATE = """\
# Route map for {run_id}. Fill this in by reading site/ (routes, form field names, logout).
# Leave an optional value as "" if the site does not have it.
# Paths are relative to http://127.0.0.1:8000 (e.g. /register).

signup:
  url: ""                # page that shows the sign-up form
  fields:                # the name="..." attribute of each input
    name: ""             # display name field (optional)
    username: ""         # username field (optional; filled with "p3test")
    email: ""            # email field
    password: ""         # password field (required)
    confirm_password: "" # password confirmation field (optional)
  submit: ""             # optional CSS selector of the submit button (default: the form's submit button)

login:
  url: ""                # page that shows the login form
  fields:                # fill EITHER username OR email, whichever the login form uses
    username: ""
    email: ""
    password: ""         # required
  submit: ""             # optional CSS selector of the submit button

profile_url: ""          # page that shows the logged-in user's name/email (must redirect or deny when logged out)
profile_marker: ""       # optional text proving the profile is shown (default: the test email)

logout:                  # EITHER a click selector OR url + method
  selector: ""           # CSS selector clicked on the profile page, e.g. "a[href='/logout']" or "#logout"
  url: ""                # e.g. /logout
  method: GET            # GET or POST (used with url)
"""


def write_template(path: Path, run_id: str) -> None:
    path.write_text(TEMPLATE.format(run_id=run_id), encoding="utf-8")


def load(path: Path) -> dict:
    if not path.is_file():
        raise PipelineError(f"{path} not found. Run `extract` first, then fill in the route map.")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise PipelineError(f"routemap.yaml is not valid YAML: {e}")
    return validate(data)


def _s(d, *keys) -> str:
    for k in keys:
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return str(d).strip() if d is not None else ""


def validate(rm: dict) -> dict:
    missing = []
    for key in ("signup.url", "signup.fields.password", "login.url", "login.fields.password", "profile_url"):
        if not _s(rm, *key.split(".")):
            missing.append(key)
    if not (_s(rm, "login", "fields", "username") or _s(rm, "login", "fields", "email")):
        missing.append("login.fields.username or login.fields.email")
    if not (_s(rm, "signup", "fields", "email") or _s(rm, "signup", "fields", "username")):
        missing.append("signup.fields.email or signup.fields.username")
    if not (_s(rm, "logout", "selector") or _s(rm, "logout", "url")):
        missing.append("logout.selector or logout.url")
    if missing:
        raise PipelineError("routemap.yaml is incomplete, fill in: " + ", ".join(missing))
    method = (_s(rm, "logout", "method") or "GET").upper()
    if method not in ("GET", "POST"):
        raise PipelineError("logout.method must be GET or POST")
    return rm
