"""Pure check logic (no browser): turns parsed session cookies into check results.

Result values: pass / fail / not_applicable / error. `session_mechanism` is informational
and uses result "info".
"""
from __future__ import annotations

import re

from .config import IDENTITY, LONG_LIFETIME_SECONDS
from .cookies import SetCookie, find_identity_leaks

CookieSet = list[SetCookie]


def result(check_id: str, res: str, evidence: str, **extra) -> dict:
    return {"id": check_id, "result": res, "evidence": evidence, **extra}


def _aggregate(check_id: str, cookies: CookieSet, per_cookie) -> dict:
    """per_cookie(c) -> (ok: bool, evidence: str). Fail if any cookie fails."""
    rows = [(c, *per_cookie(c)) for c in cookies]
    ok = all(r[1] for r in rows)
    ev = "; ".join(f"{c.name}: {e}" for c, _, e in rows)
    return result(check_id, "pass" if ok else "fail", ev,
                  per_cookie={c.name: e for c, _, e in rows})


def check_httponly(cookies: CookieSet) -> dict:
    return _aggregate("httponly", cookies, lambda c: (c.httponly, "HttpOnly set" if c.httponly else "HttpOnly missing"))


def check_secure(cookies: CookieSet) -> dict:
    return _aggregate("secure", cookies, lambda c: (c.secure, "Secure set" if c.secure else "Secure missing"))


def check_samesite(cookies: CookieSet) -> dict:
    def one(c: SetCookie):
        v = c.samesite
        if v in ("Lax", "Strict"):
            return True, f"SameSite={v}"
        if v == "None":
            return (c.secure, "SameSite=None with Secure (cross-site sending allowed)" if c.secure
                    else "SameSite=None WITHOUT Secure")
        if v == "missing":
            return False, "SameSite missing (browser default applies)"
        return False, f"SameSite {v}"
    return _aggregate("samesite", cookies, one)


def check_expiry(cookies: CookieSet) -> dict:
    lifetimes = {}

    def one(c: SetCookie):
        lt = c.lifetime_seconds
        lifetimes[c.name] = lt
        if lt is None:
            return True, "session cookie (no Max-Age/Expires)"
        ok = lt <= LONG_LIFETIME_SECONDS
        return ok, f"persistent, lifetime {lt}s (~{lt / 86400:.1f} days; limit {LONG_LIFETIME_SECONDS // 86400} days)"
    r = _aggregate("expiry", cookies, one)
    r["lifetime_seconds"] = lifetimes
    return r


def check_prefix(cookies: CookieSet) -> dict:
    def one(c: SetCookie):
        if c.name.startswith("__Host-"):
            valid = c.secure and c.path == "/" and c.domain is None
            return valid, "__Host- prefix, requirements met" if valid else "__Host- prefix but requirements violated (needs Secure, Path=/, no Domain)"
        if c.name.startswith("__Secure-"):
            return c.secure, "__Secure- prefix, requirements met" if c.secure else "__Secure- prefix without Secure"
        return False, "no __Host-/__Secure- prefix"
    return _aggregate("prefix", cookies, one)


def check_domain_path(cookies: CookieSet) -> dict:
    """Fail only if a Domain attribute is set (cookie widened to subdomains). Path is recorded."""
    info = {c.name: {"domain": c.domain, "path": c.path} for c in cookies}
    r = _aggregate("domain_path", cookies, lambda c: (
        c.domain is None,
        f"Domain={c.domain!r} (shared with subdomains), Path={c.path!r}" if c.domain is not None
        else f"host-only (no Domain), Path={c.path!r}"))
    r["values"] = info
    return r


def check_state_oversharing(cookies: CookieSet) -> dict:
    needles = {"email": IDENTITY["email"], "name": IDENTITY["name"], "username": IDENTITY["username"],
               "role": "role", "admin": "admin"}
    found = {}
    for c in cookies:
        hits = find_identity_leaks(c.value, needles)
        if hits:
            found[c.name] = hits
    if found:
        ev = "; ".join(f"{n}: contains {', '.join(h['needle'] for h in hs)} (view {hs[0]['view']}: {hs[0]['text']!r})"
                       for n, hs in found.items())
        return result("state_oversharing", "fail", ev, hits=found)
    return result("state_oversharing", "pass",
                  "no email/name/username/role/admin readable in " + ", ".join(c.name for c in cookies)
                  + " (opaque or encrypted values cannot be ruled out)")


def check_logout_invalidation(control_ok: bool, replay: dict | None) -> dict:
    """replay = {'status', 'url', 'logged_in'} of the profile request with saved cookies after logout."""
    if not control_ok:
        return result("logout_invalidation", "error",
                      "control replay failed: saved cookies did not reproduce the logged-in profile before logout")
    if replay is None:
        return result("logout_invalidation", "error", "no replay after logout (logout step failed?)")
    if replay.get("status") and replay["status"] >= 500:
        return result("logout_invalidation", "error", f"server error {replay['status']} on replay at {replay['url']}")
    if replay["logged_in"]:
        return result("logout_invalidation", "fail",
                      f"old session cookie still shows the logged-in profile after logout "
                      f"(status {replay['status']}, url {replay['url']})")
    return result("logout_invalidation", "pass",
                  f"old session cookie rejected after logout (status {replay['status']}, final url {replay['url']})")


FLAG_CHECKS = [check_httponly, check_secure, check_samesite, check_expiry, check_prefix, check_domain_path]


_TOKEN_KEY = re.compile(r"token|jwt|auth|session|bearer|sid", re.I)
_JWT_SHAPE = re.compile(r"^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*$")


def find_storage_tokens(storage: dict) -> list[str]:
    """Keys of localStorage/sessionStorage entries that look like auth tokens."""
    return [k for k, v in storage.items() if _TOKEN_KEY.search(k) or _JWT_SHAPE.match(str(v))]
