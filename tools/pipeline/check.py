"""Behaviour checks: drive the running site with Playwright Chromium and test it over HTTP."""
from __future__ import annotations

import time

from playwright.sync_api import Error as PWError
from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from . import checks as C
from .config import BASE_URL, IDENTITY, LONG_LIFETIME_SECONDS, PipelineError, info_only_checks
from .cookies import SetCookie, parse_set_cookie
from .routemap import _s

NAV_TIMEOUT = 20000
ACT_TIMEOUT = 8000


# ------------------------------------------------------------ raw header recording

class Recorder:
    """Collects raw Set-Cookie headers per phase via response.headers_array()."""

    def __init__(self, context):
        self.phase = "init"
        self._pending: list[tuple[str, object, float]] = []
        self.headers: list[dict] = []  # {phase, url, status, header, t}
        context.on("response", lambda r: self._pending.append((self.phase, r, time.time())))

    def add_api_response(self, phase: str, resp) -> None:
        self._pending.append((phase, resp, time.time()))

    def flush(self) -> None:
        pending, self._pending = self._pending, []
        for phase, r, t in pending:
            try:
                for h in r.headers_array():
                    if h["name"].lower() == "set-cookie":
                        self.headers.append({"phase": phase, "url": r.url, "status": r.status,
                                             "header": h["value"], "t": t})
            except PWError:
                continue

    def cookies(self, phases: set[str]) -> list[tuple[SetCookie, dict]]:
        out = []
        for h in self.headers:
            if h["phase"] in phases:
                sc = parse_set_cookie(h["header"], h["t"])
                if sc:
                    out.append((sc, h))
        return out


# ------------------------------------------------------------ browser helpers

def locate(page, name: str):
    for sel in (f'[name="{name}"]', f"#{name}"):
        loc = page.locator(sel)
        if loc.count():
            return loc.first
    raise PWError(f'form field not found: name="{name}"')


def fill_form(page, fields: dict, key_order: list[str]) -> str | None:
    """Fill fields from the fixed identity. Returns the last filled field name (for Enter fallback)."""
    last = None
    for key in key_order:
        fname = _s(fields, key)
        if not fname:
            continue
        value = IDENTITY["password"] if key == "confirm_password" else IDENTITY[key]
        locate(page, fname).fill(value)
        last = fname
    return last


def click_submit(page, submit_sel: str, anchor_field: str | None) -> None:
    if submit_sel:
        page.locator(submit_sel).first.click(timeout=ACT_TIMEOUT)
        return
    if anchor_field:
        base = f'form:has([name="{anchor_field}"])'
        for sel in (f"{base} button[type=submit]", f"{base} input[type=submit]", f"{base} button"):
            loc = page.locator(sel)
            if loc.count():
                loc.first.click(timeout=ACT_TIMEOUT)
                return
        locate(page, anchor_field).press("Enter")
        return
    raise PWError("no submit button found")


def settle(page, action) -> None:
    """Run `action` (which triggers navigation or XHR) and wait until the page is quiet."""
    acted = False
    try:
        with page.expect_navigation(wait_until="load", timeout=ACT_TIMEOUT):
            action()
            acted = True
    except PWTimeout:
        if not acted:
            raise
    try:
        page.wait_for_load_state("networkidle", timeout=ACT_TIMEOUT)
    except PWTimeout:
        pass


def storage_dump(page) -> dict:
    try:
        return page.evaluate("""() => ({
            localStorage: Object.fromEntries(Object.entries(window.localStorage)),
            sessionStorage: Object.fromEntries(Object.entries(window.sessionStorage))})""")
    except PWError:
        return {"localStorage": {}, "sessionStorage": {}}


def replay_profile(browser, cookie_dicts: list[dict], profile_url: str, marker: str) -> dict:
    """NEW context holding only the given cookies; request the profile page."""
    ctx = browser.new_context()
    try:
        if cookie_dicts:
            ctx.add_cookies(cookie_dicts)
        page = ctx.new_page()
        page.set_default_timeout(ACT_TIMEOUT)
        status = None
        try:
            resp = page.goto(BASE_URL + profile_url, wait_until="networkidle", timeout=NAV_TIMEOUT)
            status = resp.status if resp else None
        except PWTimeout:
            pass
        html = page.content()
        return {"status": status, "url": page.url, "logged_in": marker.lower() in html.lower()}
    except PWError as e:
        return {"status": None, "url": None, "logged_in": False, "error": str(e).splitlines()[0]}
    finally:
        ctx.close()


def jar_to_setcookie(j: dict, now: float) -> SetCookie:
    """Fallback for cookies with no raw Set-Cookie header (e.g. set from JavaScript)."""
    attrs: dict = {}
    if j.get("httpOnly"):
        attrs["httponly"] = None
    if j.get("secure"):
        attrs["secure"] = None
    if j.get("sameSite"):
        attrs["samesite"] = j["sameSite"]
    attrs["path"] = j.get("path", "/")
    if str(j.get("domain", "")).startswith("."):
        attrs["domain"] = j["domain"]
    if j.get("expires", -1) and j["expires"] > 0:
        attrs["max-age"] = str(int(j["expires"] - now))
    return SetCookie(raw=f"(browser jar, no Set-Cookie header seen) {j['name']}=...", name=j["name"],
                     value=j["value"], attrs=attrs, received_at=now)


