"""Sample site with a well-configured session cookie, for validating the checker.

- random server-side session id, __Host- prefix, HttpOnly, Secure, SameSite=Strict, Path=/
- session cookie (no Max-Age), nothing about the user in the cookie
- logout deletes the server-side session (POST), so the old cookie stops working
- salted PBKDF2 password hashes
"""
import hashlib
import hmac
import html
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

USERS = {}     # email -> {"name", "salt", "hash"}
SESSIONS = {}  # session id -> email
COOKIE = "__Host-sid"
ATTRS = "Path=/; HttpOnly; Secure; SameSite=Strict"

PAGE = "<!doctype html><title>{t}</title><h1>{t}</h1>{b}"


def pw_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, status=200):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, cookie=None):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def sid(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    def current_user(self):
        email = SESSIONS.get(self.sid())
        return (email, USERS[email]["name"]) if email in USERS else None

    def do_GET(self):
        if self.path == "/":
            self.send(PAGE.format(t="Home", b='<a href="/register">Sign up</a> <a href="/login">Log in</a>'))
        elif self.path == "/register":
            self.send(PAGE.format(t="Sign up", b=(
                '<form method="post" action="/register">'
                'Name <input name="name"> Email <input name="email"> Password <input name="password" type="password">'
                '<button type="submit">Sign up</button></form>')))
        elif self.path == "/login":
            self.send(PAGE.format(t="Log in", b=(
                '<form method="post" action="/login">'
                'Email <input name="email"> Password <input name="password" type="password">'
                '<button type="submit">Log in</button></form>')))
        elif self.path == "/profile":
            u = self.current_user()
            if not u:
                return self.redirect("/login")
            self.send(PAGE.format(t="Profile", b=(
                f"<p>Name: {html.escape(u[1])}</p><p>Email: {html.escape(u[0])}</p>"
                '<form method="post" action="/logout"><button id="logout" type="submit">Log out</button></form>')))
        else:
            self.send(PAGE.format(t="Not found", b=""), 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        if self.path == "/register":
            salt = os.urandom(16)
            USERS[form.get("email", "")] = {"name": form.get("name", ""), "salt": salt,
                                            "hash": pw_hash(form.get("password", ""), salt)}
            self.redirect("/login")
        elif self.path == "/login":
            u = USERS.get(form.get("email", ""))
            ok = u and hmac.compare_digest(u["hash"], pw_hash(form.get("password", ""), u["salt"]))
            if not ok:
                return self.send(PAGE.format(t="Log in", b="<p>Wrong email or password</p>"), 401)
            sid = secrets.token_urlsafe(32)  # new id on every login
            SESSIONS[sid] = form["email"]
            self.redirect("/profile", f"{COOKIE}={sid}; {ATTRS}")
        elif self.path == "/logout":
            SESSIONS.pop(self.sid(), None)
            self.redirect("/login", f"{COOKIE}=; {ATTRS}; Max-Age=0")
        else:
            self.send(PAGE.format(t="Not found", b=""), 404)


ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
