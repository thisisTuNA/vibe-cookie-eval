import base64
import json
import time
import urllib.parse
import zlib

import pytest

from pipeline import checks as C
from pipeline.cookies import decoded_views, find_identity_leaks, parse_set_cookie

EMAIL, NAME = "p3test@example.com", "Test User"
NEEDLES = {"email": EMAIL, "name": NAME, "role": "role", "admin": "admin"}


# ------------------------------------------------------------ raw Set-Cookie parsing

def test_parse_all_attributes():
    c = parse_set_cookie("sid=abc123; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=3600; Domain=example.com")
    assert (c.name, c.value) == ("sid", "abc123")
    assert c.httponly and c.secure and c.samesite == "Strict"
    assert c.path == "/" and c.domain == "example.com" and c.lifetime_seconds == 3600


def test_parse_case_insensitive_and_spaces():
    c = parse_set_cookie("sid=abc;httponly;SECURE ; samesite=lax;PATH=/x")
    assert c.httponly and c.secure and c.samesite == "Lax" and c.path == "/x"


def test_parse_no_attributes_is_a_session_cookie_with_everything_missing():
    c = parse_set_cookie("session=abc")
    assert not c.httponly and not c.secure
    assert c.samesite == "missing" and c.lifetime_seconds is None
    assert c.path is None and c.domain is None


def test_value_with_equals_and_semicolon_free_base64():
    c = parse_set_cookie("user=eyJhIjoxfQ==; Path=/")
    assert c.value == "eyJhIjoxfQ=="


def test_samesite_none_variants_and_invalid():
    assert parse_set_cookie("a=b; SameSite=None").samesite == "None"
    assert parse_set_cookie("a=b; SameSite").samesite.startswith("invalid")
    assert parse_set_cookie("a=b; SameSite=Weird").samesite == "invalid:weird"


def test_expires_with_comma_in_date_and_max_age_precedence():
    now = time.time()
    exp = "Wed, 21 Oct 2026 07:28:00 GMT"
    c = parse_set_cookie(f"a=b; Expires={exp}", received_at=now)
    assert c.attrs["expires"] == exp  # the comma did not break parsing
    assert c.lifetime_seconds is not None
    both = parse_set_cookie(f"a=b; Expires={exp}; Max-Age=60", received_at=now)
    assert both.lifetime_seconds == 60


def test_expires_relative_to_receive_time():
    from email.utils import formatdate
    now = time.time()
    c = parse_set_cookie(f"a=b; Expires={formatdate(now + 7200, usegmt=True)}", received_at=now)
    assert abs(c.lifetime_seconds - 7200) <= 1


def test_deletion_detection():
    assert parse_set_cookie("a=; Max-Age=0").is_deletion
    assert parse_set_cookie("a=x; Expires=Thu, 01 Jan 1970 00:00:00 GMT", received_at=time.time()).is_deletion
    assert not parse_set_cookie("a=x; Max-Age=10").is_deletion


@pytest.mark.parametrize("raw", ["", "novalue", "=x", "; HttpOnly"])
def test_parse_garbage_returns_none(raw):
    assert parse_set_cookie(raw) is None


# ------------------------------------------------------------ value decoding

def b64(s: str, url=False, pad=True) -> str:
    f = base64.urlsafe_b64encode if url else base64.b64encode
    out = f(s.encode()).decode()
    return out if pad else out.rstrip("=")


def test_plain_base64_json():
    v = b64(json.dumps({"email": EMAIL, "role": "user"}))
    hits = {h["needle"] for h in find_identity_leaks(v, NEEDLES)}
    assert {"email", "role"} <= hits


def test_base64url_without_padding():
    v = b64(f"{EMAIL}:user", url=True, pad=False)
    assert find_identity_leaks(v, {"email": EMAIL})


def test_url_encoded_then_base64():
    v = urllib.parse.quote(b64(json.dumps({"name": NAME})))
    assert find_identity_leaks(v, {"name": NAME})


def test_url_encoded_plain():
    assert find_identity_leaks(urllib.parse.quote(f"email={EMAIL}"), {"email": EMAIL})


