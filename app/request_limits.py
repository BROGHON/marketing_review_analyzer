from hmac import compare_digest

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings


class RequestLimits:
    """Authenticate before parsing uploads and bound both JSON and multipart bodies."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = get_settings()
        headers = Headers(scope=scope)
        public_health = scope["method"] == "GET" and scope["path"] == "/health"
        if settings.api_key and not public_health:
            supplied = headers.get("x-api-key", "").encode()
            expected = settings.api_key.get_secret_value().encode()
            if not compare_digest(supplied, expected):
                await JSONResponse({"detail": "Invalid API key"}, 401)(scope, receive, send)
                return

        if scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        limit = settings.max_request_bytes
        length = headers.get("content-length")
        if length is not None:
            try:
                declared = int(length)
                if declared < 0:
                    raise ValueError
            except ValueError:
                await JSONResponse({"detail": "Invalid Content-Length"}, 400)(scope, receive, send)
                return
            if declared > limit:
                await JSONResponse({"detail": "Request body too large"}, 413)(scope, receive, send)
                return

        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunk = event.get("body", b"")
            if len(body) + len(chunk) > limit:
                await JSONResponse({"detail": "Request body too large"}, 413)(scope, receive, send)
                return
            body.extend(chunk)
            if not event.get("more_body", False):
                break

        pending = True

        async def read_body() -> Message:
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, read_body, send)
