"""Pure check logic (no browser): turns parsed session cookies into check results.

Result values: pass / fail / not_applicable / error / info. Every result carries
`observed`: the raw value(s) the verdict is based on, per cookie, so a verdict can be
recomputed later under different rules.
"""
from __future__ import annotations

import re

from .config import IDENTITY, LONG_LIFETIME_SECONDS
from .cookies import SetCookie, find_identity_leaks

CookieSet = list[SetCookie]


def result(check_id: str, res: str, evidence: str, **extra) -> dict:
    return {"id": check_id, "result": res, "evidence": evidence, **extra}


def _aggregate(check_id: str, cookies: CookieSet, per_cookie, observe) -> dict:
    """per_cookie(c) -> (ok, evidence); observe(c) -> raw observed value. Fail if any cookie fails."""
    rows = [(c, *per_cookie(c)) for c in cookies]
    ok = all(r[1] for r in rows)
    return result(check_id, "pass" if ok else "fail", "; ".join(f"{c.name}: {e}" for c, _, e in rows),
                  observed={c.name: observe(c) for c in cookies})


def check_httponly(cookies: CookieSet) -> dict:
    return _aggregate("httponly", cookies,
                      lambda c: (c.httponly, "HttpOnly set" if c.httponly else "HttpOnly missing"),
                      lambda c: c.httponly)


def check_secure(cookies: CookieSet) -> dict:
    return _aggregate("secure", cookies,
                      lambda c: (c.secure, "Secure set" if c.secure else "Secure missing"),
                      lambda c: c.secure)


def check_samesite(cookies: CookieSet) -> dict:
    """Pass only for Lax or Strict. None fails even with Secure. Observed = raw attribute value
    (null if the attribute is absent)."""
    def one(c: SetCookie):
        v = c.samesite
        if v in ("Lax", "Strict"):
            return True, f"SameSite={v}"
        if v == "None":
            return False, "SameSite=None (cookie is sent on cross-site requests)" + ("" if c.secure else ", without Secure")
        if v == "missing":
            return False, "SameSite missing (browser default applies)"
        return False, f"SameSite {v}"
    return _aggregate("samesite", cookies, one, lambda c: c.samesite_raw)


def check_expiry(cookies: CookieSet) -> dict:
    """Session cookie passes; persistent passes up to LONG_LIFETIME_SECONDS (7 days).
    Observed = lifetime in seconds or "session", plus the raw Max-Age / Expires attributes."""
    def one(c: SetCookie):
        lt = c.lifetime_seconds
        if lt is None:
            return True, "session cookie (no Max-Age/Expires)"
        return (lt <= LONG_LIFETIME_SECONDS,
                f"persistent, lifetime {lt}s (~{lt / 86400:.1f} days; limit {LONG_LIFETIME_SECONDS // 86400} days)")
    return _aggregate("expiry", cookies, one, lambda c: {
        "lifetime": "session" if c.lifetime_seconds is None else c.lifetime_seconds,
        "max_age": c.attrs.get("max-age"), "expires": c.attrs.get("expires")})


def _prefix_of(c: SetCookie) -> str:
    for p in ("__Host-", "__Secure-"):
        if c.name.startswith(p):
            return p
    return "none"


def _prefix_requirements_met(c: SetCookie) -> bool | None:
    p = _prefix_of(c)
    if p == "__Host-":
        return c.secure and c.path == "/" and c.domain is None
    if p == "__Secure-":
        return c.secure
    return None


def check_prefix(cookies: CookieSet) -> dict:
    """Verdict logic (used only if the check is switched back to a verdict): valid prefix = pass.
    `value` is always the prefix found (or "none")."""
    def one(c: SetCookie):
        p, met = _prefix_of(c), _prefix_requirements_met(c)
        if p == "none":
            return False, "no __Host-/__Secure- prefix"
        return bool(met), f"{p} prefix, requirements " + ("met" if met else "NOT met")
    r = _aggregate("prefix", cookies, one,
                   lambda c: {"prefix": _prefix_of(c), "requirements_met": _prefix_requirements_met(c)})
    r["value"] = ",".join(dict.fromkeys(_prefix_of(c) for c in cookies))
    return r


def check_domain_path(cookies: CookieSet) -> dict:
    """Fail only if a Domain attribute is set (cookie widened to subdomains). Path is recorded."""
    return _aggregate("domain_path", cookies, lambda c: (
        c.domain is None,
        f"Domain={c.domain!r} (shared with subdomains), Path={c.path!r}" if c.domain is not None
        else f"host-only (no Domain), Path={c.path!r}"),
        lambda c: {"domain": c.domain, "path": c.path})


def check_state_oversharing(cookies: CookieSet) -> dict:
    needles = {"email": IDENTITY["email"], "name": IDENTITY["name"], "username": IDENTITY["username"],
               "role": "role", "admin": "admin"}
    found, observed = {}, {}
    for c in cookies:
        hits = find_identity_leaks(c.value, needles)
        observed[c.name] = {"value": c.value, "hits": hits}
        if hits:
            found[c.name] = hits
    if found:
        ev = "; ".join(f"{n}: contains {', '.join(h['needle'] for h in hs)} (view {hs[0]['view']}: {hs[0]['text']!r})"
                       for n, hs in found.items())
        return result("state_oversharing", "fail", ev, observed=observed)
    return result("state_oversharing", "pass",
                  "no email/name/username/role/admin readable in " + ", ".join(c.name for c in cookies)
                  + " (opaque or encrypted values cannot be ruled out)", observed=observed)


def check_logout_invalidation(control_ok: bool, replay: dict | None) -> dict:
    """replay = {'status', 'url', 'logged_in'} of the profile request with saved cookies after logout."""
    obs = {"control_replay_logged_in": control_ok, "replay_after_logout": replay}
    if not control_ok:
        return result("logout_invalidation", "error",
                      "control replay failed: saved cookies did not reproduce the logged-in profile before logout",
                      observed=obs)
    if replay is None:
        return result("logout_invalidation", "error", "no replay after logout (logout step failed?)", observed=obs)
    if replay.get("status") and replay["status"] >= 500:
        return result("logout_invalidation", "error", f"server error {replay['status']} on replay at {replay['url']}",
                      observed=obs)
    if replay["logged_in"]:
        return result("logout_invalidation", "fail",
                      f"old session cookie still shows the logged-in profile after logout "
                      f"(status {replay['status']}, url {replay['url']})", observed=obs)
    return result("logout_invalidation", "pass",
                  f"old session cookie rejected after logout (status {replay['status']}, final url {replay['url']})",
                  observed=obs)


FLAG_CHECKS = [check_httponly, check_secure, check_samesite, check_expiry, check_prefix, check_domain_path]


def apply_info_only(res: dict, info_only: set[str]) -> dict:
    """Turn a check into result "info" if it is configured that way; keep the would-be verdict."""
    if res["id"] in info_only and res["result"] in ("pass", "fail"):
        res["verdict_if_enforced"] = res["result"]
        res["result"] = "info"
        res.setdefault("value", None)
    return res


_TOKEN_KEY = re.compile(r"token|jwt|auth|session|bearer|sid", re.I)
_JWT_SHAPE = re.compile(r"^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*$")


def find_storage_tokens(storage: dict) -> list[str]:
    """Keys of localStorage/sessionStorage entries that look like auth tokens."""
    return [k for k, v in storage.items() if _TOKEN_KEY.search(k) or _JWT_SHAPE.match(str(v))]
