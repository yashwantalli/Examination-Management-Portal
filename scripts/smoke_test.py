#!/usr/bin/env python3
"""Post-deploy smoke test: does the live site actually work?

Usage:
    python scripts/smoke_test.py https://emp-portal.onrender.com
    SMOKE_ADMIN_EMAIL=you@example.com SMOKE_ADMIN_PASSWORD='...' python scripts/smoke_test.py URL

Uses only the standard library. Exits 0 when every check passes, 1 otherwise. With the admin
variables set it also signs in and out, which proves the database, sessions and CSRF all work.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # let the 3xx response come back so we can inspect it


def _opener(jar):
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect())


def _fetch(opener, url, data=None, timeout=90):
    """Return (status, headers, body). 4xx/5xx and 3xx come back as normal responses."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    try:
        with opener.open(urllib.request.Request(url, data=body), timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.headers, err.read().decode("utf-8", "replace")


def run(base_url, admin_email=None, admin_password=None):
    """Run every check. Returns a list of (name, passed, detail)."""
    base = base_url.rstrip("/")
    jar = CookieJar()
    op = _opener(jar)
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    # The first request may wake a sleeping free-tier instance, hence the long timeout.
    try:
        status, _, body = _fetch(op, base + "/health")
    except OSError as err:  # connection refused, DNS failure, timeout (URLError is an OSError)
        check("site is reachable", False, str(err))
        return results
    try:
        health = json.loads(body)
    except ValueError:
        health = {}
    check("/health reports ok", status == 200 and health.get("status") == "ok", f"HTTP {status}")

    status, headers, body = _fetch(op, base + "/")
    check("home page loads", status == 200 and "Examination" in body, f"HTTP {status}")
    check("Content-Security-Policy header", "Content-Security-Policy" in headers)
    check("X-Frame-Options header", headers.get("X-Frame-Options") == "DENY", headers.get("X-Frame-Options", "missing"))
    check("X-Content-Type-Options header", headers.get("X-Content-Type-Options") == "nosniff")
    if base.startswith("https://"):
        check("HSTS header over https", "Strict-Transport-Security" in headers)

    status, _, body = _fetch(op, base + "/login")
    token = re.search(r'name="_csrf" value="([^"]+)"', body)
    check("login form carries a CSRF token", status == 200 and token is not None, f"HTTP {status}")

    status, _, _ = _fetch(op, base + "/static/css/style.css")
    check("static files are served", status == 200, f"HTTP {status}")

    status, headers, _ = _fetch(op, base + "/admin/")
    check("admin area redirects anonymous visitors to login",
          status in (301, 302, 303) and "/login" in (headers.get("Location") or ""), f"HTTP {status}")

    status, _, _ = _fetch(op, base + "/api/v1/me")
    check("API refuses anonymous requests", status == 401, f"HTTP {status}")

    if admin_email and admin_password and token:
        status, _, _ = _fetch(op, base + "/login", {"email": admin_email, "password": "definitely-wrong",
                                                    "_csrf": token.group(1)})
        check("wrong password is rejected", status == 401, f"HTTP {status}")

        status, _, body = _fetch(op, base + "/login")
        token = re.search(r'name="_csrf" value="([^"]+)"', body)
        status, headers, _ = _fetch(op, base + "/login", {"email": admin_email, "password": admin_password,
                                                          "_csrf": token.group(1)})
        check("admin can sign in", status in (302, 303), f"HTTP {status}")

        status, _, body = _fetch(op, base + "/admin/")
        check("admin dashboard opens", status == 200 and "Dashboard" in body, f"HTTP {status}")

        token = re.search(r'name="_csrf" value="([^"]+)"', body)
        status, _, _ = _fetch(op, base + "/logout", {"_csrf": token.group(1)} if token else {})
        check("admin can sign out", status in (302, 303), f"HTTP {status}")
    elif admin_email or admin_password:
        check("admin checks need both SMOKE_ADMIN_EMAIL and SMOKE_ADMIN_PASSWORD", False)

    return results


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    results = run(argv[1], os.environ.get("SMOKE_ADMIN_EMAIL"), os.environ.get("SMOKE_ADMIN_PASSWORD"))
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