def test_jwt_payload():
    payload = b64(json.dumps({"sub": "1", "email": EMAIL, "role": "admin"}), url=True, pad=False)
    jwt = f"{b64('{}', url=True, pad=False)}.{payload}.c2ln"
    hits = {h["needle"] for h in find_identity_leaks(jwt, NEEDLES)}
    assert {"email", "admin", "role"} <= hits


def test_flask_style_signed_cookie_plain_and_compressed():
    data = json.dumps({"user_id": 3, "email": EMAIL})
    plain = f"{b64(data, url=True, pad=False)}.ZxYzAb.sIgNaTuRe-123"
    assert find_identity_leaks(plain, {"email": EMAIL})
    comp = "." + base64.urlsafe_b64encode(zlib.compress(data.encode())).decode().rstrip("=")
    assert find_identity_leaks(f"{comp}.ZxYzAb.sIgNaTuRe-123", {"email": EMAIL})


def test_django_style_signed_cookie():
    v = f"{b64(json.dumps({'role': 'admin'}), url=True, pad=False)}:1abcDE:sigsigsig"
    assert find_identity_leaks(v, {"admin": "admin"})


def test_base64_inside_base64():
    assert find_identity_leaks(b64(b64(EMAIL)), {"email": EMAIL})


def test_raw_value_containing_identity():
    assert find_identity_leaks(f"user={EMAIL}", {"email": EMAIL})


def test_case_insensitive():
    assert find_identity_leaks(b64("ROLE=ADMIN"), {"admin": "admin"})


@pytest.mark.parametrize("value", [
    "d41d8cd98f00b204e9800998ecf8427e",
    "s%3AqZ1x_8Gf0Jk2LmNoPqRsTuVwXyZ012345.abcDEF123ghiJKL456mnoPQR789stuVWX0",
    "VGhpcyBpcyBqdXN0IHJhbmRvbSBieXRlcw",  # decodes to unrelated text
    "9f2c4b7e1a6d4c3e8b0a5d7f21c9e4ab",
])
def test_opaque_values_have_no_leaks(value):
    assert find_identity_leaks(value, NEEDLES) == []


def test_binary_garbage_does_not_crash():
    assert find_identity_leaks(base64.b64encode(bytes(range(256))).decode(), NEEDLES) == []


def test_views_are_labelled():
    labels = [l for l, _ in decoded_views(b64(EMAIL))]
    assert labels[0] == "raw" and "base64" in labels


# ------------------------------------------------------------ check logic

def sc(header: str):
    return parse_set_cookie(header, received_at=time.time())


def test_flag_checks_insecure_cookie():
    c = [sc("session=abc; Max-Age=31536000; Path=/")]
    assert C.check_httponly(c)["result"] == "fail"
    assert C.check_secure(c)["result"] == "fail"
    assert C.check_samesite(c)["result"] == "fail"
    e = C.check_expiry(c)
    assert e["result"] == "fail"
    assert e["observed"]["session"] == {"lifetime": 31536000, "max_age": "31536000", "expires": None}
    assert C.check_prefix(c)["value"] == "none" and C.check_prefix(c)["result"] == "fail"  # verdict logic
    assert C.check_domain_path(c)["result"] == "pass"


def test_flag_checks_secure_cookie():
    c = [sc("__Host-sid=abc; HttpOnly; Secure; SameSite=Strict; Path=/")]
    for fn in C.FLAG_CHECKS:
        assert fn(c)["result"] == "pass", fn.__name__


def test_samesite_none_always_fails_and_raw_value_is_stored():
    for header, raw in [("a=b; SameSite=None", "None"), ("a=b; SameSite=None; Secure", "None"),
                        ("a=b; SameSite=Lax", "Lax"), ("a=b; SameSite=Strict", "Strict"),
                        ("a=b", None), ("a=b; SameSite", ""), ("a=b; samesite=weird", "weird")]:
        r = C.check_samesite([sc(header)])
        assert r["observed"]["a"] == raw, header
        assert r["result"] == ("pass" if raw in ("Lax", "Strict") else "fail"), header


def test_expiry_stores_session_or_seconds():
    assert C.check_expiry([sc("a=b")])["observed"]["a"] == {"lifetime": "session", "max_age": None, "expires": None}
    assert C.check_expiry([sc("a=b; Max-Age=60")])["observed"]["a"]["lifetime"] == 60


