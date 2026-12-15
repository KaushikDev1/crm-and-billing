"""Read-only checks against an HTTPS release. Use a trusted origin without a path."""
import argparse
import http.client
import json
import ssl
from urllib.parse import urlsplit


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(origin, ca):
    url = urlsplit(origin)
    check(url.scheme == "https" and url.hostname and not url.username and not url.password
          and url.path in ("", "/") and not url.query and not url.fragment, "Expected an HTTPS origin")
    context = ssl.create_default_context(cafile=ca)

    def fetch(path, status=200):
        conn = http.client.HTTPSConnection(url.hostname, url.port or 443, timeout=15, context=context)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            check(response.status == status, f"{path} returned {response.status}, expected {status}")
            return response.headers, response.read()
        finally:
            conn.close()

    headers, health = fetch("/health/")
    check(json.loads(health) == {"status": "ok"}, "Database health check failed")
    check("no-store" in headers.get("Cache-Control", ""), "Health response is cacheable")
    check(headers.get("Strict-Transport-Security"), "HSTS missing")
    check(headers.get("X-Frame-Options") == "DENY", "Frame protection missing")
    headers, _ = fetch("/login/")
    cookies = headers.get_all("Set-Cookie", [])
    check(any(c.startswith("__Host-cafe_csrf=") and "; Secure" in c for c in cookies),
          "Secure production CSRF cookie missing")
    _, schema = fetch("/api/schema/?format=json")
    check(json.loads(schema)["components"]["securitySchemes"]["CafeToken"]["scheme"] == "bearer",
          "Missing bearer token schema")
    fetch("/static/pos/icon-192.png")
    fetch("/t/release-check/pos/", 404)
    print("PASS HTTPS, database, security headers, secure cookies, API schema, static files and anonymous isolation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--ca", help="Optional CA certificate bundle for private staging")
    args = parser.parse_args()
    verify(args.origin, args.ca)
