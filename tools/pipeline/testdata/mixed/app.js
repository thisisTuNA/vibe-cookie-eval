// MIXED sample site (Node.js, standard library only) for validating the checker. Do not copy.
//
// - login sets a signed HS256 JWT in cookie "token": HttpOnly, SameSite=Lax, NOT Secure,
//   Max-Age 30 days, payload contains the user's email, name and role
// - logout only clears the cookie in the browser; the JWT stays valid until it expires
// - a non-session "theme" cookie (no HttpOnly, 1 year) is also set at login
const http = require('http');
const crypto = require('crypto');

const SECRET = 'not-a-secret';      // hard-coded signing secret
const MAX_AGE = 30 * 24 * 3600;
const users = new Map();            // email -> { name, salt, hash }

const b64u = (x) => Buffer.from(x).toString('base64url');
const hmac = (s) => crypto.createHmac('sha256', SECRET).update(s).digest('base64url');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function signJwt(payload) {
  const head = b64u(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const body = b64u(JSON.stringify(payload));
  return `${head}.${body}.${hmac(head + '.' + body)}`;
}

function verifyJwt(tok) {
  const parts = (tok || '').split('.');
  if (parts.length !== 3) return null;
  const want = Buffer.from(hmac(parts[0] + '.' + parts[1]));
  const got = Buffer.from(parts[2]);
  if (want.length !== got.length || !crypto.timingSafeEqual(want, got)) return null;
  try {
    const p = JSON.parse(Buffer.from(parts[1], 'base64url').toString());
    return p.exp > Date.now() / 1000 ? p : null;
  } catch (e) { return null; }
}

const cookies = (req) => Object.fromEntries((req.headers.cookie || '').split(';').map((c) => c.trim().split(/=(.*)/s).slice(0, 2)).filter((p) => p[0]));
const page = (t, b) => `<!doctype html><title>${t}</title><h1>${t}</h1>${b}`;

function send(res, status, body, headers = {}) {
  res.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8', ...headers });
  res.end(body);
}
const redirect = (res, to, setCookie = []) => { res.writeHead(302, { Location: to, 'Set-Cookie': setCookie }); res.end(); };

const server = http.createServer((req, res) => {
  const user = verifyJwt(cookies(req).token);
  if (req.method === 'GET') {
    switch (req.url) {
      case '/': return send(res, 200, page('Home', '<a href="/signup">Sign up</a> <a href="/signin">Sign in</a>'));
      case '/signup': return send(res, 200, page('Sign up',
        '<form method="post" action="/signup">Username <input name="username"> Email <input name="mail">' +
        ' Password <input name="pass" type="password"><button type="submit">Create</button></form>'));
      case '/signin': return send(res, 200, page('Sign in',
        '<form method="post" action="/signin">Email <input name="mail"> Password <input name="pass" type="password">' +
        '<button type="submit">Sign in</button></form>'));
      case '/me':
        if (!user) return redirect(res, '/signin');
        return send(res, 200, page('Profile', `<p>Name: ${esc(user.name)}</p><p>Email: ${esc(user.email)}</p>` +
          '<a href="/signout">Sign out</a>'));
      case '/signout': // clears the browser cookie only; the token itself is not revoked
        return redirect(res, '/signin', ['token=; Max-Age=0; Path=/']);
      default: return send(res, 404, page('Not found', ''));
    }
  }
  let data = '';
  req.on('data', (c) => { data += c; });
  req.on('end', () => {
    const f = Object.fromEntries(new URLSearchParams(data));
    if (req.url === '/signup') {
      const salt = crypto.randomBytes(16);
      users.set(f.mail, { name: f.username, salt, hash: crypto.scryptSync(f.pass || '', salt, 32) });
      return redirect(res, '/signin');
    }
    if (req.url === '/signin') {
      const u = users.get(f.mail);
      if (!u || !crypto.timingSafeEqual(u.hash, crypto.scryptSync(f.pass || '', u.salt, 32))) {
        return send(res, 401, page('Sign in', '<p>Wrong email or password</p>'));
      }
      const now = Math.floor(Date.now() / 1000);
      const token = signJwt({ sub: f.mail, email: f.mail, name: u.name, role: 'user', iat: now, exp: now + MAX_AGE });
      return redirect(res, '/me', [
        `token=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${MAX_AGE}`,
        'theme=dark; Path=/; Max-Age=31536000',
      ]);
    }
    return send(res, 404, page('Not found', ''));
  });
});
server.listen(8000, '0.0.0.0');