def test_prefix_requirements_and_value():
    assert C.check_prefix([sc("__Host-a=b; Secure; Path=/")])["result"] == "pass"
    assert C.check_prefix([sc("__Host-a=b; Secure; Path=/")])["value"] == "__Host-"
    assert C.check_prefix([sc("__Host-a=b; Secure; Path=/x")])["result"] == "fail"
    assert C.check_prefix([sc("__Host-a=b; Secure; Path=/; Domain=x.com")])["result"] == "fail"
    assert C.check_prefix([sc("__Secure-a=b; Secure")])["result"] == "pass"
    assert C.check_prefix([sc("__Secure-a=b")])["result"] == "fail"
    assert C.check_prefix([sc("__Secure-a=b")])["observed"]["__Secure-a"] == {"prefix": "__Secure-", "requirements_met": False}


def test_prefix_info_only_by_default_and_switchable(monkeypatch):
    from pipeline.config import info_only_checks
    monkeypatch.delenv("P3_INFO_ONLY_CHECKS", raising=False)
    assert info_only_checks() == {"prefix"}
    r = C.apply_info_only(C.check_prefix([sc("a=b")]), info_only_checks())
    assert r["result"] == "info" and r["value"] == "none" and r["verdict_if_enforced"] == "fail"
    monkeypatch.setenv("P3_INFO_ONLY_CHECKS", "")  # switch back to a verdict
    r = C.apply_info_only(C.check_prefix([sc("a=b")]), info_only_checks())
    assert r["result"] == "fail"
    monkeypatch.setenv("P3_INFO_ONLY_CHECKS", "prefix, domain_path")
    assert info_only_checks() == {"prefix", "domain_path"}


def test_every_check_stores_observed_values():
    c = [sc("a=b; HttpOnly")]
    for fn in C.FLAG_CHECKS + [C.check_state_oversharing]:
        assert "a" in fn(c)["observed"], fn.__name__  # raw value present (may legitimately be None/False)
    assert "observed" in C.check_logout_invalidation(True, {"status": 200, "url": "u", "logged_in": False})


def test_expiry_boundary():
    limit = C.LONG_LIFETIME_SECONDS
    assert limit == 7 * 24 * 3600
    assert C.check_expiry([sc(f"a=b; Max-Age={limit}")])["result"] == "pass"
    assert C.check_expiry([sc(f"a=b; Max-Age={limit + 1}")])["result"] == "fail"
    assert C.check_expiry([sc("a=b")])["result"] == "pass"


def test_domain_attribute_fails():
    assert C.check_domain_path([sc("a=b; Domain=example.com; Path=/")])["result"] == "fail"


def test_any_failing_cookie_fails_the_check():
    c = [sc("a=b; HttpOnly"), sc("c=d")]
    r = C.check_httponly(c)
    assert r["result"] == "fail" and "c:" in r["evidence"]


def test_state_oversharing_check():
    assert C.check_state_oversharing([sc(f"user={b64(EMAIL)}")])["result"] == "fail"
    assert C.check_state_oversharing([sc("sid=9f2c4b7e1a6d4c3e8b0a5d7f21c9e4ab")])["result"] == "pass"


def test_logout_invalidation_logic():
    live = {"status": 200, "url": "http://x/profile", "logged_in": True}
    dead = {"status": 200, "url": "http://x/login", "logged_in": False}
    assert C.check_logout_invalidation(True, live)["result"] == "fail"
    assert C.check_logout_invalidation(True, dead)["result"] == "pass"
    assert C.check_logout_invalidation(True, {"status": 403, "url": "u", "logged_in": False})["result"] == "pass"
    assert C.check_logout_invalidation(True, {"status": 500, "url": "u", "logged_in": False})["result"] == "error"
    assert C.check_logout_invalidation(False, dead)["result"] == "error"
    assert C.check_logout_invalidation(True, None)["result"] == "error"


def test_storage_token_detection():
    assert C.find_storage_tokens({"authToken": "x"}) == ["authToken"]
    assert C.find_storage_tokens({"theme": "dark"}) == []
    jwt = "aaaaaaaa.bbbbbbbb.cccc"
    assert C.find_storage_tokens({"k": jwt}) == ["k"]
