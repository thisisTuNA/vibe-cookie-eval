"""Raw Set-Cookie parsing and cookie-value decoding."""
from __future__ import annotations

import base64
import binascii
import re
import time
import urllib.parse
import zlib
from dataclasses import dataclass, field


@dataclass
class SetCookie:
    raw: str
    name: str
    value: str
    attrs: dict[str, str | None] = field(default_factory=dict)  # lower-case attr -> value/None
    received_at: float = 0.0

    @property
    def httponly(self) -> bool:
        return "httponly" in self.attrs

    @property
    def secure(self) -> bool:
        return "secure" in self.attrs

    @property
    def samesite(self) -> str:
        """'missing', 'Lax', 'Strict', 'None' (or 'invalid:<value>'), read from the raw header."""
        if "samesite" not in self.attrs:
            return "missing"
        v = (self.attrs["samesite"] or "").strip().lower()
        return {"lax": "Lax", "strict": "Strict", "none": "None"}.get(v, f"invalid:{v}")

    @property
    def samesite_raw(self) -> str | None:
        """The attribute value exactly as sent; None if the attribute is absent, '' if bare."""
        if "samesite" not in self.attrs:
            return None
        return self.attrs["samesite"] or ""

    @property
    def domain(self) -> str | None:
        return self.attrs.get("domain")

    @property
    def path(self) -> str | None:
        return self.attrs.get("path")

    @property
    def lifetime_seconds(self) -> int | None:
        """None for a session cookie. Max-Age wins over Expires (RFC 6265)."""
        if "max-age" in self.attrs:
            try:
                return int(str(self.attrs["max-age"]).strip())
            except ValueError:
                pass
        if self.attrs.get("expires"):
            from email.utils import parsedate_to_datetime
            try:
                exp = parsedate_to_datetime(str(self.attrs["expires"])).timestamp()
            except (TypeError, ValueError):
                return None
            return int(exp - (self.received_at or time.time()))
        return None

    @property
    def is_deletion(self) -> bool:
        lt = self.lifetime_seconds
        return (lt is not None and lt <= 0) or self.value == ""


def parse_set_cookie(raw: str, received_at: float = 0.0) -> SetCookie | None:
    """Parse ONE raw Set-Cookie header value. Returns None if it has no name=value pair."""
    parts = raw.split(";")
    first = parts[0].strip()
    if "=" not in first:
        return None
    name, value = first.split("=", 1)
    name = name.strip()
    if not name:
        return None
    attrs: dict[str, str | None] = {}
    for p in parts[1:]:
        p = p.strip()
        if not p:
            continue
        if "=" in p:
            k, v = p.split("=", 1)
            attrs[k.strip().lower()] = v.strip()
        else:
            attrs[p.lower()] = None
    return SetCookie(raw=raw, name=name, value=value.strip(), attrs=attrs, received_at=received_at)


# ---------------------------------------------------------------- value decoding

def _b64_try(s: str) -> bytes | None:
    s = s.strip()
    if len(s) < 4 or not re.fullmatch(r"[A-Za-z0-9+/_\-]+=*", s):
        return None
    s = s.rstrip("=")
    s += "=" * (-len(s) % 4)
    for fn in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            return fn(s)
        except (binascii.Error, ValueError):
            continue
    return None


def _as_text(b: bytes) -> str:
    return b.decode("utf-8", errors="replace")


def _printable_ratio(s: str) -> float:
    if not s:
        return 0.0
    return sum(ch.isprintable() or ch in "\r\n\t" for ch in s) / len(s)


def decoded_views(value: str) -> list[tuple[str, str]]:
    """Return [(label, text)] views of a cookie value: raw, URL-decoded, base64, JWT payload,
    and the parts of signed cookies (Flask/itsdangerous 'payload.ts.sig', Django 'payload:ts:sig').
    Only views that are mostly printable text are returned for decoded forms."""
    views: list[tuple[str, str]] = [("raw", value)]
    seen = {value}

    def add(label: str, text: str) -> None:
        if text and text not in seen:
            seen.add(text)
            views.append((label, text))

    cur = value
    for _ in range(2):  # URL-decode up to twice
        dec = urllib.parse.unquote(cur)
        if dec == cur:
            break
        add("url-decoded", dec)
        cur = dec

    def decode_blob(label: str, blob: str, depth: int = 0) -> None:
        compressed = blob.startswith(".")  # itsdangerous: leading '.' = zlib-compressed
        b = _b64_try(blob[1:] if compressed else blob)
        if b is None:
            return
        if compressed or b[:1] == b"\x78":
            try:
                b = zlib.decompress(b)
                label += "+zlib"
            except zlib.error:
                pass
        text = _as_text(b)
        if _printable_ratio(text) >= 0.85:
            add(label, text)
            if depth < 2:  # base64 inside base64 / URL-encoded JSON, etc.
                inner = urllib.parse.unquote(text).strip()
                if inner != text.strip() and _printable_ratio(inner) >= 0.85:
                    add(label + "+url", inner)
                if re.fullmatch(r"[A-Za-z0-9+/_\-]{8,}=*", text.strip()):
                    decode_blob(label + "+b64", text.strip(), depth + 1)

    for base in list(dict.fromkeys([value, cur])):
        decode_blob("base64", base)
        segs = re.split(r"[.:]|--", base)
        if len(segs) > 1:
            for i, seg in enumerate(segs):
                if seg:
                    prefix = ("." if (i == 0 and base.startswith(".")) else "")
                    decode_blob(f"part{i}", prefix + seg)
        # prefixed forms: "s:<id>.<sig>" (express-session), "j:{json}"
        if base[:2] in ("j:",):
            add("j-prefix", base[2:])
    return views


def find_identity_leaks(value: str, needles: dict[str, str]) -> list[dict]:
    """Search all decoded views of `value` for the needles (label -> text, case-insensitive).
    Returns [{needle, label, view}] for each hit (one per needle, first view that matches)."""
    hits = []
    views = decoded_views(value)
    for nlabel, needle in needles.items():
        n = needle.lower()
        for vlabel, text in views:
            if n in text.lower():
                hits.append({"needle": nlabel, "view": vlabel, "text": text[:120]})
                break
    return hits