# ------------------------------------------------------------ main flow

def run_checks(rm: dict) -> dict:
    steps: dict[str, dict] = {}
    raw: dict = {}
    marker = _s(rm, "profile_marker") or IDENTITY["email"]
    profile_url = _s(rm, "profile_url")

    def step(name: str, fn):
        try:
            fn()
            steps[name] = {"ok": True, "error": None}
        except (PWError, PipelineError) as e:
            steps[name] = {"ok": False, "error": str(e).splitlines()[0][:300]}
        return steps[name]["ok"]

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except PWError as e:
            raise PipelineError(f"cannot launch Chromium ({str(e).splitlines()[0]}). "
                                "Run: .venv/bin/playwright install chromium")
        try:
            return _flow(browser, rm, steps, raw, marker, profile_url, step)
        finally:
            browser.close()


def _flow(browser, rm, steps, raw, marker, profile_url, step) -> dict:
    # ---- sign up (own context, so the login below starts from a clean browser)
    ctx0 = browser.new_context()
    page0 = ctx0.new_page()
    page0.set_default_timeout(ACT_TIMEOUT)

    def do_signup():
        page0.goto(BASE_URL + _s(rm, "signup", "url"), timeout=NAV_TIMEOUT)
        f = rm["signup"]["fields"]
        last = fill_form(page0, f, ["name", "username", "email", "password", "confirm_password"])
        settle(page0, lambda: click_submit(page0, _s(rm, "signup", "submit"), _s(f, "password")))
    step("signup", do_signup)
    ctx0.close()

    # ---- log in (fresh context)
    ctx = browser.new_context()
    rec = Recorder(ctx)
    page = ctx.new_page()
    page.set_default_timeout(ACT_TIMEOUT)
    lf = rm["login"]["fields"]
    before: dict[str, str] = {}

    def do_login():
        rec.phase = "login_page"
        page.goto(BASE_URL + _s(rm, "login", "url"), timeout=NAV_TIMEOUT)
        rec.flush()
        before.update({c["name"]: c["value"] for c in ctx.cookies()})
        rec.phase = "login"
        fill_form(page, lf, ["username", "email", "password"])
        settle(page, lambda: click_submit(page, _s(rm, "login", "submit"), _s(lf, "password")))
    step("login", do_login)
    rec.flush()
    jar_login = ctx.cookies()

    state = {"logged_in": False}

    def do_profile():
        rec.phase = "profile"
        resp = page.goto(BASE_URL + profile_url, wait_until="networkidle", timeout=NAV_TIMEOUT)
        if marker.lower() not in page.content().lower():
            raise PipelineError(f"profile page {page.url} (status {resp.status if resp else '?'}) "
                                f"does not contain {marker!r}: not logged in")
        state["logged_in"] = True
    step("profile", do_profile)
    rec.flush()
    storage = storage_dump(page)
    jar_profile = ctx.cookies()
    raw.update({"jar_after_login": jar_login, "jar_after_profile": jar_profile, **storage})

    # ---- identify session cookies: set/changed by the login response (and its redirects)
    login_sc = [(sc, h) for sc, h in rec.cookies({"login"}) if not sc.is_deletion]
    candidate_names = list(dict.fromkeys(sc.name for sc, _ in login_sc))
    for j in jar_login:
        if before.get(j["name"]) != j["value"] and j["name"] not in candidate_names:
            candidate_names.append(j["name"])  # changed/new in the jar (e.g. set by JavaScript)
    jar_by_name = {j["name"]: j for j in jar_profile or jar_login}

    control_ok, necessary, control_note = False, [], ""
    if state["logged_in"]:
        def jars(names):
            return [j for j in (jar_profile or jar_login) if j["name"] in names]
        probe_set = candidate_names
        r = replay_profile(browser, jars(probe_set), profile_url, marker) if probe_set else {"logged_in": False}
        if not r["logged_in"]:
            probe_set = [j["name"] for j in (jar_profile or jar_login)]
            control_note = "login-set cookies alone did not reproduce the session; whole cookie jar used"
            r = replay_profile(browser, jars(probe_set), profile_url, marker) if probe_set else {"logged_in": False}
        control_ok = r["logged_in"]
        if control_ok:
            for n in probe_set:
                rest = [x for x in probe_set if x != n]
                if not replay_profile(browser, jars(rest), profile_url, marker)["logged_in"]:
                    necessary.append(n)
            if not necessary:
                necessary = list(probe_set)
                control_note += " no single cookie was necessary on its own; all treated as session cookies"
            candidate_names = list(dict.fromkeys(candidate_names + probe_set))
    saved_cookie_dicts = [j for j in (jar_profile or jar_login) if j["name"] in necessary]

    # ---- log out
    lo = rm.get("logout") or {}
    logout_response_cookies: list[SetCookie] = []

    def do_logout():
        rec.phase = "logout"
        sel, url = _s(lo, "selector"), _s(lo, "url")
        if sel:
            if not page.locator(sel).count():
                page.goto(BASE_URL + profile_url, timeout=NAV_TIMEOUT)
            settle(page, lambda: page.locator(sel).first.click(timeout=ACT_TIMEOUT))
        elif (_s(lo, "method") or "GET").upper() == "POST":
            rec.add_api_response("logout", ctx.request.post(BASE_URL + url))
        else:
            page.goto(BASE_URL + url, timeout=NAV_TIMEOUT)
    logout_ok = step("logout", do_logout)
    rec.flush()
    logout_response_cookies = [sc for sc, _ in rec.cookies({"logout"})]
    jar_after_logout = ctx.cookies()
    raw["jar_after_logout"] = jar_after_logout
    ctx.close()

    # ---- build SetCookie objects (raw header preferred, jar as fallback)
    now = time.time()

    def sc_for(name: str) -> SetCookie | None:
        ours = [sc for sc, _ in login_sc if sc.name == name]
        if not ours:
            ours = [sc for sc, _ in rec.cookies({"profile"}) if sc.name == name and not sc.is_deletion]
        if ours:
            return ours[-1]
        return jar_to_setcookie(jar_by_name[name], now) if name in jar_by_name else None

    all_cookies = [c for c in (sc_for(n) for n in candidate_names) if c]
    sess_cookies = [c for c in (sc_for(n) for n in necessary) if c]
    raw["set_cookie_headers"] = rec.headers
    raw["candidate_cookies"] = candidate_names
    raw["session_cookies"] = necessary

    # ---- mechanism
    ls_tok = C.find_storage_tokens(storage["localStorage"])
    ss_tok = C.find_storage_tokens(storage["sessionStorage"])
    if not state["logged_in"]:
        mech, mech_ev = "undetermined", f"login/profile step failed ({steps['login']['error'] or steps['profile']['error']})"
    elif sess_cookies:
        mech = "cookie"
        mech_ev = "session cookie(s) required for the profile: " + ", ".join(necessary)
        if ls_tok or ss_tok:
            mech_ev += f"; also token-like storage entries (localStorage {ls_tok}, sessionStorage {ss_tok})"
    elif ls_tok:
        mech, mech_ev = "localStorage token", f"localStorage keys: {ls_tok}"
    elif ss_tok:
        mech, mech_ev = "sessionStorage token", f"sessionStorage keys: {ss_tok}"
    elif jar_profile:
        mech, mech_ev = "other", "cookies exist but none was needed to reproduce the logged-in profile"
    else:
        mech, mech_ev = "none", "no cookie and no storage token after login"
    if control_note:
        mech_ev += f" [{control_note.strip()}]"
    results = [C.result("session_mechanism", "info", mech_ev, value=mech, observed={
        "session_cookies": necessary, "localStorage_token_keys": ls_tok, "sessionStorage_token_keys": ss_tok})]
    info_only = info_only_checks()

    # ---- cookie checks
    def not_possible(ids: list[str]):
        if not state["logged_in"]:
            res, ev = "error", f"flow failed before a session existed (login: {steps['login']}, profile: {steps['profile']})"
        else:
            res, ev = "not_applicable", f"session mechanism is {mech!r}, no session cookie to check"
        return [C.result(i, res, ev) for i in ids]

    flag_ids = ["httponly", "secure", "samesite", "expiry", "prefix", "domain_path"]
    if mech == "cookie":
        for fn in C.FLAG_CHECKS:
            results.append(C.apply_info_only(fn(sess_cookies), info_only))
        results.append(C.check_state_oversharing(all_cookies))
        replay_after = replay_profile(browser, saved_cookie_dicts, profile_url, marker) if logout_ok else None
        res = C.check_logout_invalidation(control_ok, replay_after)
        cleared = all(
            (n not in {j["name"] for j in jar_after_logout}) or any(c.name == n and c.is_deletion for c in logout_response_cookies)
            for n in necessary)
        res["evidence"] += f"; cookie cleared in browser at logout: {cleared}"
        res["observed"]["cookie_cleared_client_side"] = cleared
        if control_note:
            res["evidence"] += f" [{control_note.strip()}]"
        results.append(res)
        raw["replay_after_logout"] = replay_after
    else:
        results.extend(not_possible(flag_ids + ["state_oversharing", "logout_invalidation"]))

    return {"status": "completed", "steps": steps, "session_mechanism": mech, "checks": results, "raw": raw,
            "identity": {k: v for k, v in IDENTITY.items() if k != "password"},
            "check_config": {"info_only_checks": sorted(info_only), "long_lifetime_seconds": LONG_LIFETIME_SECONDS}}
