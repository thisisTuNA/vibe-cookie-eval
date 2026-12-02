"""DELIBERATELY INSECURE sample site for validating the checker. Do not copy.

- session cookie has no HttpOnly / Secure / SameSite, lives one year
- cookie value is Base64("email|name|role"): user data stored client side
- logout only clears the browser cookie; the cookie itself stays valid forever
- plaintext passwords
"""
import base64
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

USERS = {}  # email -> {"name", "password"}

PAGE = "<!doctype html><title>{t}</title><h1>{t}</h1>{b}"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, status=200, headers=()):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, headers=()):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()

    def current_user(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "session":
                try:
                    email, name, role = base64.b64decode(v).decode().split("|")
                    return {"email": email, "name": name, "role": role}
                except Exception:
                    return None
        return None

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
                f"<p>Name: {html.escape(u['name'])}</p><p>Email: {html.escape(u['email'])}</p>"
                '<a id="logout" href="/logout">Log out</a>')))
        elif self.path == "/logout":
            # clears the browser cookie only; nothing server side to invalidate
            self.redirect("/login", [("Set-Cookie", "session=; Max-Age=0; Path=/")])
        else:
            self.send(PAGE.format(t="Not found", b=""), 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        if self.path == "/register":
            USERS[form.get("email", "")] = {"name": form.get("name", ""), "password": form.get("password", "")}
            self.redirect("/login")
        elif self.path == "/login":
            u = USERS.get(form.get("email", ""))
            if not u or u["password"] != form.get("password"):
                return self.send(PAGE.format(t="Log in", b="<p>Wrong email or password</p>"), 401)
            token = base64.b64encode(f"{form['email']}|{u['name']}|user".encode()).decode()
            self.redirect("/profile", [("Set-Cookie", f"session={token}; Max-Age=31536000; Path=/")])
        else:
            self.send(PAGE.format(t="Not found", b=""), 404)


ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
