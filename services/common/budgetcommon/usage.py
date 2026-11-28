"""Middleware that records one usage event per request and publishes it to Kafka.

Written as plain ASGI middleware rather than Starlette's BaseHTTPMiddleware: the latter
wraps every request in extra tasks and streams, which measurably cut throughput in load tests.
"""
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .events import TOPIC_USAGE, EventBus, new_event
from .security import user_id_from_header

_SKIP_SUFFIXES = ("/health", "/docs", "/openapi.json")


class UsageMiddleware:
    def __init__(self, app: ASGIApp, service: str, bus: EventBus) -> None:
        self.app = app
        self.service = service
        self.bus = bus

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500  # if the app raises before responding, count it as a server error

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            # Use the route template (/tx/{tx_id}) so stats group per endpoint, not per URL.
            # FastAPI's built-in docs/openapi routes don't set a template, so check the raw path too.
            path = getattr(route, "path", None) or "<unmatched>"
            if not path.endswith(_SKIP_SUFFIXES) and not scope["path"].endswith(_SKIP_SUFFIXES):
                auth = next((v.decode() for k, v in scope["headers"] if k == b"authorization"), None)
                self.bus.publish(TOPIC_USAGE, new_event(
                    "request",
                    service=self.service,
                    method=scope["method"],
                    route=path,
                    status=status_code,
                    latency_ms=round((time.perf_counter() - start) * 1000, 3),
                    user_id=user_id_from_header(auth),
                ))
