"""Bound local HTTP requests and enforce a browser-safe loopback perimeter."""
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders

MAX_BODY_BYTES = 64 * 1024

class RequestGuard:
    """Pure ASGI guard: enforce the actual body size, including chunked requests."""
    def __init__(self, app, allowed_hosts):
        self.app = app
        self.allowed_hosts = frozenset(host.lower() for host in allowed_hosts)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["Cache-Control"] = "no-store"
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                h["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
            await send(message)

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, secure_send)

        hosts = headers.getlist("host")
        if len(hosts) != 1:
            return await reject(400, "A single Host header is required")
        host = hosts[0]
        try:
            parsed = urlsplit("//" + host)
            if (parsed.hostname not in self.allowed_hosts or parsed.username or parsed.password
                    or parsed.path or parsed.query or parsed.fragment):
                return await reject(400, "Untrusted Host")
            port = parsed.port
        except ValueError:
            return await reject(400, "Invalid Host")

        origins = headers.getlist("origin")
        if origins:
            try:
                origin = urlsplit(origins[0])
                same_origin = (len(origins) == 1 and origin.scheme in {"http", "https"}
                    and origin.hostname == parsed.hostname and not origin.username and not origin.password
                    and (origin.port or (443 if origin.scheme == "https" else 80))
                    == (port or (443 if scope["scheme"] == "https" else 80))
                    and origin.scheme == scope["scheme"] and not origin.path and not origin.query and not origin.fragment)
            except ValueError:
                same_origin = False
            if not same_origin:
                return await reject(403, "Cross-origin request blocked")

        lengths = headers.getlist("content-length")
        if lengths:
            try:
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                    raise ValueError
                if int(lengths[0]) > MAX_BODY_BYTES:
                    return await reject(413, "Request body too large")
            except ValueError:
                return await reject(400, "Invalid Content-Length")

        # Buffer only at most the permitted bytes, before any application side effects.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                return await reject(413, "Request body too large")
            body.extend(chunk)
            if not message.get("more_body"):
                break
        first = True

        async def bounded_receive():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, bounded_receive, secure_send)
